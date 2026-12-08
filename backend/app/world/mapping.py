"""M5.1 知识 → 空间的映射规则（§3）与关系 → 连接的映射规范（§4）。

**三条设计原则**

1. **AI 与确定性分开**（§5）。本模块只有确定性规则，零 LLM 调用。AI 将来只在
   `SemanticPlan`（分组建议 / 建筑主题命名 / 空间风格）这一层出建议，且建议必须
   通过本模块的规则过滤才能影响布局。理由：LLM 出坐标不可复现，而出「哪些节点
   归到一起」是可验证的语义判断。

2. **不是每个节点都变建筑**（§3）。一个 100 节点图谱若一节点一楼，城市变成停车场。
   规则：hub（度数 ≥ 阈值）→ 建筑；其余节点 → 所属 hub 建筑内的房间 + 房间里的
   记忆锚点。没有父节点的孤立节点 → 所属城区的 `orphan_node_refs`（区级广场）。

3. **关系映射是查表，不是恒等**（§4）。同一 `prerequisite` 跨区是主干道、同区是
   区内路；`contains` 是垂直归属而非道路。表在 `_CONNECTION_TABLE`，可单测。

**为什么不在这里读 DB**：映射是 `GraphSnapshot → SemanticPlan` 的纯函数，
输入是 M4.4 快照的字典形状。这样单测不需要 PG，且「同输入同输出」可被
`checksum` 验证。
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from app.world.schemas import (
    AnchorKind,
    ConnectionKind,
    TraceRef,
    WorldGenerationConfig,
    stable_id,
)

# ----------------------------------------------------------------- 常量

#: 无 domain 的节点归到这个兜底域。**刻意用真实名称而不是 None**：
#: 一个 `domain_id=None` 的城区会污染下游每一处 `if domain`。
ORPHAN_DOMAIN = "unclassified"
ORPHAN_DOMAIN_LABEL = "未分类知识"
ORPHAN_DOMAIN_LABEL_CN = "未归类"

#: 六种 relation_type → 空间形态。值为 `(同区形态, 跨区形态)`。
#: 第一项用于 source/target 同 district，第二项用于跨 district。
_CONNECTION_TABLE: dict[str, tuple[ConnectionKind, ConnectionKind]] = {
    "prerequisite": (ConnectionKind.LOCAL_ROAD, ConnectionKind.TRUNK_ROAD),
    "contains": (ConnectionKind.HIERARCHY_LINK, ConnectionKind.HIERARCHY_LINK),
    "depends_on": (ConnectionKind.DEPENDENCY_LINK, ConnectionKind.DEPENDENCY_LINK),
    "related_to": (ConnectionKind.SPAN_BRIDGE, ConnectionKind.SPAN_BRIDGE),
    "implements": (ConnectionKind.IMPL_CONDUIT, ConnectionKind.IMPL_CONDUIT),
    "contrasts_with": (ConnectionKind.CONTRAST_CHANNEL, ConnectionKind.CONTRAST_CHANNEL),
}

#: 有向关系集合。`related_to` / `contrasts_with` 语义上无方向（对照与相关是对称的）。
_UNDIRECTED = frozenset({"related_to", "contrasts_with"})

#: 渲染提示：宽度 / 是否流动光带（docs/03 §4.4）。
_GEOMETRY_HINTS: dict[ConnectionKind, tuple[float, bool]] = {
    ConnectionKind.TRUNK_ROAD: (1.6, True),
    ConnectionKind.LOCAL_ROAD: (1.2, True),
    ConnectionKind.HIERARCHY_LINK: (0.8, False),
    ConnectionKind.DEPENDENCY_LINK: (0.6, False),
    ConnectionKind.SPAN_BRIDGE: (0.9, False),
    ConnectionKind.IMPL_CONDUIT: (0.5, False),
    ConnectionKind.CONTRAST_CHANNEL: (0.7, False),
    ConnectionKind.ORPHAN_DOCK: (0.5, False),
}

#: DAG 关系（M4.4 `DAG_RELATION_TYPES` 同集合）。只有它们允许用于「层级归属」判定。
DAG_RELATION_TYPES = frozenset({"prerequisite", "contains", "depends_on"})

#: 分类 → 记忆锚点类型。M4.4 `GraphNode.category` 五值：
#: concept / skill / fact / procedure / meta。
_CATEGORY_ANCHOR: dict[str, AnchorKind] = {
    "concept": AnchorKind.CORE_DEFINITION,
    "fact": AnchorKind.QUOTE,
    "procedure": AnchorKind.ANALOGY,
    "skill": AnchorKind.PITFALL,
    "meta": AnchorKind.RELATION,
}


# ----------------------------------------------------------------- 中间表示


@dataclass(slots=True)
class NodeView:
    """从 M4.4 快照节点洗出来的视图。字段名对齐 `graph_nodes`。"""

    ref: str                      # source_ref（M4.2 plan node id），蓝图里作主键
    slug: str                     # graph_nodes.slug，commit 后才有
    canonical_name: str
    definition: str = ""
    explanation: str = ""
    category: str = "concept"
    difficulty: str = "foundation"
    aliases: tuple[str, ...] = ()
    domain_id: str = ""
    estimated_hours: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def display_name(self) -> str:
        return self.canonical_name or self.slug or self.ref

    def trace(self) -> TraceRef:
        return TraceRef(
            source_ref=self.ref,
            graph_node_slug=self.slug,
            canonical_name=self.canonical_name,
            domain_id=self.domain_id,
            category=self.category,
            difficulty=self.difficulty,
        )


@dataclass(slots=True)
class RelationView:
    """从快照关系洗出来的视图。字段名对齐 `graph_relations`。"""

    slug: str
    source_ref: str
    target_ref: str
    relation_type: str
    weight: float
    reason: str
    evidence_status: str = "unsupported"

    @property
    def directed(self) -> bool:
        return self.relation_type not in _UNDIRECTED


@dataclass(slots=True)
class DomainView:
    """一个知识域（= 一个城区的原料）。"""

    domain_id: str
    label: str
    nodes: list[NodeView] = field(default_factory=list)
    #: 区内度数（只算同区端点），用于挑 hero 建筑。
    total_degree: int = 0


@dataclass(slots=True)
class SemanticPlan:
    """**确定性映射的完整产物**，供 layout 消费。

    这一层是 AI 与几何之间的接缝：将来 AI 只被允许修改 `labels` / `style` /
    `building_names`，而 `domains` 的成员关系、`hubs` 判定、`orphans` 归类都由
    本模块确定性算出。
    """

    domains: list[DomainView] = field(default_factory=list)
    relations: list[RelationView] = field(default_factory=list)
    #: node ref → (domain_id, degree)
    degrees: dict[str, int] = field(default_factory=dict)
    #: domain_id → 被判定为 hub（→ 建筑）的 node refs，顺序稳定。
    hubs: dict[str, list[str]] = field(default_factory=dict)
    #: domain_id → 非 hub 的 node refs（→ 房间/锚点）
    members: dict[str, list[str]] = field(default_factory=dict)
    #: domain_id → 无任何关系边的孤立 node refs（→ 区级广场）
    orphans: dict[str, list[str]] = field(default_factory=dict)
    #: M5.2 接缝：hub node ref → 该建筑内部应收的成员 node refs（有序）。
    #: 空字典 = 保持 M5.1 的轮流分配，行为逐字节不变。AI 规划过的楼内组织
    #: 通过它落地；没有条目的建筑仍走轮流分配，所以「AI 只规划了一部分」
    #: 不会让其余建筑的房间凭空消失。
    room_plan: dict[str, list[str]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def node(self, ref: str) -> NodeView | None:
        for domain in self.domains:
            for item in domain.nodes:
                if item.ref == ref:
                    return item
        return None

    def domain_of(self, ref: str) -> str:
        for domain in self.domains:
            for item in domain.nodes:
                if item.ref == ref:
                    return domain.domain_id
        return ORPHAN_DOMAIN

    @property
    def node_count(self) -> int:
        return sum(len(d.nodes) for d in self.domains)


# ----------------------------------------------------------------- 节点归一


def _first_present(payload: dict[str, Any], *keys: str) -> str:
    """按顺序取第一个非空字符串。M4.4 快照在 M4.5 前后字段名有过 migration。"""
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _metadata_of(payload: dict[str, Any]) -> dict[str, Any]:
    meta = payload.get("metadata")
    return meta if isinstance(meta, dict) else {}


def normalize_node(payload: dict[str, Any], *, index: int) -> NodeView | None:
    """把一条快照节点洗成 `NodeView`。返回 None 表示这条数据不可用（缺标识）。

    字段路径的兼容处理（M4.5 实测快照形状）：
    - `source_ref` 是 M4.2 的 plan node id，**M5 用它当主键**，因为 build 阶段
      还没有 `graph_nodes.slug`。
    - `canonical_name` 在早期草稿里可能是 `name`；`category` 可能是 `node_type`。
    - `domain_id` 在 `metadata` 里（M4.2 的领域归属），不在节点顶层。
    """
    ref = _first_present(payload, "source_ref", "sourceRef", "node_ref", "slug", "id")
    if not ref:
        return None
    slug = _first_present(payload, "slug")
    if not slug and ref.startswith("node-"):
        # 兜底：M4.2 plan node id 形如 `node-core-01`，与 graph_nodes.slug 同前缀
        # 但后缀规则不同，只能留空（trace 侧允许 slug 为空）。
        slug = ""
    meta = _metadata_of(payload)
    domain_id = _first_present(meta, "domain_id", "domainId")
    if not domain_id:
        domain_id = _first_present(payload, "domain_id", "domain")
    if not domain_id:
        # 用 canonical_name 的前缀兜底太脆弱；宁可进 unclassified 也不猜。
        domain_id = ORPHAN_DOMAIN
    hours = meta.get("estimated_hours") or meta.get("estimatedHours") or 0.0
    try:
        estimated = float(hours)
    except (TypeError, ValueError):
        estimated = 0.0
    aliases_raw = payload.get("aliases")
    aliases = tuple(
        str(a) for a in aliases_raw if isinstance(a, (str, int, float))
    ) if isinstance(aliases_raw, list) else ()
    return NodeView(
        ref=ref,
        slug=slug,
        canonical_name=_first_present(payload, "canonical_name", "canonicalName", "name", "title")
        or f"node-{index:03d}",
        definition=_first_present(payload, "definition", "summary"),
        explanation=_first_present(payload, "explanation", "detail"),
        category=_first_present(payload, "category", "node_type", "nodeType") or "concept",
        difficulty=_first_present(payload, "difficulty") or "foundation",
        aliases=aliases,
        domain_id=domain_id,
        estimated_hours=estimated,
        raw=payload,
    )


def normalize_relation(
    payload: dict[str, Any],
    *,
    known_refs: Iterable[str],
    index: int,
) -> RelationView | None:
    """洗一条关系。端点不在节点集合内 → 丢弃并留 warning（由调用方收集）。"""
    source = _first_present(payload, "source_ref", "sourceRef", "source_node_id", "sourceId")
    target = _first_present(payload, "target_ref", "targetRef", "target_node_id", "targetId")
    if not source or not target or source == target:
        return None
    known = set(known_refs)
    if source not in known or target not in known:
        return None
    relation_type = _first_present(payload, "relation_type", "relationType", "relation") or "related_to"
    if relation_type not in _CONNECTION_TABLE:
        # 未知关系类型不静默丢弃：退化成 related_to 并留痕（由调用方记 warning）。
        relation_type = "related_to"
    weight_raw = payload.get("weight", 0.5)
    try:
        weight = float(weight_raw)
    except (TypeError, ValueError):
        weight = 0.5
    weight = min(max(weight, 0.0), 1.0)
    slug = _first_present(payload, "slug") or stable_id("r", source, target, relation_type)
    return RelationView(
        slug=slug,
        source_ref=source,
        target_ref=target,
        relation_type=relation_type,
        weight=weight,
        reason=_first_present(payload, "reason", "explanation"),
        evidence_status=_first_present(payload, "evidence_status", "evidenceStatus") or "unsupported",
    )


# ----------------------------------------------------------------- 分组


def _degree_map(relations: Iterable[RelationView]) -> dict[str, int]:
    """无向度数：入 + 出都算。孤立节点 = 度数 0。"""
    degrees: dict[str, int] = {}
    for rel in relations:
        degrees[rel.source_ref] = degrees.get(rel.source_ref, 0) + 1
        degrees[rel.target_ref] = degrees.get(rel.target_ref, 0) + 1
    return degrees


def _group_by_domain(
    nodes: list[NodeView],
    *,
    group_by_domain: bool,
) -> dict[str, list[NodeView]]:
    buckets: dict[str, list[NodeView]] = {}
    for node in nodes:
        key = node.domain_id if group_by_domain else "all"
        buckets.setdefault(key, []).append(node)
    return buckets


def _order_nodes(nodes: list[NodeView], degrees: dict[str, int]) -> list[NodeView]:
    """组内排序：度数降序 → estimated_hours 降序 → ref 升序。

    第三项是**决定性 tie-break**：没有它，同度同工时的节点顺序取决于输入顺序，
    checksum 就不稳定。
    """
    return sorted(
        nodes,
        key=lambda n: (-degrees.get(n.ref, 0), -n.estimated_hours, n.ref),
    )


def _pick_hubs(
    ordered: list[NodeView],
    degrees: dict[str, int],
    *,
    threshold: int,
    limit: int,
) -> tuple[list[NodeView], list[NodeView]]:
    """返回 (hubs, members)。孤立节点（度数 0）**永远不进 hub**。

    规则（§3「不要强制所有知识节点都生成独立建筑」）：
    1. 度数 ≥ threshold → 候选 hub。
    2. 候选 hub 数还要受「域规模的三分之一」上限约束 —— 否则小域里所有节点都
       达标，全部变成建筑、一个房间都不剩，「主题→建筑 / 概念→房间」的层级
       直接塌成一层。一个域至少留 1 栋楼（空地块在 3D 里等于没有这个区）。
    3. 若没有任何节点达标，从**度数 > 0** 的节点里取度数最高的当 hub。
    4. 若整个域都是孤立节点（度数全 0），才允许退化：取第一个当 hub，其余进
       `orphans`。
    5. hub 数上限 = `max_buildings_per_district`。
    """
    if not ordered:
        return [], []
    connected = [n for n in ordered if degrees.get(n.ref, 0) > 0]
    hits = [n for n in connected if degrees.get(n.ref, 0) >= threshold]
    if not hits:
        hits = connected[:1] if connected else ordered[:1]
    # 「三分之一」上限：域越大允许多几栋楼，但永远留出成员做房间。
    share_cap = max(1, math.ceil(len(ordered) / 3))
    hubs = hits[: max(1, min(limit, share_cap))]
    hub_refs = {n.ref for n in hubs}
    members = [n for n in ordered if n.ref not in hub_refs]
    return hubs, members


def build_semantic_plan(
    snapshot: dict[str, Any],
    *,
    config: WorldGenerationConfig,
) -> SemanticPlan:
    """`graph_version.snapshot` → `SemanticPlan`。**纯函数，确定性**。

    快照形状（M4.5 实测）：
      {"nodes": [...], "relations": [...], "evidence_bindings": [...],
       "merge_suggestions": [...], "conflicts": [...], "rejections": [...]}
    """
    raw_nodes = snapshot.get("nodes") or []
    raw_relations = snapshot.get("relations") or []
    if not isinstance(raw_nodes, list):
        raw_nodes = []

    plan = SemanticPlan()
    nodes: list[NodeView] = []
    for index, payload in enumerate(raw_nodes):
        if not isinstance(payload, dict):
            plan.warnings.append(f"node#{index}: non-object payload skipped")
            continue
        view = normalize_node(payload, index=index)
        if view is None:
            plan.warnings.append(f"node#{index}: missing identifier, skipped")
            continue
        nodes.append(view)

    # 同 ref 重复：保留信息量最大的一条（definition 长度最大），留 warning。
    deduped: dict[str, NodeView] = {}
    for node in nodes:
        previous = deduped.get(node.ref)
        if previous is None:
            deduped[node.ref] = node
        else:
            plan.warnings.append(f"duplicate node ref {node.ref}: kept the richer record")
            if len(node.definition) > len(previous.definition):
                deduped[node.ref] = node
    nodes = list(deduped.values())

    refs = {n.ref for n in nodes}
    relations: list[RelationView] = []
    for index, payload in enumerate(raw_relations):
        if not isinstance(payload, dict):
            plan.warnings.append(f"relation#{index}: non-object payload skipped")
            continue
        view = normalize_relation(payload, known_refs=refs, index=index)
        if view is None:
            plan.warnings.append(f"relation#{index}: endpoint missing from node set, skipped")
            continue
        relations.append(view)

    # 同 (source,target,type) 重复：保留 weight 更高者。
    edge_index: dict[tuple[str, str, str], int] = {}
    kept: list[RelationView] = []
    for rel in relations:
        key = (rel.source_ref, rel.target_ref, rel.relation_type)
        existing = edge_index.get(key)
        if existing is None:
            edge_index[key] = len(kept)
            kept.append(rel)
        else:
            plan.warnings.append(f"duplicate relation {key}: kept higher weight")
            if rel.weight > kept[existing].weight:
                kept[existing] = rel
    relations = kept

    plan.relations = sorted(relations, key=lambda r: (r.source_ref, r.target_ref, r.relation_type))
    degrees = _degree_map(plan.relations)
    plan.degrees = degrees

    buckets = _group_by_domain(nodes, group_by_domain=config.buildings.group_by_domain)
    if len(buckets) > config.districts.max_districts:
        # 超上限：把成员最少的域并入成员最多的域（保序、确定性），留 warning。
        ordered_domains = sorted(
            buckets.items(), key=lambda kv: (-len(kv[1]), kv[0])
        )
        keep = dict(ordered_domains[: config.districts.max_districts])
        for domain_id, items in ordered_domains[config.districts.max_districts:]:
            target = sorted(keep.items(), key=lambda kv: (-len(kv[1]), kv[0]))[0][0]
            keep[target].extend(items)
            plan.warnings.append(
                f"domain {domain_id} merged into {target}: exceeds max_districts="
                f"{config.districts.max_districts}"
            )
        buckets = {k: sorted(v, key=lambda n: n.ref) for k, v in keep.items()}

    for domain_id in sorted(buckets):
        bucket = buckets[domain_id]
        ordered = _order_nodes(bucket, degrees)
        hubs, members = _pick_hubs(
            ordered,
            degrees,
            threshold=config.buildings.hub_degree_threshold,
            limit=config.buildings.max_buildings_per_district,
        )
        orphans = [
            n.ref for n in bucket
            if degrees.get(n.ref, 0) == 0 and n.ref not in {h.ref for h in hubs}
        ]
        internal_degree = sum(
            1
            for rel in plan.relations
            if rel.source_ref in {n.ref for n in bucket} and rel.target_ref in {n.ref for n in bucket}
        )
        plan.domains.append(
            DomainView(
                domain_id=domain_id,
                label=ORPHAN_DOMAIN_LABEL if domain_id == ORPHAN_DOMAIN else domain_id,
                nodes=ordered,
                total_degree=internal_degree,
            )
        )
        plan.hubs[domain_id] = [n.ref for n in hubs]
        plan.members[domain_id] = [n.ref for n in members]
        plan.orphans[domain_id] = orphans

    plan.domains.sort(key=lambda d: (-d.total_degree, d.domain_id))
    if not plan.domains:
        plan.warnings.append("snapshot contains no usable node; blueprint will be empty")
    return plan


# ----------------------------------------------------------------- 关系 → 连接


def connection_kind_for(
    relation_type: str,
    *,
    cross_district: bool,
) -> ConnectionKind:
    """关系类型 + 是否跨区 → 空间形态。表里没有的类型退化成支路并留痕。"""
    pair = _CONNECTION_TABLE.get(relation_type)
    if pair is None:
        return ConnectionKind.DEPENDENCY_LINK
    return pair[1] if cross_district else pair[0]


def connection_geometry(kind: ConnectionKind) -> tuple[float, bool]:
    """形态 → (宽度, 是否流动光带)。"""
    return _GEOMETRY_HINTS.get(kind, (0.6, False))


def evidence_status_of(
    relation: RelationView,
    *,
    propagate: bool,
) -> str:
    """连接上带的证据状态。**来自 M4.4 的规则算值，不是模型自报。**

    `propagate=False` 时统一写 `unspecified` —— 让消费者一眼看出「这一版没带证据
    状态」，而不是把空字符串误读成「无证据支持」。
    """
    if not propagate:
        return "unspecified"
    return relation.evidence_status or "unsupported"


def anchor_kind_for(node: NodeView) -> AnchorKind:
    """节点分类 → 记忆锚点类型。未知分类退化成核心定义（最不失真的一种）。"""
    return _CATEGORY_ANCHOR.get(node.category, AnchorKind.CORE_DEFINITION)


def domain_label_and_color(
    domain_id: str,
    *,
    palette: list[str],
) -> tuple[str, str]:
    """域 → (显示名, 强调色)。色 = `hash(domain) % len(palette)`（docs/03 §4.6）。

    哈希必须走 sha256 前缀，不能用内置 `hash()`（PYTHONHASHSEED 随机盐会让同一
    域在不同进程拿到不同颜色，checksum 立刻不稳定）。
    """
    label = ORPHAN_DOMAIN_LABEL if domain_id == ORPHAN_DOMAIN else domain_id
    digest = hashlib.sha256(domain_id.encode("utf-8")).hexdigest()
    index = int(digest[:8], 16) % max(1, len(palette))
    return label, palette[index]


def district_signature_for(domain: DomainView, *, difficulty_kind: dict[str, str]) -> str:
    """域的主建筑类型 = 该域节点里最高难度对应的 kind。

    平局取「更高难度优先」的声明序，再退化到 `difficulty_kind` 的默认值，
    保证确定性（不依赖节点遍历顺序）。
    """
    order = ["foundation", "intermediate", "advanced"]
    best = "foundation"
    for node in domain.nodes:
        if node.difficulty in order and order.index(node.difficulty) > order.index(best):
            best = node.difficulty
    return difficulty_kind.get(best, "knowledge-tower")


__all__ = [
    "DAG_RELATION_TYPES",
    "ORPHAN_DOMAIN",
    "ORPHAN_DOMAIN_LABEL",
    "ORPHAN_DOMAIN_LABEL_CN",
    "DomainView",
    "NodeView",
    "RelationView",
    "SemanticPlan",
    "anchor_kind_for",
    "build_semantic_plan",
    "connection_geometry",
    "connection_kind_for",
    "district_signature_for",
    "domain_label_and_color",
    "evidence_status_of",
    "normalize_node",
    "normalize_relation",
]
