"""装配（§3 最后一步）：`PlanningDraftContent` → M5.1 `WorldBlueprint`。

**这个模块只做一件事：把已审的语义意图翻译成 M5.1 的 `SemanticPlan`，再交给
`build_layout` 派生几何。** 它不自己算坐标、不自己判 hub、不自己挑建筑类型。

三条边界：

1. **不写坐标。** 所有位置由 `app/world/layout.py` 从 `domain_id` + `seed` 派生。
   规划层给的 `district_id` / `building_id` 恰好是 layout 会算出的同名哈希，所以
   「规划对象」与「空间对象」是同一个 ID，不需要映射表（M5.2-PLAN §2）。

2. **不替换几何层。** 传给 `assemble_blueprint(semantic_plan=...)` 的 plan 只影响
   `domains` / `hubs` / `members` / `room_plan` / `orphans`，`build_layout` 的槽位、
   碰撞解算、量化和房间上限全都照常生效。规划错了会被几何层再挡一次。

3. **连接不改写。** 蓝图里的 `SpatialConnection` 由 `build_layout` 自己从
   `SemanticPlan.relations` 生成；规划阶段的 `SpatialRelationPlan` 是**同一条规则表**
   提前算的预览。装配后本模块负责逐条对账（`verify_connections`），不一致就报，
   而不是悄悄用规划版覆盖几何版 —— 覆盖会让「蓝图 = 事实」这条契约失效。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.world.builder import assemble_blueprint, world_id_for
from app.world.layout import LayoutResult
from app.world.mapping import DomainView, NodeView, SemanticPlan
from app.world.schemas import (
    WorldBlueprint,
    WorldGenerationConfig,
)
from app.world_planning.context import PlanningContext
from app.world_planning.schemas import (
    PlanningDraftContent,
    SpatialRelationPlan,
)
from app.world_planning.spatial import RelationResult


@dataclass(slots=True)
class AssembledWorld:
    """装配结果。`mismatches` 非空表示规划预览与几何产物不一致。"""

    blueprint: WorldBlueprint
    layout: LayoutResult
    plan: SemanticPlan
    mismatches: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def stats(self) -> dict[str, int]:
        return {
            "districts": len(self.blueprint.districts),
            "buildings": self.layout.building_count,
            "rooms": self.layout.room_count,
            "anchors": self.layout.anchor_count,
            "connections": len(self.blueprint.connections),
        }


def _ordered_nodes(context: PlanningContext, refs: list[str]) -> list[NodeView]:
    """按 (度数降序, 名称升序, ref 升序) 排 —— 与 `mapping._order_nodes` 同款。

    顺序决定「谁是第 0 个建筑（hero）」和「房间按什么序落层」，所以必须确定性，
    且不能依赖 dict 插入顺序。
    """
    nodes: list[NodeView] = []
    for ref in refs:
        node = context.nodes.get(ref)
        if node is not None:
            nodes.append(node)
    nodes.sort(
        key=lambda n: (
            -context.degree_of(n.ref),
            n.canonical_name,
            n.ref,
        )
    )
    return nodes


def semantic_plan_from(
    content: PlanningDraftContent,
    context: PlanningContext,
    *,
    relations: RelationResult | None = None,
) -> SemanticPlan:
    """`PlanningDraftContent` → `SemanticPlan`。**这是 M5.2 与 M5.1 的唯一接缝。**

    `SemanticPlan` 的语义是「哪些节点在同一区、哪几个当 hub、其余怎么分房间」，
    正好是规划草稿决定的东西；它不含坐标，所以把 AI 的意图塞进来不会让几何变成
    「AI 摆的」。
    """
    plan = SemanticPlan()
    buildings_by_district: dict[str, list[str]] = {}
    for building in content.buildings:
        buildings_by_district.setdefault(building.district_id, []).append(building.building_id)
    room_plan: dict[str, list[str]] = {}
    for building in content.buildings:
        if building.node_refs:
            room_plan[building.hub_ref] = list(building.node_refs)

    hub_refs_all: set[str] = set()
    for district in content.districts:
        nodes = _ordered_nodes(context, district.node_refs)
        if not nodes:
            plan.warnings.append(
                f"district {district.district_id} has no resolvable node; skipped in layout"
            )
            continue
        district_buildings = [
            b for b in content.buildings if b.district_id == district.district_id
        ]
        # hub 顺序 = 楼在草稿里的顺序（第一个会是 hero）。只有能解析成节点的 hub 才算。
        hubs = [b.hub_ref for b in district_buildings if b.hub_ref in context.nodes]
        if not hubs:
            # 没楼就退化成「度数最高者当唯一 hub」，保证这个区不空。
            hubs = [nodes[0].ref]
        hub_refs_all.update(hubs)
        members = [n.ref for n in nodes if n.ref not in set(hubs)]
        internal_degree = sum(
            1
            for rel in context.relations
            if rel.source_ref in {n.ref for n in nodes}
            and rel.target_ref in {n.ref for n in nodes}
        )
        plan.domains.append(
            DomainView(
                domain_id=district.domain_key,
                label=district.name,
                nodes=nodes,
                total_degree=internal_degree,
            )
        )
        plan.hubs[district.domain_key] = hubs
        plan.members[district.domain_key] = members
        plan.orphans[district.domain_key] = [
            ref for ref in members if context.degree_of(ref) == 0
        ]

    plan.room_plan = room_plan
    plan.degrees = {ref: context.degree_of(ref) for ref in context.baseline_refs}
    plan.relations = list(context.relations)
    if relations is not None and relations.skipped:
        plan.warnings.append(
            f"{len(relations.skipped)} source relation(s) were dropped before assembly "
            "(endpoints outside this plan); see the planning draft's skipped list"
        )
    # 域序：节点数降序 → 总度数降序 → domain_id 升序，与 build_semantic_plan 一致，
    # 否则同一份内容在不同实现里会拿到不同的城区排列。
    plan.domains.sort(key=lambda d: (-len(d.nodes), -d.total_degree, d.domain_id))
    return plan


def assemble_from_plan(
    content: PlanningDraftContent,
    context: PlanningContext,
    *,
    config: WorldGenerationConfig,
    owner: str,
    graph_id: str,
    graph_version: int,
    snapshot: dict[str, Any],
    world_id: str = "",
    blueprint_version: int = 1,
    previous: dict[str, Any] | None = None,
    relations: RelationResult | None = None,
) -> AssembledWorld:
    """完整装配：语义层插值 → 几何派生 → 对账。"""
    plan = semantic_plan_from(content, context, relations=relations)
    resolved_world = world_id or world_id_for(
        owner=owner, graph_id=graph_id, config=config
    )
    blueprint, layout, used_plan = assemble_blueprint(
        snapshot,
        owner=owner,
        graph_id=graph_id,
        graph_version=graph_version,
        config=config,
        world_id=resolved_world,
        blueprint_version=blueprint_version,
        previous=previous,
        semantic_plan=plan,
    )
    mismatches = verify_connections(content, blueprint)
    warnings: list[str] = []
    if mismatches:
        warnings.append(
            f"{len(mismatches)} planned spatial relation(s) do not match the generated "
            "blueprint; the blueprint is authoritative and the draft should be regenerated"
        )
    return AssembledWorld(
        blueprint=blueprint,
        layout=layout,
        plan=used_plan,
        mismatches=mismatches,
        warnings=warnings,
    )


def verify_connections(
    content: PlanningDraftContent, blueprint: WorldBlueprint
) -> list[str]:
    """规划预览 vs 蓝图实际连接：逐条对账（§4.5「映射可追溯」的证据）。

    只比三件事：`relation_slug` 是否都在、`kind` 是否一致、`cross_district` 是否一致。
    宽度/弯曲/朝向由几何算，规划阶段本来就不该给出确定值（`_GEOMETRY_HINTS` 只是
    预览用），所以不比。
    """
    actual = {c.relation_slug: c for c in blueprint.connections}
    problems: list[str] = []
    for planned in content.spatial_relations:
        real = actual.get(planned.relation_slug)
        if real is None:
            problems.append(
                f"{planned.relation_slug}: planned but absent from the blueprint"
            )
            continue
        if real.kind != planned.kind:
            problems.append(
                f"{planned.relation_slug}: planned kind {planned.kind.value}, "
                f"blueprint has {real.kind.value}"
            )
        if bool(real.cross_district) != bool(planned.cross_district):
            problems.append(
                f"{planned.relation_slug}: cross_district planned="
                f"{planned.cross_district}, blueprint={real.cross_district}"
            )
    return problems


def backfill_endpoints(
    content: PlanningDraftContent, blueprint: WorldBlueprint
) -> list[SpatialRelationPlan]:
    """把规划记录的两端从 building 细化到 room（能细化才细化）。

    规划阶段只知道「节点落在哪栋楼」；装配后 `trace_index` 才知道「落在哪个房间」。
    细化后审核者看到的连接是「A 楼 3 层到 B 楼 1 层」，仍是同一条知识关系。
    """
    trace = blueprint.trace_index
    out: list[SpatialRelationPlan] = []
    for planned in content.spatial_relations:
        source = trace.get(planned.source_ref) or planned.source_object_id
        target = trace.get(planned.target_ref) or planned.target_object_id
        out.append(planned.model_copy(update={"source_object_id": source, "target_object_id": target}))
    return out


__all__ = [
    "AssembledWorld",
    "assemble_from_plan",
    "backfill_endpoints",
    "semantic_plan_from",
    "verify_connections",
]
