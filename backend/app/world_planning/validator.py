"""世界规划校验器（§4.6）。**这个模块是整个 M5.2 的闸门，且它只信事实。**

§4.6 的十二项校验逐条落地在 `_CHECKS`。三条设计立场：

**一、不校验「模型说自己对」**

模型在三个阶段里各回了结构化 JSON，`StructuredOutputEngine` 只保证「字段类型与
长度合法」。它无法保证「这个节点存在」「这个区没被别的区用过」「这条连接的两端
真的在蓝图里」。那些是**关于图的事实**，只能拿图谱本身去对照。所以这里不读任何
`PlanningSource.AI` 的自述字段当证据，只读 `context`（真源）与 `content`（待审对象）。

**二、判据设在事实层**

`PERSIST` 那种错误的教训（M4.5：判「字符串像不像 UUID」而该判「解析结果有没有
DB ID」）在这里同样适用。举例：`DANGLING_RELATION` 不判「`connection_id` 格式对
不对」，而是判「这条连接的两端对象 ID 是否真的出现在本次草稿的 district/building
集合里」；`RELATION_UNTRACED` 不判「有没有 `relation_slug`」，而是判「原始关系的
slug 集合是否被草稿覆盖」。

**三、错误与警告分开，且 `valid` 由错误决定**

- `errors`：结构不合法，**确认必须失败**（§9「不许未校验就确认 Draft」）。
- `warnings`：可以用但会失真（例如某栋楼没有房间，或者某种关系类型在整个图谱里
  都不存在 —— 后者不是缺陷，但审核者该知道）。warnings 不影响 `valid`。

`coverage` 是浮点，`1.0` 才表示「每个基线节点都落到了某栋楼里」。**不用 `>= 0.99`
之类的容忍**：少一个节点就是少一个节点，它会在 3D 世界里变成「这个知识点没有
入口」，而不是「少了一点点」。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.world.mapping import DAG_RELATION_TYPES, connection_kind_for
from app.world.schemas import BLUEPRINT_SCHEMA_VERSION, stable_id
from app.world_planning.context import PlanningContext
from app.world_planning.schemas import (
    PLANNING_RELATION_TYPES,
    DistrictPlan,
    PlanningDraftContent,
    PlanningIssue,
    ValidationReport,
)
from app.world_planning.spatial import RelationResult, relation_coverage

#: 校验器版本。改判据就要改它 —— 同一份草稿用不同判据得出不同结论时，
#: 报告里的版本号是唯一能解释差异的字段。
VALIDATOR_VERSION = "m5.2.validator.1"


@dataclass(slots=True)
class ValidationOutcome:
    report: ValidationReport

    #: 便于 service 直接拿去做状态流转与错误信息，不必再扫 report。
    @property
    def valid(self) -> bool:
        return self.report.valid

    def error_codes(self) -> list[str]:
        return [issue.code for issue in self.report.errors]


def _issue(code: str, message: str, *, ref: str = "", **detail: object) -> PlanningIssue:
    return PlanningIssue(code=code, message=message, ref=ref, detail=dict(detail))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def validate_plan(
    content: PlanningDraftContent,
    context: PlanningContext,
    *,
    relations: RelationResult | None = None,
    expected_graph_id: str = "",
    expected_graph_version: int = 0,
    expected_schema_version: str = BLUEPRINT_SCHEMA_VERSION,
) -> ValidationOutcome:
    """跑完十二项校验并返回结构化报告。

    `relations` 传进来时复用它的 skipped 清单（关系模块已判过端点有效性），
    不传则从 `content.spatial_relations` 现算。
    """
    errors: list[PlanningIssue] = []
    warnings: list[PlanningIssue] = []

    baseline = context.baseline_refs
    districts = {district.district_id: district for district in content.districts}
    buildings = {building.building_id: building for building in content.buildings}
    clusters = {cluster.cluster_id: cluster for cluster in content.clusters}

    # ---- 1. graph_id 正确 ----
    if expected_graph_id and context.graph_id != expected_graph_id:
        errors.append(
            _issue(
                "GRAPH_ID_MISMATCH",
                f"planning context was built from graph {context.graph_id!r}, "
                f"but the request named {expected_graph_id!r}",
                ref=context.graph_id,
            )
        )

    # ---- 2. graph_version 正确 ----
    if expected_graph_version and context.graph_version != expected_graph_version:
        errors.append(
            _issue(
                "GRAPH_VERSION_MISMATCH",
                f"planning context is version {context.graph_version}, "
                f"but the request named {expected_graph_version}",
                ref=str(context.graph_version),
            )
        )

    # ---- 3. schema_version 正确 ----
    if expected_schema_version != BLUEPRINT_SCHEMA_VERSION:
        errors.append(
            _issue(
                "SCHEMA_VERSION_MISMATCH",
                f"expected blueprint schema {expected_schema_version!r}, "
                f"this planner emits {BLUEPRINT_SCHEMA_VERSION!r}",
                ref=expected_schema_version,
            )
        )

    # ---- 4. 每个基线节点都被覆盖 ----
    planned_counts = content.planned_node_refs()
    planned = set(planned_counts)
    missing = sorted(baseline - planned)
    extra = sorted(planned - baseline)

    # ---- 5. 无非法重复归属 ----
    duplicates = sorted(ref for ref, count in planned_counts.items() if count > 1)

    # ---- 6. 引用的是真实知识节点（不是编造的 ref）----
    if extra:
        errors.append(
            _issue(
                "UNKNOWN_NODE_REF",
                f"{len(extra)} node ref(s) in the plan do not exist in graph "
                f"{context.graph_id} v{context.graph_version}",
                ref=extra[0],
                refs=extra[:20],
            )
        )

    # ---- 7. 城区引用合法 ----
    for district in content.districts:
        if district.domain_key not in context.domains and district.domain_key != "":
            warnings.append(
                _issue(
                    "UNKNOWN_DOMAIN_KEY",
                    f"district {district.district_id} declares domain_key "
                    f"{district.domain_key!r}, which has no nodes in this graph version",
                    ref=district.district_id,
                )
            )
        # district_id 与 domain_key 的一致性已在 schema 层硬校验，这里只复核一次
        # （防止有人构造 dict 绕过 schema 直接塞进 content）。
        expected_id = stable_id("sd", district.domain_key)
        if district.district_id != expected_id:
            errors.append(
                _issue(
                    "DISTRICT_ID_UNSTABLE",
                    f"district id {district.district_id!r} is not stable_id('sd', "
                    f"{district.domain_key!r}) = {expected_id!r}",
                    ref=district.district_id,
                )
            )
        for cluster_id in district.cluster_ids:
            if cluster_id not in clusters:
                errors.append(
                    _issue(
                        "INVALID_DISTRICT_REFERENCE",
                        f"district {district.district_id} references unknown cluster "
                        f"{cluster_id!r}",
                        ref=district.district_id,
                        cluster=cluster_id,
                    )
                )

    # ---- 8. 建筑引用合法 ----
    for building in content.buildings:
        district = districts.get(building.district_id)
        if district is None:
            errors.append(
                _issue(
                    "INVALID_BUILDING_REFERENCE",
                    f"building {building.building_id} belongs to unknown district "
                    f"{building.district_id!r}",
                    ref=building.building_id,
                )
            )
            continue
        # building_id 必须与 M5.1 build_layout 的派生方式一致：stable_id("sb", district, hub)
        expected_id = stable_id("sb", building.district_id, building.hub_ref)
        if building.building_id != expected_id:
            errors.append(
                _issue(
                    "BUILDING_ID_UNSTABLE",
                    f"building id {building.building_id!r} is not stable_id('sb', "
                    f"{building.district_id!r}, {building.hub_ref!r}) = {expected_id!r}",
                    ref=building.building_id,
                )
            )
        # hub 必须在这个区的节点里
        district_nodes = set(district.node_refs)
        if district_nodes and building.hub_ref not in district_nodes:
            errors.append(
                _issue(
                    "HUB_OUTSIDE_DISTRICT",
                    f"building {building.building_id} anchors on {building.hub_ref!r}, "
                    f"which is not a node of district {building.district_id}",
                    ref=building.building_id,
                    hub=building.hub_ref,
                )
            )
        if not building.node_refs and len(district.node_refs) > 1:
            warnings.append(
                _issue(
                    "EMPTY_BUILDING",
                    f"building {building.building_id} has no room-level node; it will "
                    "render as a single empty tower",
                    ref=building.building_id,
                )
            )
        # room_groups 里的 ref 必须是这栋楼的成员
        members = set(building.node_refs)
        for group in building.room_groups:
            stray = [ref for ref in group.node_refs if ref not in members]
            if stray:
                errors.append(
                    _issue(
                        "ROOM_GROUP_REFERENCE",
                        f"room group {group.name!r} in building {building.building_id} "
                        f"holds {len(stray)} node(s) that are not members of the building",
                        ref=building.building_id,
                        refs=stray[:10],
                    )
                )

    # ---- 9. 无悬空空间关系 ----
    relation_index = {r.slug: r for r in context.relations}
    invalid_relations: list[str] = []
    for plan in content.spatial_relations:
        if plan.source_object_id and plan.source_object_id not in buildings:
            if plan.source_object_id not in districts:
                errors.append(
                    _issue(
                        "DANGLING_RELATION",
                        f"spatial relation {plan.relation_slug} points at "
                        f"source_object_id {plan.source_object_id!r}, which is not a "
                        "district or building in this draft",
                        ref=plan.relation_slug,
                    )
                )
                invalid_relations.append(plan.relation_slug)
        if plan.target_object_id and plan.target_object_id not in buildings:
            if plan.target_object_id not in districts:
                errors.append(
                    _issue(
                        "DANGLING_RELATION",
                        f"spatial relation {plan.relation_slug} points at "
                        f"target_object_id {plan.target_object_id!r}, which is not a "
                        "district or building in this draft",
                        ref=plan.relation_slug,
                    )
                )
                invalid_relations.append(plan.relation_slug)

    # ---- 10. 所有关系可回溯原始关系 ----
    coverage = relation_coverage(content, context)
    untraced = [
        plan.relation_slug
        for plan in content.spatial_relations
        if plan.relation_slug not in relation_index
    ]
    if untraced:
        errors.append(
            _issue(
                "RELATION_UNTRACED",
                f"{len(untraced)} spatial relation(s) carry a relation_slug that does "
                "not exist in the source graph; the link cannot be audited",
                ref=untraced[0],
                refs=untraced[:20],
            )
        )
    unmapped = int(coverage["unmapped"])
    if unmapped:
        # 关系丢了比节点丢了更隐蔽：少一条 prerequisite 在 3D 里看不出，但学习顺序
        # 就断了。所以这里算 error 而不是 warning —— 除非关系本身被上游判为无效
        # （relations.skipped 记了原因）。
        skipped = set(relations.skipped) if relations is not None else set()
        known_skip = {slug for slug in skipped if slug.split(":")[0] in relation_index}
        still = [
            r.slug
            for r in context.relations
            if r.slug not in {p.relation_slug for p in content.spatial_relations}
            and r.slug not in known_skip
        ]
        if still:
            errors.append(
                _issue(
                    "RELATION_UNMAPPED",
                    f"{len(still)} source relation(s) were dropped without a recorded "
                    "reason; relation loss breaks learning order silently",
                    ref=still[0].slug,
                    refs=[r.slug for r in still][:20],
                )
            )
            invalid_relations.extend(r.slug for r in still)

    # ---- 11. 层级结构合法 ----
    # 层级 = cluster → district → building → room。三种 DAG 关系不许被降级成道路。
    for plan in content.spatial_relations:
        relation = relation_index.get(plan.relation_slug)
        if relation is None:
            continue
        if relation.relation_type in DAG_RELATION_TYPES:
            expected_kind = connection_kind_for(
                relation.relation_type, cross_district=plan.cross_district
            )
            if plan.kind != expected_kind:
                errors.append(
                    _issue(
                        "RELATION_KIND_MISMATCH",
                        f"relation {plan.relation_slug} is {relation.relation_type} "
                        f"(cross_district={plan.cross_district}) and must map to "
                        f"{expected_kind.value}, got {plan.kind.value}",
                        ref=plan.relation_slug,
                    )
                )
        # contains 是层级关系：它不该出现在 room 层，也不该反向重复
        if relation.relation_type == "prerequisite" and not plan.directed:
            errors.append(
                _issue(
                    "DAG_RELATION_UNDIRECTED",
                    f"prerequisite {plan.relation_slug} is marked undirected; a learning "
                    "prerequisite has a before/after order",
                    ref=plan.relation_slug,
                )
            )

    # 每种关系类型的覆盖情况只作为 warning（图谱本身可能没有某种类型）
    missing_types = (
        relations.missing_types() if relations is not None else []
    )
    if missing_types and not errors:
        warnings.append(
            _issue(
                "RELATION_TYPES_ABSENT",
                f"this graph has no {', '.join(missing_types)} relation; those spatial "
                "forms will not appear in the world",
            )
        )

    # ---- 12. ID 稳定性总检 ----
    for district in content.districts:
        if not district.district_id.startswith("sd-"):
            errors.append(
                _issue("ID_PREFIX", "district id must start with 'sd-'", ref=district.district_id)
            )
    for building in content.buildings:
        if not building.building_id.startswith("sb-"):
            errors.append(
                _issue("ID_PREFIX", "building id must start with 'sb-'", ref=building.building_id)
            )
    for cluster in content.clusters:
        if not cluster.cluster_id.startswith("pc-"):
            errors.append(
                _issue("ID_PREFIX", "cluster id must start with 'pc-'", ref=cluster.cluster_id)
            )

    # ---- 组装报告 ----
    total_baseline = len(baseline)
    covered = len(planned & baseline)
    coverage_ratio = 1.0 if total_baseline == 0 else covered / total_baseline
    if missing:
        errors.append(
            _issue(
                "MISSING_NODES",
                f"{len(missing)} of {total_baseline} baseline node(s) were never placed "
                "in any building",
                ref=missing[0],
                refs=missing[:50],
            )
        )
    if duplicates:
        errors.append(
            _issue(
                "DUPLICATE_ASSIGNMENT",
                f"{len(duplicates)} node(s) are claimed by more than one building",
                ref=duplicates[0],
                refs=duplicates[:50],
            )
        )
    if not content.districts:
        errors.append(_issue("EMPTY_PLAN", "the draft contains no district"))
    if not content.buildings and content.districts:
        errors.append(_issue("EMPTY_PLAN", "the draft contains districts but no building"))

    report = ValidationReport(
        valid=not errors,
        errors=errors,
        warnings=warnings,
        coverage=round(min(1.0, max(0.0, coverage_ratio)), 6),
        duplicate_assignments=duplicates,
        missing_nodes=missing,
        invalid_relations=sorted(set(invalid_relations)),
        checked_at=_now(),
    )
    return ValidationOutcome(report=report)


def hierarchy_summary(content: PlanningDraftContent) -> dict[str, object]:
    """层级结构的计数摘要，给 `PlanningStatusResponse.progress` 与交付文档用。"""
    return {
        "clusters": len(content.clusters),
        "districts": len(content.districts),
        "buildings": len(content.buildings),
        "rooms": sum(len(b.room_groups) for b in content.buildings),
        "anchors": sum(len(b.node_refs) for b in content.buildings),
        "relations": len(content.spatial_relations),
    }


def check_hierarchy(plan: DistrictPlan, content: PlanningDraftContent) -> bool:
    """单区层级自洽：这个区至少有一栋楼。

    不做成 `errors` 而是给 service 做「这个区要不要保」的判断用 —— 一个区没有楼
    属于可修状态（可能是 AI 建议把该区建筑全删了），`plan_buildings` 已有兜底；
    真到了校验这一步还是空的，说明上游有洞。
    """
    return any(building.district_id == plan.district_id for building in content.buildings)


__all__ = [
    "VALIDATOR_VERSION",
    "ValidationOutcome",
    "check_hierarchy",
    "hierarchy_summary",
    "validate_plan",
]
