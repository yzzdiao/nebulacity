"""空间语义规划（§4.5）：知识关系 → 空间连接。

**这个模块里没有 AI**

关系的空间形态不是审美选择，是语义承诺：prerequisite 必须是一条**有方向的、
先学→后学**的路径；contains 是层级归属，画成路等于把「A 包含 B」降级成「A 通向 B」；
related_to 是对称的跨区通路，画成有向依赖就是错的。这些判断在 `app/world/mapping.py`
里已经写成一张表（`_CONNECTION_TABLE`），M5.2 只做两件事：

1. **把表查出来提前落在草稿里**，让审核者在确认前就看见「这条 prerequisite 会变成
   跨区主干道」；
2. **保证每条落下的记录都能回溯到原始 `KnowledgeRelation`**（保留 `relation_slug`
   与 `relation_type`），并且装配后与 `build_layout` 的实际产物逐条对得上。

**为什么要提前落表而不是等装配时算**

装配（`build_layout`）产出的 `SpatialConnection` 只有 `connection_id` 与两端对象 ID，
没有「它来自哪条知识关系」的字段 —— 那是 M5.1 契约（连接是空间对象，不背知识）。
如果 M5.2 不在这里留一份映射，审核者看到的世界里就只剩下「A 楼到 B 楼有条路」，
无从判断这条路是不是本该是层级归属。所以规划层必须自己记这张表，并在确认时
用 `validator` 双向核对。

**端点解析用 building，装配时细化到 room**

规划阶段知道「节点落在哪栋楼」，装配阶段才知道「落在哪个房间」（房间分区由
`_split_by_room_plan` 决定）。所以这里先填 `source_object_id = building_id`，装配时
若能细化到 room 就覆盖掉 —— 两步都保留原始 `source_ref`/`target_ref`，追溯不断。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.world.mapping import (
    DAG_RELATION_TYPES,
    connection_geometry,
    connection_kind_for,
    evidence_status_of,
)
from app.world_planning.buildings import BuildingResult
from app.world_planning.context import PlanningContext
from app.world_planning.schemas import (
    PLANNING_RELATION_TYPES,
    DistrictPlan,
    PlanningDraftContent,
    PlanningSource,
    SpatialRelationPlan,
)

#: 六种关系里哪些是「必须覆盖」的声音。缺了不报错（图谱本身可能没有），
#: 但要在 `notes` 里说出来 —— 静默地少画一种关系，审核者会以为图谱只有五种。
EXPECTED_RELATION_TYPES = tuple(sorted(PLANNING_RELATION_TYPES))


@dataclass(slots=True)
class RelationResult:
    relations: list[SpatialRelationPlan] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    repaired: int = 0
    notes: list[str] = field(default_factory=list)

    def covered_types(self) -> list[str]:
        return sorted({r.relation_type for r in self.relations})

    def missing_types(self) -> list[str]:
        present = set(self.covered_types())
        return [t for t in EXPECTED_RELATION_TYPES if t not in present]

    def by_kind(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for relation in self.relations:
            key = relation.kind.value
            out[key] = out.get(key, 0) + 1
        return dict(sorted(out.items()))

    def report(self) -> dict[str, object]:
        return {
            "total": len(self.relations),
            "skipped": len(self.skipped),
            "repaired": self.repaired,
            "coveredTypes": self.covered_types(),
            "missingTypes": self.missing_types(),
            "byKind": self.by_kind(),
        }


def _district_of_node(districts: list[DistrictPlan]) -> dict[str, str]:
    out: dict[str, str] = {}
    for district in districts:
        for ref in district.node_refs:
            out.setdefault(ref, district.district_id)
    return out


def _building_of_node(buildings: BuildingResult) -> dict[str, str]:
    out: dict[str, str] = {}
    for building in buildings.buildings:
        for ref in building.all_refs:
            out.setdefault(ref, building.building_id)
    return out


def plan_spatial_relations(
    context: PlanningContext,
    districts: list[DistrictPlan],
    buildings: BuildingResult,
    *,
    propagate_evidence_status: bool = True,
) -> RelationResult:
    """把 `context.relations` 全部映射成 `SpatialRelationPlan`。

    跳过规则（每条都记进 `skipped`，不静默丢）：
    - 端点不在 `baseline_refs` 里（被用户排除、或原始关系引用了不存在的节点）；
    - 端点虽在基线里但没被任何建筑认领（理论上不该发生，`plan_buildings` 有兜底；
      真发生了说明上游有洞，这里记下来让 validator 报 `DANGLING_RELATION`）。
    """
    result = RelationResult()
    district_of = _district_of_node(districts)
    building_of = _building_of_node(buildings)
    baseline = context.baseline_refs

    for relation in context.relations:
        source_ref = relation.source_ref
        target_ref = relation.target_ref
        if source_ref == target_ref:
            result.repaired += 1
            result.skipped.append(f"{relation.slug}: self loop")
            continue
        if source_ref not in baseline or target_ref not in baseline:
            result.skipped.append(
                f"{relation.slug}: endpoint outside baseline "
                f"({source_ref if source_ref not in baseline else target_ref})"
            )
            continue
        source_building = building_of.get(source_ref)
        target_building = building_of.get(target_ref)
        if source_building is None or target_building is None:
            result.skipped.append(
                f"{relation.slug}: endpoint not claimed by any building "
                f"({source_ref if source_building is None else target_ref})"
            )
            continue

        relation_type = relation.relation_type
        if relation_type not in PLANNING_RELATION_TYPES:
            # normalize_relation 会把未知类型降级成 related_to，这里再兜一层：
            # 上游若绕过了 normalize，宁可当 related_to 也不丢这条边。
            result.repaired += 1
            result.notes.append(
                f"关系 {relation.slug} 的类型 {relation_type!r} 不在六种之内，已按 related_to 处理"
            )
            relation_type = "related_to"

        cross_district = district_of.get(source_ref) != district_of.get(target_ref)
        kind = connection_kind_for(relation_type, cross_district=cross_district)
        width, flow = connection_geometry(kind)
        directed = relation_type not in {"related_to", "contrasts_with"}

        result.relations.append(
            SpatialRelationPlan(
                relation_slug=relation.slug,
                relation_type=relation_type,
                source_ref=source_ref,
                target_ref=target_ref,
                kind=kind,
                cross_district=cross_district,
                directed=directed,
                weight=relation.weight,
                evidence_status=evidence_status_of(
                    relation, propagate=propagate_evidence_status
                ),
                reason=relation.reason,
                source_object_id=source_building,
                target_object_id=target_building,
                source=PlanningSource.RULE,
            )
        )

    result.relations.sort(key=lambda r: (r.relation_slug, r.relation_type, r.source_ref))
    missing = result.missing_types()
    if missing:
        result.notes.append(
            f"图谱中没有这些关系类型，因此不会出现对应空间形态：{', '.join(missing)}"
        )
    if result.skipped:
        result.notes.append(f"{len(result.skipped)} 条关系因端点无效被跳过（未静默丢弃，见 skipped）")
    return result


def relation_coverage(content: PlanningDraftContent, context: PlanningContext) -> dict[str, int]:
    """§4.5「所有关系映射可回溯原始关系」的计数证据。

    返回 `{totalRelations, planned, unmapped, dagRelations, dagPlanned}`。`unmapped` 非零
    说明有原始关系没进草稿 —— validator 拿它做 `RELATION_UNTRACED` 的判据。
    """
    planned_slugs = {r.relation_slug for r in content.spatial_relations}
    total = {r.slug for r in context.relations}
    dag = {r.slug for r in context.relations if r.relation_type in DAG_RELATION_TYPES}
    return {
        "totalRelations": len(total),
        "planned": len(planned_slugs & total),
        "unmapped": len(total - planned_slugs),
        "dagRelations": len(dag),
        "dagPlanned": len(dag & planned_slugs),
    }


__all__ = [
    "EXPECTED_RELATION_TYPES",
    "RelationResult",
    "plan_spatial_relations",
    "relation_coverage",
]
