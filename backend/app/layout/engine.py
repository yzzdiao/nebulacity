"""M5.3 LayoutGenerationService：九步编排器。

把 M5.2 `PlanningDraftContent` + M5.1 `WorldBlueprint` 转成 `SpatialLayoutResult`。
编排器只做「取数据 → 调专项模块 → 组装 → 校验」，不写几何算法（§二「优先复用」、
M-Efficiency「业务逻辑不堆进 Orchestrator」）。

九步：
1. 读 M5.2 Draft（窄协议，只取 get_draft/get_blueprint）
2. 建 CoordinateContract（与 M5.1 blueprint 对齐）
3. 算 DistrictLayout（Module B）
4. 放 BuildingPlacement（Module C）
5. 碰撞检测 + 解算（Module D）
6. 建 PhysicalRoute（Module E，语义与物理分离）
7. 质量报告 + 温和优化（Module F）
8. 指纹 + 版本号（Module G/H）
9. 校验（validator）后组装结果
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

from app.layout.building_placement import BuildingSpec, place_buildings
from app.layout.collision import detect_collisions, resolve_collisions
from app.layout.district_layout import DistrictSpec, layout_districts
from app.layout.incremental import diff_layouts, fingerprint_for
from app.layout.optimizer import QualityInput, build_quality_report, gentle_optimize
from app.layout.roads import SemanticConnectionSpec, build_routes
from app.layout.schemas import (
    ALGORITHM_VERSION,
    LAYOUT_SCHEMA_VERSION,
    AlgorithmConfig,
    CoordinateContract,
    LayoutMetadata,
    Point3D,
    SpatialLayoutResult,
    stable_id,
)
from app.layout.validator import validate_layout
from app.world_planning.schemas import PlanningDraftContent, ValidationReport


@dataclass(frozen=True, slots=True)
class LayoutInput:
    """窄输入：与 M5.2/M5.1 解耦，便于单测注入。"""

    world_id: str
    graph_id: str
    graph_version: int
    draft: PlanningDraftContent
    draft_checksum: str = ""


class LayoutSource(Protocol):
    """只读上游的窄接口 —— 布局层永远不写知识层/规划层。"""

    def get_draft(self, draft_id: str, *, owner: str) -> object: ...
    def get_blueprint(self, world_id: str, *, owner: str) -> object: ...


class LayoutGenerationEngine:
    """纯函数式编排器。不开事务、不写库、不依赖 FastAPI。"""

    def __init__(self, *, config: AlgorithmConfig | None = None) -> None:
        self.config = config or AlgorithmConfig()

    def generate(
        self,
        data: LayoutInput,
        *,
        previous: SpatialLayoutResult | None = None,
    ) -> tuple[SpatialLayoutResult, ValidationReport]:
        started = time.perf_counter()
        cfg = self.config
        content = data.draft

        # 2. 坐标契约（与 M5.1 Point2D{x,z} + ground 对齐）
        coordinate = CoordinateContract(
            quantum=cfg.quantum,
            bounds_min=-cfg.platform_radius,
            bounds_max=cfg.platform_radius,
        )

        # 3. 城区布局
        district_specs: list[DistrictSpec] = []
        for d in content.districts:
            district_specs.append(
                DistrictSpec(
                    domain_id=d.domain_key,
                    name=d.name,
                    node_count=len(d.node_refs),
                    importance=min(
                        1.0, 0.3 + 0.7 * len(d.node_refs) / max(1, len(content.buildings))
                    ),
                )
            )
        districts = layout_districts(district_specs, config=cfg)

        # 4. 建筑摆放
        building_specs: list[BuildingSpec] = []
        for b in content.buildings:
            building_specs.append(
                BuildingSpec(
                    building_id=b.building_id,
                    district_id=b.district_id,
                    source_node_ref=b.hub_ref,
                    building_type=b.building_type,
                    importance=min(
                        1.0, 0.3 + 0.7 * len(b.all_refs) / max(1, len(content.buildings))
                    ),
                )
            )
        buildings = place_buildings(building_specs, districts=districts, config=cfg)

        # 5. 碰撞检测 + 解算
        center_of = {d.district_id: d.center for d in districts}
        radius_of = {d.district_id: d.radius for d in districts}
        resolved = resolve_collisions(
            buildings, config=cfg, center_of=center_of, radius_of=radius_of
        )

        # 6. 道路（语义 → 物理）
        ref_to_building = {b.source_node_ref: b.building_id for b in buildings}
        connections: list[SemanticConnectionSpec] = []
        for r in content.spatial_relations:
            connections.append(
                SemanticConnectionSpec(
                    relation_slug=r.relation_slug,
                    relation_type=r.relation_type,
                    source_ref=r.source_ref,
                    target_ref=r.target_ref,
                    weight=r.weight,
                    cross_district=r.cross_district,
                    evidence_status=r.evidence_status,
                    directed=r.directed,
                )
            )
        routes, skipped = build_routes(
            connections,
            buildings=buildings,
            ref_to_building=ref_to_building,
            config=cfg,
        )

        # 二次碰撞检测：把道路纳入（建筑-道路碰撞）
        final_collisions = detect_collisions(
            buildings,
            config=cfg,
            district_centers=center_of,
            district_radii=radius_of,
            routes=routes,
        )
        # 把解算过的 issue 保留进最终报告（resolved 数）
        final_collisions.resolved_count = resolved.resolved_count

        # 7. 质量报告 + 温和优化
        quality = build_quality_report(
            QualityInput(
                districts=districts,
                buildings=buildings,
                routes=routes,
                collisions=final_collisions,
            ),
            config=cfg,
        )
        for note in gentle_optimize(
            buildings, config=cfg, center_of=center_of, radius_of=radius_of
        ):
            quality.issues.append(f"optimized: {note}")

        # 8. 指纹 + 版本号
        previous_version = previous.metadata.layout_version if previous else 0
        config_sig = cfg.signature
        fp = fingerprint_for(
            graph_id=data.graph_id,
            graph_version=data.graph_version,
            config_signature=config_sig,
            algorithm_version=ALGORITHM_VERSION,
            draft_checksum=data.draft_checksum,
        )
        layout_id = stable_id("lay", data.world_id, data.graph_id, fp, previous_version + 1)
        metadata = LayoutMetadata(
            seed=cfg.seed,
            algorithm_version=ALGORITHM_VERSION,
            layout_version=previous_version + 1,
            input_fingerprint=fp,
            config_signature=config_sig,
            schema_version=LAYOUT_SCHEMA_VERSION,
            stable_ids=[d.district_id for d in districts]
            + [b.building_id for b in buildings]
            + [r.route_id for r in routes],
            warnings=final_collisions.issues and [i.detail for i in final_collisions.issues]
            or [],
            elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
        )

        # 9. 校验后组装
        result = SpatialLayoutResult(
            layout_id=layout_id,
            world_id=data.world_id,
            graph_id=data.graph_id,
            graph_version=data.graph_version,
            districts=districts,
            buildings=buildings,
            routes=routes,
            collisions=final_collisions,
            quality=quality,
            metadata=metadata,
            coordinate=coordinate,
            trace_index=dict(sorted(ref_to_building.items())),
        )
        report = validate_layout(
            result,
            expected_world_id=data.world_id,
            expected_graph_id=data.graph_id,
            expected_graph_version=data.graph_version,
        )
        return result, report

    @staticmethod
    def diff(
        previous: SpatialLayoutResult | None,
        current: SpatialLayoutResult,
    ) -> dict:
        prev_triple = (
            previous.districts, previous.buildings, previous.routes
        ) if previous else None
        d = diff_layouts(
            prev_triple,
            (current.districts, current.buildings, current.routes),
        )
        return {
            "added": d.added,
            "removed": d.removed,
            "kept": d.kept,
            "reshaped": d.reshaped,
            "moved": d.moved,
            "stableIdReuseRate": d.stable_id_reuse_rate,
        }


__all__ = ["LayoutGenerationEngine", "LayoutInput", "LayoutSource"]
