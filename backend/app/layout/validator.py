"""M5.3 Layout Validation —— 十一项强制校验，独立于生成模块。

§六 测试要求与 §三 Module F/D 的判据在这里集中实现，避免「自己验自己」。
结构化报告复用 `world_planning.schemas.ValidationReport` 的形状
（valid/errors/warnings/coverage/duplicate_assignments/missing_nodes/invalid_relations）。
"""
from __future__ import annotations

from app.layout.schemas import (
    ALGORITHM_VERSION,
    LAYOUT_SCHEMA_VERSION,
    SpatialLayoutResult,
)
from app.world_planning.schemas import PlanningIssue, ValidationReport

VALIDATOR_VERSION = "m5.3.validator.1"


def validate_layout(
    result: SpatialLayoutResult,
    *,
    expected_world_id: str = "",
    expected_graph_id: str = "",
    expected_graph_version: int | None = None,
) -> ValidationReport:
    """十一项校验。任何 error → valid=False；warning 不影响 valid。"""
    errors: list[PlanningIssue] = []
    warnings: list[PlanningIssue] = []

    def err(code: str, ref: str, msg: str, **detail: object) -> None:
        errors.append(PlanningIssue(code=code, message=msg, ref=ref, detail=detail))

    def warn(code: str, ref: str, msg: str) -> None:
        warnings.append(PlanningIssue(code=code, message=msg, ref=ref))

    # 1. schema version
    if result.metadata.schema_version != LAYOUT_SCHEMA_VERSION:
        err("LAYOUT_SCHEMA_MISMATCH", result.layout_id,
            f"schema {result.metadata.schema_version} != {LAYOUT_SCHEMA_VERSION}")
    # 2. algorithm version
    if result.metadata.algorithm_version != ALGORITHM_VERSION:
        err("ALGORITHM_VERSION_MISMATCH", result.layout_id,
            f"algorithm {result.metadata.algorithm_version} != {ALGORITHM_VERSION}")
    # 3. graph id / version / world id
    if expected_world_id and result.world_id != expected_world_id:
        err("WORLD_ID_MISMATCH", result.layout_id, "world id mismatch")
    if expected_graph_id and result.graph_id != expected_graph_id:
        err("GRAPH_ID_MISMATCH", result.layout_id, "graph id mismatch")
    if expected_graph_version is not None and result.graph_version != expected_graph_version:
        err("GRAPH_VERSION_MISMATCH", result.layout_id, "graph version mismatch")
    # 4. stable ids unique
    all_ids = [d.district_id for d in result.districts] \
        + [b.building_id for b in result.buildings] \
        + [r.route_id for r in result.routes]
    seen: set[str] = set()
    for oid in all_ids:
        if oid in seen:
            err("DUPLICATE_ID", oid, "duplicate stable id")
        seen.add(oid)
    # 5. building district reference
    district_ids = {d.district_id for d in result.districts}
    for b in result.buildings:
        if b.district_id not in district_ids:
            err("INVALID_DISTRICT_REFERENCE", b.building_id, "unknown district")
    # 6. route endpoint reference
    building_ids = {b.building_id for b in result.buildings}
    for r in result.routes:
        for endpoint in (r.source_object_id, r.target_object_id):
            if endpoint not in building_ids and endpoint not in district_ids:
                err("DANGLING_ROUTE_ENDPOINT", r.route_id, f"unknown endpoint {endpoint}")
        # 7. relation traceability
        if not r.source_relation_id:
            err("RELATION_UNTRACED", r.route_id, "route has no source relation id")
    # 8. trace index points to real buildings
    for ref, bid in result.trace_index.items():
        if bid not in building_ids:
            err("INVALID_TRACE_REFERENCE", ref, f"trace points to unknown building {bid}")
    # 9. collision unresolved
    if result.collisions.unresolved_count:
        err("UNRESOLVED_COLLISION", result.layout_id,
            f"{result.collisions.unresolved_count} unresolved collisions")
    # 10. boundary violations
    if result.quality.boundary_violations:
        err("BOUNDARY_VIOLATION", result.layout_id,
            f"{result.quality.boundary_violations} buildings outside boundary")
    # 11. completeness / quantization
    if not result.districts and not result.buildings:
        err("EMPTY_LAYOUT", result.layout_id, "layout has no districts or buildings")
    for b in result.buildings:
        q = result.coordinate.quantum
        if q > 0:
            if abs(b.position.x / q - round(b.position.x / q)) > 1e-6 \
                    or abs(b.position.z / q - round(b.position.z / q)) > 1e-6:
                err("UNQUANTIZED_COORDINATE", b.building_id, "position not on quantum grid")
    if result.collisions.converged is False:
        warn("COLLISION_NOT_CONVERGED", result.layout_id, "collision solver hit iteration cap")
    if result.quality.isolated_buildings:
        warn("ISOLATED_BUILDINGS", result.layout_id,
             f"{result.quality.isolated_buildings} buildings without route")

    coverage = round(len(building_ids) / len(result.trace_index), 6) if result.trace_index else 0.0
    return ValidationReport(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        coverage=min(1.0, coverage),
        duplicate_assignments=[i.ref for i in errors if i.code == "DUPLICATE_ID"],
        missing_nodes=[
            b.source_node_ref for b in result.buildings
            if b.source_node_ref not in result.trace_index
        ],
        invalid_relations=[
            r.route_id for r in result.routes
            if not r.source_relation_id
        ],
    )


__all__ = ["VALIDATOR_VERSION", "validate_layout"]
