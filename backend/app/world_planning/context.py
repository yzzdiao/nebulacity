"""把 M4.4 的图谱快照整理成「规划上下文」（§3 输入 / §4.1 第 1–2 步）。

**这个模块存在的唯一理由：控制 prompt 体积而不丢语义。**

一个 500 节点的图谱，正文（定义 + 解释 + 别名）轻松超过 200 KB。直接塞进 prompt
会撞 `AIService.MAX_PROMPT_CHARS = 12_000`，而且真正决定「谁和谁一组」的信号不是
正文，是**结构**：节点叫什么、属于哪个领域、什么类型、什么难度、连接了谁。

所以这里只抽出结构摘要，并且**明确记下被截断的部分**。截断是安全的，因为：

1. 规划校验以基线集合为判定标准，被截断的节点会被规则兜底分配（`clustering.py`
   的 `fill_unassigned`），不会静默消失。
2. 阶段一（聚类）看到的是「高连接度优先」的子集 —— 度数为 0 的孤立节点对聚类
   本来就没有贡献，它们只会落在 `orphan` 通道里。

**为什么不在这里读 DB**：与 `app/world/mapping.py` 同样的理由 —— 输入是快照字典，
纯函数，单测不需要 PG，且「同输入同输出」可被 checksum 校验。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.world.mapping import (
    ORPHAN_DOMAIN,
    NodeView,
    RelationView,
    normalize_node,
    normalize_relation,
)
from app.world.schemas import stable_id

#: 单个 prompt 里最多列多少个节点。12 000 字符预算 ÷ 约 45 字符/行 ≈ 260 行，
#: 但还要留出指令与输出 schema 的空间，取 180 更稳。超出的节点按度数降序截断。
MAX_PROMPT_NODES = 180

#: 每个领域最多列多少节点（避免一个大领域吃光整个预算）。
MAX_NODES_PER_DOMAIN_IN_PROMPT = 40

#: 节点摘要单行长度上限。超过就截断名字 —— 名字是唯一需要人读的字段。
MAX_NAME_CHARS = 48


@dataclass(slots=True)
class DomainBucket:
    """一个领域（`metadata.domain_id`）在上下文里的样子。"""

    domain_id: str
    node_refs: list[str] = field(default_factory=list)
    total_degree: int = 0

    @property
    def size(self) -> int:
        return len(self.node_refs)


@dataclass(slots=True)
class PlanningContext:
    """规划阶段的完整输入视图。

    `nodes` / `relations` 是全量（校验要用），`prompt_*` 系列是给模型的截断视图。
    两者刻意分开命名：任何「模型看过所以可以当成已知」的推断都是错的，校验必须
    以全量集合为基线。
    """

    graph_id: str
    graph_version: int
    owner: str
    nodes: dict[str, NodeView] = field(default_factory=dict)
    relations: list[RelationView] = field(default_factory=list)
    degrees: dict[str, int] = field(default_factory=dict)
    domains: dict[str, DomainBucket] = field(default_factory=dict)
    #: 被 `excluded_node_refs` 排除的节点。**排除不等于删除**：它们仍在基线里，
    #: 校验时算进 coverage 的分母，但允许不被规划（`validator` 会跳过它们）。
    excluded: set[str] = field(default_factory=set)
    #: 因为 prompt 预算被省略的节点（供 metadata 与日志用）。
    prompt_omitted: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    # ------------------------------------------------------------- 派生视图

    @property
    def baseline_refs(self) -> set[str]:
        """需要被规划的节点集合 = 全部节点 − 用户显式排除。"""
        return {ref for ref in self.nodes if ref not in self.excluded}

    @property
    def node_count(self) -> int:
        return len(self.nodes)

    @property
    def relation_count(self) -> int:
        return len(self.relations)

    def node(self, ref: str) -> NodeView | None:
        return self.nodes.get(ref)

    def domain_of(self, ref: str) -> str:
        node = self.nodes.get(ref)
        return node.domain_id if node else ORPHAN_DOMAIN

    def degree_of(self, ref: str) -> int:
        return self.degrees.get(ref, 0)

    def ordered_refs(self, *, include_excluded: bool = False) -> list[str]:
        """确定性排序：度数降序 → 名称升序。**不含序号、不含时间。**

        聚类阶段要按这个顺序考虑「谁值得当 hub」，顺序必须可复现，否则两次生成
        会得到不同的簇划分，stable ID 复用率归零。
        """
        refs = [
            ref
            for ref, node in self.nodes.items()
            if include_excluded or ref not in self.excluded
        ]
        return sorted(refs, key=lambda r: (-self.degree_of(r), self.nodes[r].canonical_name, r))

    def domain_ordered(self) -> list[DomainBucket]:
        """领域按（节点数降序 → 总度数降序 → id 升序）排。"""
        return sorted(
            self.domains.values(),
            key=lambda b: (-b.size, -b.total_degree, b.domain_id),
        )

    # ------------------------------------------------------------- prompt 视图

    def prompt_domains(self) -> list[tuple[DomainBucket, list[NodeView]]]:
        """返回给模型的（领域, 节点样本）。截断规则见模块 docstring。"""
        budget = MAX_PROMPT_NODES
        out: list[tuple[DomainBucket, list[NodeView]]] = []
        for bucket in self.domain_ordered():
            if budget <= 0:
                self._record_omitted(bucket, [])
                continue
            members = [
                self.nodes[ref]
                for ref in bucket.node_refs
                if ref in self.nodes and ref not in self.excluded
            ]
            members.sort(key=lambda n: (-self.degree_of(n.ref), n.canonical_name, n.ref))
            take = min(len(members), MAX_NODES_PER_DOMAIN_IN_PROMPT, budget)
            out.append((bucket, members[:take]))
            if take < len(members):
                self._record_omitted(bucket, [n.ref for n in members[take:]])
            budget -= take
        return out

    def _record_omitted(self, bucket: DomainBucket, refs: list[str]) -> None:
        for ref in refs:
            if ref not in self.prompt_omitted:
                self.prompt_omitted.append(ref)
        if refs:
            self.warnings.append(
                f"prompt 预算用尽：领域 {bucket.domain_id} 有 {len(refs)} 个节点未列入 "
                "给模型的样本，将由规则兜底分配"
            )

    def prompt_relation_lines(self, *, limit: int = 400) -> tuple[list[str], int]:
        """关系摘要行 + 被省略的条数。

        只列结构（`source → target [type]`），不列 `reason` —— reason 是证据文本，
        对「谁连谁」的判断没有增量，却占最多字符。
        """
        lines: list[str] = []
        for rel in self.relations[:limit]:
            lines.append(f"{rel.source_ref} -> {rel.target_ref} [{rel.relation_type}]")
        omitted = max(0, len(self.relations) - limit)
        if omitted:
            self.warnings.append(
                f"prompt 关系样本截断：{omitted} 条关系未列入（关系的空间映射由规则完成，"
                "不依赖模型看到全部）"
            )
        return lines, omitted

    # ------------------------------------------------------------- 描述

    def stats(self) -> dict[str, Any]:
        return {
            "nodeCount": self.node_count,
            "baselineCount": len(self.baseline_refs),
            "relationCount": self.relation_count,
            "domainCount": len(self.domains),
            "excludedCount": len(self.excluded),
            "isolatedCount": sum(1 for ref in self.nodes if self.degree_of(ref) == 0),
            "promptOmittedCount": len(self.prompt_omitted),
        }


def _short(name: str) -> str:
    cleaned = " ".join((name or "").split())
    if len(cleaned) <= MAX_NAME_CHARS:
        return cleaned
    return cleaned[: MAX_NAME_CHARS - 1] + "…"


def _bucket_key(node: NodeView) -> str:
    return node.domain_id or ORPHAN_DOMAIN


def build_context(
    snapshot: dict[str, Any],
    *,
    graph_id: str,
    graph_version: int,
    owner: str,
    excluded_node_refs: list[str] | None = None,
) -> PlanningContext:
    """把 `graph_versions.snapshot` 字典转成 `PlanningContext`。

    去重策略与 `app/world/mapping.build_semantic_plan` 一致（同 ref 保留定义更长者、
    同 (source,target,type) 保留权重更高者），但**不共用实现**：`mapping` 那套是为
    几何准备的（还要算 hubs/orphans），这里要保留「全部关系」并统计度数，两者的
    取舍不同。共用会让其中一个的需求绑住另一个。
    """
    context = PlanningContext(
        graph_id=graph_id, graph_version=graph_version, owner=owner
    )

    raw_nodes = snapshot.get("nodes") or []
    if not isinstance(raw_nodes, list):
        raise ValueError("snapshot.nodes must be a list")

    for index, payload in enumerate(raw_nodes):
        if not isinstance(payload, dict):
            continue
        node = normalize_node(payload, index=index)
        if node is None:
            context.warnings.append(f"第 {index} 个节点缺少可用标识，已跳过")
            continue
        existing = context.nodes.get(node.ref)
        if existing is not None:
            # 同 ref 重复出现：保留定义更长的那份（信息量更大），并记 warning。
            keep = node if len(node.definition) + len(node.explanation) > (
                len(existing.definition) + len(existing.explanation)
            ) else existing
            context.nodes[node.ref] = keep
            context.warnings.append(f"节点 {node.ref} 在快照中出现多次，已合并保留信息较全的一份")
            continue
        context.nodes[node.ref] = node

    known = set(context.nodes)
    raw_relations = snapshot.get("relations") or []
    if not isinstance(raw_relations, list):
        raise ValueError("snapshot.relations must be a list")

    seen_edges: dict[tuple[str, str, str], RelationView] = {}
    for index, payload in enumerate(raw_relations):
        if not isinstance(payload, dict):
            continue
        relation = normalize_relation(payload, known_refs=known, index=index)
        if relation is None:
            context.warnings.append(f"第 {index} 条关系端点缺失、自环或引用未知节点，已跳过")
            continue
        if not relation.slug:
            relation.slug = stable_id(
                "r", relation.source_ref, relation.target_ref, relation.relation_type
            )
        key = (relation.source_ref, relation.target_ref, relation.relation_type)
        current = seen_edges.get(key)
        if current is None or relation.weight > current.weight:
            seen_edges[key] = relation

    # 确定性顺序：先按 (source, target, type) 排序，再按 slug —— 保证同一份快照
    # 在任何进程里得到同一份 relations 列表。
    context.relations = sorted(
        seen_edges.values(), key=lambda r: (r.source_ref, r.target_ref, r.relation_type, r.slug)
    )

    # 度数：无向计数（`related_to` 与 `prerequisite` 对「这个节点有多中心」的贡献
    # 是一样的；有向性属于连接形态，不属于重要性）。
    degrees: dict[str, int] = {ref: 0 for ref in context.nodes}
    for relation in context.relations:
        if relation.source_ref in degrees:
            degrees[relation.source_ref] += 1
        if relation.target_ref in degrees:
            degrees[relation.target_ref] += 1
    context.degrees = degrees

    for ref, node in context.nodes.items():
        key = _bucket_key(node)
        bucket = context.domains.get(key)
        if bucket is None:
            bucket = DomainBucket(domain_id=key)
            context.domains[key] = bucket
        bucket.node_refs.append(ref)
        bucket.total_degree += degrees.get(ref, 0)

    for bucket in context.domains.values():
        bucket.node_refs.sort(key=lambda r: (-degrees.get(r, 0), context.nodes[r].canonical_name, r))

    if excluded_node_refs:
        cleaned = {ref.strip() for ref in excluded_node_refs if ref and ref.strip()}
        unknown = sorted(cleaned - known)
        if unknown:
            context.warnings.append(
                f"{len(unknown)} 个排除项不在图谱里，已忽略：" + ", ".join(unknown[:5])
            )
        context.excluded = cleaned & known

    return context


def node_prompt_line(context: PlanningContext, node: NodeView) -> str:
    """一行节点摘要。**字段顺序固定**，因为模型会照着这个顺序理解层级。"""
    return (
        f"- {node.ref} | {_short(node.display_name)} | domain={_bucket_key(node)} "
        f"| category={node.category} | difficulty={node.difficulty} "
        f"| degree={context.degree_of(node.ref)}"
    )


__all__ = [
    "MAX_NAME_CHARS",
    "MAX_NODES_PER_DOMAIN_IN_PROMPT",
    "MAX_PROMPT_NODES",
    "DomainBucket",
    "PlanningContext",
    "build_context",
    "node_prompt_line",
]
