"""城区规划（§4.3）：簇 → 城区。**AI 命名，Python 划界。**

**为什么区界必须由 Python 定**

M5.1 的 `build_layout` 生成城区 ID 的方式是 `stable_id("sd", domain.domain_id)`
—— 也就是说「城区」在 M5.1 里就等于「一个 `metadata.domain_id` 分组」。如果 M5.2
让模型自由地把「跨三个领域的五簇」划成一个区，这个区的 ID 与 `build_layout` 算出来
的任何一个区都对不上，规划层与空间层的追溯链当场断裂。

所以职责切成两半：

* **Python 划界** —— 按 `domain_id` 分桶，超过 `max_districts` 时把最小的桶并入
  相邻桶（记录合并了谁）。这样 `domain_key` 就是 `district_id` 哈希的输入，
  规划 ID 与空间 ID 天然一致。
* **AI 命名** —— 区叫什么、主题是什么、给学习者什么 —— 这些没有结构正确性，只有
  表达质量，正是模型擅长的。模型给的 `cluster_ids` 若跨桶，**不予采纳**（记入
  `repaired`），因为采纳就意味着破坏上面那条一致性。

**为什么不是「一个区 = 一个簇」**：§4.3 明确「不许所有城区强制同构」，也不该把
「区」和「簇」做成一一映射。一个区通常装 2 个以上簇才有「城区」的空间感；只有
一个簇时它更像一条走廊。合并规则见 `_merge_small_domains`。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.world.mapping import ORPHAN_DOMAIN, NodeView
from app.world.schemas import stable_id
from app.world_planning.context import PlanningContext
from app.world_planning.schemas import (
    DistrictPlan,
    PlanningCluster,
    PlanningSource,
    UserPlanningPreferences,
)


@dataclass(slots=True)
class DistrictResult:
    districts: list[DistrictPlan] = field(default_factory=list)
    repaired: int = 0
    notes: list[str] = field(default_factory=list)

    def by_id(self) -> dict[str, DistrictPlan]:
        return {d.district_id: d for d in self.districts}

    def prompt_dicts(self) -> list[dict[str, str]]:
        return [
            {
                "district_id": d.district_id,
                "name": d.name,
                "theme": d.theme,
            }
            for d in self.districts
        ]

    def node_lines(self, context: PlanningContext) -> dict[str, list[str]]:
        """给阶段三的（区 → 节点行）。按度数降序，最中心的先出现。"""
        out: dict[str, list[str]] = {}
        for district in self.districts:
            refs = sorted(
                district.node_refs,
                key=lambda r: (
                    -context.degree_of(r),
                    context.nodes[r].canonical_name if r in context.nodes else r,
                    r,
                ),
            )
            lines: list[str] = []
            for ref in refs:
                node = context.nodes.get(ref)
                if node is None:
                    continue
                lines.append(
                    f"- {node.ref} | {node.display_name} | {node.category} "
                    f"| {node.difficulty} | degree {context.degree_of(node.ref)}"
                )
            out[district.district_id] = lines
        return out


def _cluster_domain(clusters: list[PlanningCluster], context: PlanningContext) -> str:
    """一簇的归属领域 = 成员里出现最多的 domain（平票取字典序最小，保证确定性）。"""
    counts: dict[str, int] = {}
    for cluster in clusters:
        for ref in cluster.node_refs:
            key = context.domain_of(ref)
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return ORPHAN_DOMAIN
    return max(sorted(counts), key=lambda k: counts[k])


def _merge_small_domains(
    buckets: list[tuple[str, list[PlanningCluster]]], *, max_districts: int
) -> tuple[list[tuple[str, list[PlanningCluster]]], list[str]]:
    """把最小的桶并入最大的桶，直到桶数不超过 `max_districts`。

    合并方向刻意是「小的进大的」而不是「相邻的合并」：城区在地图上位置由
    `_district_center` 按序均分，没有「相邻」概念；而「小并入大」能保住合并后的
    区仍有足够内容撑起一个城区形状。合并结果写进返回的 notes，审核者能看到
    「原本有 11 个域，压成了 8 个区，其中 `ml-ops` 并进了 `ml`」。
    """
    notes: list[str] = []
    working = list(buckets)
    while len(working) > max_districts and len(working) > 1:
        working.sort(key=lambda item: (-sum(len(c.node_refs) for c in item[1]), item[0]))
        biggest = working[0]
        smallest = working[-1]
        merged: list[PlanningCluster] = [*biggest[1], *smallest[1]]
        notes.append(
            f"领域 {smallest[0]!r} 只有 {sum(len(c.node_refs) for c in smallest[1])} 个节点，"
            f"已并入 {biggest[0]!r} 以满足 max_districts={max_districts}"
        )
        working = [(biggest[0], merged), *working[1:-1]]
    return working, notes


def _fallback_name(domain_key: str, context: PlanningContext) -> str:
    """没有 AI 时的区名：取该域度数最高的节点名 + 领域键。

    刻意不叫「District 1」：序号名会让重跑产生「区 1 变成区 2」，人工审核意见与
    前端书签全部失效。用内容命名，内容不变则名字不变。
    """
    refs = [
        ref
        for ref in context.domains.get(domain_key, None).node_refs
        if ref in context.baseline_refs
    ] if domain_key in context.domains else []
    if not refs:
        return domain_key
    best = max(refs, key=lambda r: (context.degree_of(r), context.nodes[r].canonical_name))
    return f"{context.nodes[best].display_name} Quarter"


def plan_districts(
    context: PlanningContext,
    clusters: list[PlanningCluster],
    *,
    suggestions: list[dict[str, Any]] | None = None,
    preferences: UserPlanningPreferences | None = None,
    max_districts: int = 8,
) -> DistrictResult:
    """入口：分桶 → 合并 → 命名（AI 优先）→ 组装。

    `suggestions` 里的 `cluster_ids` 只用来**选名字**：按「该建议覆盖的簇」推断它
    想命名的桶，若某个桶没有任何建议，就用结构名兜底。
    """
    result = DistrictResult()

    # ---- 1. 按领域分桶 ----
    buckets: dict[str, list[PlanningCluster]] = {}
    for cluster in clusters:
        key = _cluster_domain([cluster], context)
        buckets.setdefault(key, []).append(cluster)

    # 防丢：属于某域但没进任何桶的节点（理论上不会，防御性）
    ordered = sorted(
        buckets.items(),
        key=lambda item: (-sum(len(c.node_refs) for c in item[1]), item[0]),
    )
    ordered, merge_notes = _merge_small_domains(ordered, max_districts=max_districts)
    result.notes.extend(merge_notes)

    # ---- 2. 把 AI 建议对齐到桶 ----
    cluster_to_bucket: dict[str, str] = {}
    for domain_key, members in ordered:
        for cluster in members:
            cluster_to_bucket[cluster.cluster_id] = domain_key

    naming: dict[str, dict[str, Any]] = {}
    for raw in suggestions or []:
        if not isinstance(raw, dict):
            result.repaired += 1
            continue
        wanted = [str(c).strip() for c in (raw.get("cluster_ids") or []) if str(c).strip()]
        votes: dict[str, int] = {}
        unknown = 0
        for cluster_id in wanted:
            bucket_key = cluster_to_bucket.get(cluster_id)
            if bucket_key is None:
                unknown += 1
                continue
            votes[bucket_key] = votes.get(bucket_key, 0) + 1
        if unknown:
            result.repaired += unknown
            result.notes.append(
                f"城区建议 {raw.get('name')!r} 引用了 {unknown} 个不存在的簇，已忽略这些引用"
            )
        if not votes:
            result.repaired += 1
            continue
        target = max(sorted(votes), key=lambda k: votes[k])
        if target in naming:
            # 同一个桶被命名两次：保留覆盖簇更多的那个建议（后者不覆盖前者）。
            result.repaired += 1
            if votes[target] <= naming[target]["_votes"]:
                result.notes.append(f"城区 {target!r} 被重复命名，保留覆盖更广的一条建议")
                continue
            result.notes.append(f"城区 {target!r} 被重复命名，后一条覆盖更大，替换前一条")
        if sum(votes.values()) != len(wanted) and len(votes) > 1:
            result.notes.append(
                f"城区建议 {raw.get('name')!r} 的簇跨了 {len(votes)} 个领域，"
                f"只用于命名 {target!r}，区界不随之改变（区界必须等于领域分组，"
                "否则规划 ID 与空间 ID 对不上）"
            )
        naming[target] = {**raw, "_votes": votes[target]}

    # ---- 3. 组装 ----
    for domain_key, members in ordered:
        node_refs: list[str] = []
        for cluster in members:
            node_refs.extend(cluster.node_refs)
        # 去重并保持顺序（同一节点被两簇认领时，clustering 已拦，这里再兜一层）
        seen: set[str] = set()
        unique_refs = [r for r in node_refs if not (r in seen or seen.add(r))]
        unique_refs = [r for r in unique_refs if r in context.baseline_refs]
        if not unique_refs:
            result.repaired += 1
            result.notes.append(f"领域 {domain_key!r} 剔除排除项后为空，未生成城区")
            continue

        raw = naming.get(domain_key) or {}
        name = str(raw.get("name") or "").strip() or _fallback_name(domain_key, context)
        theme = str(raw.get("theme") or "").strip()
        purpose = str(raw.get("semantic_purpose") or "").strip()
        description = str(raw.get("description") or "").strip()
        if not theme:
            theme = f"{domain_key} 主题"
        if not purpose:
            purpose = f"承载 {len(members)} 个概念簇、{len(unique_refs)} 个知识节点"
        if not description:
            description = (
                f"{len(members)} clusters · {len(unique_refs)} nodes · "
                f"{sum(context.degree_of(r) for r in unique_refs)} internal relations"
            )

        source_refs = [
            context.nodes[ref].trace() for ref in unique_refs[:12] if ref in context.nodes
        ]
        result.districts.append(
            DistrictPlan(
                district_id=stable_id("sd", domain_key),
                domain_key=domain_key,
                name=name[:120],
                description=description[:1000],
                theme=theme[:200],
                semantic_purpose=purpose[:400],
                cluster_ids=[c.cluster_id for c in members],
                node_refs=unique_refs,
                source_refs=source_refs,
                source=PlanningSource.AI if raw else PlanningSource.RULE,
            )
        )

    # 城区序：按节点数降序 —— 内容多的区排在前面（地图上先画），审核者先看到重点。
    result.districts.sort(key=lambda d: (-len(d.node_refs), d.domain_key))

    if preferences is not None and preferences.district_count_hint:
        if len(result.districts) > preferences.district_count_hint:
            result.notes.append(
                f"用户建议 {preferences.district_count_hint} 个城区，实际 {len(result.districts)} 个："
                "图谱的领域结构不支持更少的区而不把无关内容塞在一起"
            )
    return result


def district_node_map(districts: list[DistrictPlan]) -> dict[str, str]:
    """node_ref → district_id。装配与校验都用它，**单一真源**避免两处口径不同。"""
    out: dict[str, str] = {}
    for district in districts:
        for ref in district.node_refs:
            out.setdefault(ref, district.district_id)
    return out


__all__ = [
    "DistrictResult",
    "district_node_map",
    "plan_districts",
]
