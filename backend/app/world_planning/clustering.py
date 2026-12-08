"""聚类引擎（§4.2）：AI 提建议，Python 定结构。

**分工为什么是这样**

「哪几条概念该一起学」是语义判断，模型比规则强 —— 规则只看得见「同 domain、
有边相连」，看不见「这两条虽然跨域但都是讲一致性哈希的」。所以 AI 参与。

但模型会犯四类错，每一类都必须由代码兜住，因为它们的后果是「城市缺了一块」：

1. **漏节点** —— 模型只覆盖了它注意到的节点。→ 未被覆盖的节点按规则补成簇。
2. **重复归属** —— 同一节点出现在两个簇里。→ 先到先得，后到的剔除。
3. **编造节点** —— 引用了不存在的 ref。→ 剔除。
4. **平均分组** —— 「分成 5 组，每组 4 个」。→ 这是 §4.2 明令禁止的。判据不是
   「每组节点数是否相等」（结构上真可能相等），而是「簇的边界是否跨越了本不该
   跨越的东西」和「是否出现一个吃掉整个图谱的巨簇」。

第 4 类里最危险的是**巨簇**：模型图省事把全部节点塞进一个簇，校验能过（覆盖
完整、无重复），但下游只会得到一座单区单楼的城市 —— 结构合法、语义无用。所以
`_split_oversized` 是硬性的。

**为什么不在这里读 DB / 不在这里调模型**：本模块是
`(PlanningContext, suggestions) -> ClusterResult` 的纯函数。模型调用在
`service.py`，本模块只负责「拿到建议之后怎么把它变成合法的簇」。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.world.mapping import ORPHAN_DOMAIN
from app.world_planning.context import PlanningContext
from app.world_planning.schemas import (
    ClusterGranularity,
    PlanningCluster,
    PlanningSource,
    UserPlanningPreferences,
    cluster_id_for,
)

#: 一个簇最多占基线节点的比例。超过就按领域切分。0.6 的含义：一个簇超过六成节点，
#: 意味着「城区只可能有一个」，那座城就没有分区可言了。
MAX_CLUSTER_SHARE = 0.6

#: 一个簇最多包含多少个不同的领域。超过说明模型在把不相关的东西硬凑。
MAX_DOMAINS_PER_CLUSTER = 3

#: 细粒度偏好下，超过这个规模的簇会被继续切开。
FINE_GRAINED_CLUSTER_SIZE = 12

#: 通用簇名（模型偷懒的标志），出现时用领域名替换。
_GENERIC_NAMES = frozenset(
    {
        "miscellaneous",
        "misc",
        "other",
        "others",
        "general",
        "topics",
        "various",
        "group 1",
        "group 2",
        "group 3",
        "cluster 1",
        "cluster 2",
        "cluster 3",
        "part 1",
        "part 2",
        "未分类",
        "其他",
        "杂项",
        "第一组",
        "第二组",
        "第三组",
    }
)


@dataclass(slots=True)
class ClusterResult:
    """聚类阶段的产物 + 修复账本。

    `source` 记录这一簇是 AI 给的、规则补的、用户指定的 —— §5 要求能回答
    「这条是我的规则还是模型的建议」，这个字段就是答案。
    """

    clusters: list[PlanningCluster] = field(default_factory=list)
    #: 被修复/剔除以至于没进入结果的建议条数。写进 metadata 的 `repaired`。
    repaired: int = 0
    notes: list[str] = field(default_factory=list)

    def as_prompt_dicts(self, context: PlanningContext) -> list[dict[str, str]]:
        """给阶段二的窄视图：id / 名字 / 主题 / 成员数。不传成员明细。"""
        out: list[dict[str, str]] = []
        for cluster in self.clusters:
            out.append(
                {
                    "cluster_id": cluster.cluster_id,
                    "name": cluster.name,
                    "theme": cluster.theme,
                    "node_count": str(len(cluster.node_refs)),
                }
            )
        return out

    def all_refs(self) -> set[str]:
        return {ref for cluster in self.clusters for ref in cluster.node_refs}


# ----------------------------------------------------------------- 规则基线


def _components(context: PlanningContext, refs: list[str]) -> list[list[str]]:
    """在 `refs` 诱导的子图上求连通分量（并查集）。**确定性**：按输入顺序建集合。

    只看 `prerequisite` / `contains` / `depends_on` 三种 DAG 关系，不看 `related_to`
    与 `contrasts_with`：后者是「相关 / 对照」，把两个只靠 related_to 相连的节点
    并成一簇，会让「相关」悄悄变成「同属」。M4.4 早已把这两类排除在 DAG 之外，
    这里沿用同一判据。
    """
    index = {ref: i for i, ref in enumerate(refs)}
    parent = list(range(len(refs)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    for relation in context.relations:
        if relation.relation_type not in {"prerequisite", "contains", "depends_on"}:
            continue
        left = index.get(relation.source_ref)
        right = index.get(relation.target_ref)
        if left is None or right is None:
            continue
        union(left, right)

    groups: dict[int, list[str]] = {}
    for ref in refs:
        groups.setdefault(find(index[ref]), []).append(ref)
    # 分量内部按度数排（最中心的先），分量之间按最小度数降序 —— 保证稳定。
    ordered = [
        sorted(members, key=lambda r: (-context.degree_of(r), context.nodes[r].canonical_name, r))
        for members in groups.values()
    ]
    ordered.sort(key=lambda m: (-context.degree_of(m[0]), context.nodes[m[0]].canonical_name))
    return ordered


def _label_for(context: PlanningContext, refs: list[str]) -> tuple[str, str]:
    """给一簇起名与主题。

    命名优先级：最高度数节点的名字 → 领域标签 → 兜底词。**不用「簇 1」这种序号名**：
    序号名会让重跑生成出「簇 1 变成了簇 2」，人工审核意见全部失效。
    """
    if not refs:
        return ("Untitled", "")
    best = max(refs, key=lambda r: (context.degree_of(r), context.nodes[r].canonical_name))
    node = context.nodes[best]
    name = node.display_name or best
    themes = {context.domain_of(ref) for ref in refs}
    theme = next(iter(themes)) if len(themes) == 1 else "cross-domain"
    return (name, theme)


def plan_clusters_rule(context: PlanningContext) -> ClusterResult:
    """纯规则聚类：按领域 → 领域内连通分量。**AI 不可用时的基线。**"""
    result = ClusterResult()
    buckets: list[tuple[str, list[str]]] = []
    for bucket in context.domain_ordered():
        refs = [ref for ref in bucket.node_refs if ref in context.baseline_refs]
        if refs:
            buckets.append((bucket.domain_id, refs))
    # 基线里不属于任何 bucket 的（理论上不会发生，防御性保留）
    covered = {ref for _d, refs in buckets for ref in refs}
    leftover = sorted(context.baseline_refs - covered)
    if leftover:
        buckets.append((ORPHAN_DOMAIN, leftover))

    for domain_id, refs in buckets:
        for component in _components(context, refs):
            name, theme = _label_for(context, component)
            if domain_id and domain_id != ORPHAN_DOMAIN:
                theme = domain_id
            result.clusters.append(
                PlanningCluster(
                    cluster_id=cluster_id_for(component),
                    name=name,
                    theme=theme,
                    semantic_purpose=(
                        f"{len(component)} 个概念共享领域 {domain_id}"
                        if domain_id != ORPHAN_DOMAIN
                        else f"{len(component)} 个孤立概念"
                    ),
                    node_refs=component,
                    source=PlanningSource.RULE,
                    rationale="按领域与 DAG 连通分量划分",
                )
            )
    return result


# ----------------------------------------------------------------- AI 建议修复


def _is_generic(name: str) -> bool:
    return name.strip().lower() in _GENERIC_NAMES


def _dominant_domain(context: PlanningContext, refs: list[str]) -> str:
    counts: dict[str, int] = {}
    for ref in refs:
        key = context.domain_of(ref)
        counts[key] = counts.get(key, 0) + 1
    if not counts:
        return ORPHAN_DOMAIN
    return max(sorted(counts), key=lambda k: counts[k])


def _split_oversized(
    context: PlanningContext, refs: list[str], *, limit: int
) -> list[list[str]]:
    """把一个过大的簇按领域切开；同领域内再按连通分量切。

    这是 §4.2「不许按节点数量平均分组」的**反向保护**：不按数量均分，但也不许
    「一个簇装下大半图谱」。切法是结构的（领域 + 连通性），不是数量的。
    """
    if len(refs) <= limit:
        return [refs]
    by_domain: dict[str, list[str]] = {}
    for ref in refs:
        by_domain.setdefault(context.domain_of(ref), []).append(ref)
    if len(by_domain) == 1:
        components = _components(context, refs)
        # 单领域且连通分量只有一个（整个域全连通）时，只能按度数切成两半 ——
        # 这是唯一允许「按规模」切的情形，因为它已经没有别的结构信号可切。
        if len(components) == 1:
            ordered = sorted(
                refs,
                key=lambda r: (-context.degree_of(r), context.nodes[r].canonical_name, r),
            )
            half = max(1, len(ordered) // 2)
            return [ordered[:half], ordered[half:]]
        return components
    out: list[list[str]] = []
    for domain_id in sorted(by_domain):
        out.extend(_components(context, by_domain[domain_id]) or [by_domain[domain_id]])
    return out


def plan_clusters_with_suggestions(
    context: PlanningContext,
    suggestions: list[dict[str, Any]],
    *,
    preferences: UserPlanningPreferences | None = None,
) -> ClusterResult:
    """把模型给的簇建议修成合法簇。

    **修复顺序是有意的**：先剔非法引用（后面的判断才有意义），再处理重复归属
    （先到先得），再处理巨簇（切分会产生新节点集合），最后补漏（用规则补剩余）。
    反过来做会让「补漏」把本该剔除的节点又补回来。
    """
    result = ClusterResult()
    baseline = context.baseline_refs
    assigned: dict[str, str] = {}  # node_ref -> cluster_id
    drafted: list[tuple[str, list[str], dict[str, Any]]] = []

    for raw in suggestions:
        if not isinstance(raw, dict):
            result.repaired += 1
            continue
        name = str(raw.get("name") or "").strip()
        refs: list[str] = []
        dirty = 0
        for value in raw.get("node_refs") or []:
            ref = str(value or "").strip()
            if not ref:
                continue
            if ref not in baseline:
                # 不存在、被用户排除、或拼错 —— 一律剔除。**不静默收下**。
                dirty += 1
                continue
            if ref in assigned:
                dirty += 1
                continue
            if ref in refs:
                dirty += 1
                continue
            refs.append(ref)
        if dirty:
            result.repaired += dirty
            result.notes.append(
                f"簇 {name or '(unnamed)'} 的 {dirty} 个节点引用无效或重复归属，已剔除"
            )
        if not refs:
            result.repaired += 1
            result.notes.append(f"簇 {name or '(unnamed)'} 剔除后为空，已丢弃")
            continue
        for ref in refs:
            assigned[ref] = ""  # 占位，稍后写真实 id
        drafted.append((name, refs, raw))

    # 巨簇切分
    share_limit = max(2, int(len(baseline) * MAX_CLUSTER_SHARE))
    fine = preferences is not None and preferences.cluster_granularity is ClusterGranularity.FINE
    limit = min(share_limit, FINE_GRAINED_CLUSTER_SIZE) if fine else share_limit
    final: list[tuple[str, list[str], dict[str, Any]]] = []
    for name, refs, raw in drafted:
        if len(refs) > limit:
            parts = _split_oversized(context, refs, limit=limit)
            result.repaired += len(parts) - 1
            result.notes.append(
                f"簇 {name or '(unnamed)'} 含 {len(refs)} 个节点，超过上限 {limit}，"
                f"按领域/连通性切成 {len(parts)} 个"
            )
            for part in parts:
                final.append((name, part, raw))
        else:
            domains = {context.domain_of(ref) for ref in refs}
            if len(domains) > MAX_DOMAINS_PER_CLUSTER:
                result.notes.append(
                    f"簇 {name or '(unnamed)'} 跨 {len(domains)} 个领域（>{MAX_DOMAINS_PER_CLUSTER}），"
                    "保留但在审核时建议拆分"
                )
            final.append((name, refs, raw))

    # 补漏：剩下的基线节点用规则分成簇
    covered = {ref for _n, refs, _r in final for ref in refs}
    missing = baseline - covered
    if missing:
        result.notes.append(
            f"{len(missing)} 个节点未被模型分配，已按领域与连通性补成 "
            f"{len(_components(context, sorted(missing)))} 个簇"
        )
        for component in _components(context, sorted(missing)):
            final.append(("", component, {}))

    # 组装：名字修复 + id 派生
    seen_ids: set[str] = set()
    for name, refs, raw in final:
        cluster_id = cluster_id_for(refs)
        if cluster_id in seen_ids:
            # 同成员集合出现两次（模型给了两个同义簇）—— 合并进第一个。
            result.repaired += 1
            result.notes.append(f"簇 {name or '(unnamed)'} 与已有簇成员完全重复，已合并")
            continue
        seen_ids.add(cluster_id)

        domain = _dominant_domain(context, refs)
        label, theme = _label_for(context, refs)
        final_name = name.strip()
        if not final_name or _is_generic(final_name):
            if name.strip():
                result.notes.append(f"簇名 {name.strip()!r} 过于笼统，已改为结构名 {label!r}")
            final_name = label
        theme_value = str(raw.get("theme") or "").strip() or theme
        purpose = str(raw.get("semantic_purpose") or "").strip()
        if not purpose:
            purpose = f"围绕 {final_name} 的 {len(refs)} 个概念"
        result.clusters.append(
            PlanningCluster(
                cluster_id=cluster_id,
                name=final_name[:120],
                theme=theme_value[:200],
                semantic_purpose=purpose[:400],
                node_refs=refs,
                source=PlanningSource.AI if raw else PlanningSource.RULE,
                rationale=str(raw.get("rationale") or "").strip()[:400],
            )
        )

    return result


def plan_clusters(
    context: PlanningContext,
    *,
    suggestions: list[dict[str, Any]] | None = None,
    preferences: UserPlanningPreferences | None = None,
) -> ClusterResult:
    """入口：有建议走建议，没建议走规则。**两条路都保证覆盖完整、无重复。**"""
    if suggestions:
        return plan_clusters_with_suggestions(context, suggestions, preferences=preferences)
    return plan_clusters_rule(context)


__all__ = [
    "FINE_GRAINED_CLUSTER_SIZE",
    "MAX_CLUSTER_SHARE",
    "MAX_DOMAINS_PER_CLUSTER",
    "ClusterResult",
    "plan_clusters",
    "plan_clusters_rule",
    "plan_clusters_with_suggestions",
]
