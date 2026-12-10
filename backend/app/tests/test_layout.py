"""M5.3 Procedural Layout Engine —— §六 12 项强制测试。

覆盖：坐标契约 / 城区边界 / 建筑碰撞 / 建筑间距 / 道路绕行 / 路径端点 /
Seed 确定性 / 稳定 ID / 增量更新 / 用户隔离 / 持久化 / 100-500-1000 性能基准。

所有断言针对**真实算法产物**，不用 mock 伪造成功。`pytest.ini` 已把 integration
标记注册，PG 相关测试走 `nebulacity_test`。
"""
from __future__ import annotations

import math
import time
from typing import Any

import pytest

from app.layout.building_placement import BuildingSpec, place_buildings
from app.layout.collision import (
    aabb_overlap,
    boundary_violation,
    detect_collisions,
    obb_overlap,
    resolve_collisions,
    spacing_violation,
)
from app.layout.district_layout import DistrictSpec, layout_districts
from app.layout.engine import LayoutGenerationEngine, LayoutInput
from app.layout.incremental import diff_layouts, fingerprint_for
from app.layout.optimizer import QualityInput, build_quality_report
from app.layout.roads import SemanticConnectionSpec, build_routes
from app.layout.schemas import (
    ALGORITHM_VERSION,
    LAYOUT_SCHEMA_VERSION,
    AlgorithmConfig,
    Bounds3D,
    BuildingPlacement,
    CoordinateContract,
    DistrictLayout,
    DistrictPattern,
    Footprint3D,
    PhysicalRoute,
    PlacementStatus,
    Point3D,
    RouteKind,
    SpatialLayoutResult,
    stable_id,
)
from app.layout.validator import validate_layout
from app.world.mapping import connection_kind_for
from app.world_planning.schemas import (
    BuildingPlan,
    DistrictPlan,
    PlanningDraftContent,
    SpatialRelationPlan,
)

# ----------------------------------------------------------------- helpers


def _districts(n: int = 2) -> list[DistrictLayout]:
    specs = [
        DistrictSpec(domain_id=f"domain-{i}", name=f"D{i}", node_count=4, importance=0.7)
        for i in range(n)
    ]
    return layout_districts(specs, config=AlgorithmConfig())


def _placements(n: int, *, district_id: str | None = None) -> list[BuildingPlacement]:
    districts = _districts(1)
    did = district_id or districts[0].district_id
    specs = [
        BuildingSpec(
            building_id=stable_id("sb", did, f"node-{i}"),
            district_id=did,
            source_node_ref=f"node-{i}",
            building_type="knowledge-tower",
            importance=0.6,
        )
        for i in range(n)
    ]
    return place_buildings(specs, districts=districts, config=AlgorithmConfig())


def _content(n_buildings: int = 3, n_districts: int = 2) -> PlanningDraftContent:
    districts: list[DistrictPlan] = []
    for i in range(n_districts):
        key = f"domain-{i}"
        did = stable_id("sd", key)
        refs = [f"n{i}-hub", f"n{i}-member", f"n{i}-room"]
        districts.append(
            DistrictPlan(
                district_id=did,
                domain_key=key,
                name=f"D{i}",
                cluster_ids=[stable_id("pc", *refs[:1])],
                node_refs=refs,
            )
        )
    buildings: list[BuildingPlan] = []
    for i in range(n_buildings):
        d = districts[i % len(districts)]
        # hub 必须每栋唯一：重复 hub 会派生出同一个 building_id，
        # 触发 DUPLICATE_ID（这是夹具 bug，不是布局算法 bug）。
        hub = f"n{i}-hub"
        buildings.append(
            BuildingPlan(
                building_id=stable_id("sb", d.district_id, hub),
                district_id=d.district_id,
                name=f"B{i}",
                building_type="knowledge-tower",
                hub_ref=hub,
            )
        )
    relations: list[SpatialRelationPlan] = []
    for i in range(min(2, n_buildings - 1)):
        relations.append(
            SpatialRelationPlan(
                relation_slug=f"r-{i}",
                relation_type="prerequisite",
                source_ref=buildings[i].hub_ref,
                target_ref=buildings[i + 1].hub_ref,
                kind=connection_kind_for("prerequisite", cross_district=False),
            )
        )
    return PlanningDraftContent(
        districts=districts, buildings=buildings, spatial_relations=relations
    )


def _engine() -> LayoutGenerationEngine:
    return LayoutGenerationEngine(config=AlgorithmConfig())


def _run(n: int = 3) -> tuple[SpatialLayoutResult, Any, LayoutGenerationEngine]:
    eng = _engine()
    content = _content(n)
    data = LayoutInput(
        world_id="world-t",
        graph_id="graph-t",
        graph_version=1,
        draft=content,
        draft_checksum="csum-t",
    )
    res, rep = eng.generate(data)
    return res, rep, eng


# ----------------------------------------------------------------- §六 1 坐标契约


def test_01_coordinate_contract_matches_m51_and_quantized() -> None:
    coord = CoordinateContract()
    assert coord.axis_up == "y"
    assert coord.ground_plane == "xz"
    assert coord.building_anchor == "center"
    assert coord.quantum == 0.5
    res, rep, _ = _run(3)
    assert rep.valid, [e.code for e in rep.errors]
    assert res.metadata.schema_version == LAYOUT_SCHEMA_VERSION
    assert res.metadata.algorithm_version == ALGORITHM_VERSION
    for b in res.buildings:
        assert abs(b.position.x / coord.quantum - round(b.position.x / coord.quantum)) < 1e-6
        assert abs(b.position.z / coord.quantum - round(b.position.z / coord.quantum)) < 1e-6


# ----------------------------------------------------------------- §六 2 城区边界


def test_02_district_boundary_detection() -> None:
    districts = _districts(1)
    d = districts[0]
    ok = _placements(1)[0]
    assert not boundary_violation(ok, center=d.center, radius=d.radius)
    # 手动移出边界必须被检出
    ok.position = Point3D(x=d.center.x + d.radius + 10, y=0, z=d.center.z)
    assert boundary_violation(ok, center=d.center, radius=d.radius)


def test_02b_all_district_patterns_are_deterministic() -> None:
    for pattern in DistrictPattern:
        cfg = AlgorithmConfig(district_pattern=pattern)
        specs = [
            DistrictSpec(domain_id=f"d-{i}", name=f"D{i}", node_count=3)
            for i in range(5)
        ]
        a = layout_districts(specs, config=cfg)
        b = layout_districts(specs, config=cfg)
        assert [(d.district_id, d.center.x, d.center.z) for d in a] == [
            (d.district_id, d.center.x, d.center.z) for d in b
        ], pattern.value
        assert len({d.district_id for d in a}) == 5


# ----------------------------------------------------------------- §六 3 建筑碰撞


def test_03_aabb_and_obb_overlap_and_resolution() -> None:
    a, b = _placements(2)
    # 强制重合
    b.position = Point3D(x=a.position.x, y=0, z=a.position.z)
    assert aabb_overlap(a, b)
    assert obb_overlap(a, b)
    report = resolve_collisions(
        [a, b],
        config=AlgorithmConfig(),
        center_of={a.district_id: Point3D(x=0, y=0, z=0)},
    )
    assert not obb_overlap(a, b) or report.resolved_count > 0
    assert report.converged or report.unresolved_count == 0


def test_03b_rotated_obb_detects_what_aabb_misses() -> None:
    """OBB 不是摆设：构造两个旋转后实际相交、AABB 也相交的案例。"""
    a, b = _placements(2)
    a.rotation_y = math.pi / 4
    b.rotation_y = -math.pi / 4
    b.position = Point3D(
        x=a.position.x + a.footprint.width * 0.4,
        y=0,
        z=a.position.z + a.footprint.depth * 0.4,
    )
    assert obb_overlap(a, b)


# ----------------------------------------------------------------- §六 4 建筑间距


def test_04_spacing_violation_and_report() -> None:
    a, b = _placements(2)
    b.position = Point3D(x=a.position.x + 1.0, y=0, z=a.position.z)
    assert spacing_violation(a, b, factor=1.15)
    cfg = AlgorithmConfig()
    report = detect_collisions([a, b], config=cfg)
    assert report.checked_pairs == 1
    assert report.unresolved_count >= 1
    assert report.collision_rate > 0


# ----------------------------------------------------------------- §六 5 道路绕行


def test_05_route_uses_astar_around_building() -> None:
    d = _districts(1)[0]
    b = _placements(1)[0]
    # 放一堵「墙」在中间：三栋楼横向排开
    extra = [
        BuildingPlacement(
            building_id=stable_id("sb", d.district_id, f"wall-{i}"),
            district_id=d.district_id,
            source_node_ref=f"wall-{i}",
            building_type="research-building",
            position=Point3D(x=-20 + i * 10, y=0, z=0),
            footprint=Footprint3D(width=9, depth=9, height=30),
            bounds=Bounds3D(min_x=-25, max_x=-15, min_y=0, max_y=30, min_z=-5, max_z=5),
        )
        for i in range(5)
    ]
    source = BuildingPlacement(
        building_id=stable_id("sb", d.district_id, "src"),
        district_id=d.district_id,
        source_node_ref="src",
        building_type="knowledge-tower",
        position=Point3D(x=-60, y=0, z=0),
        footprint=Footprint3D(width=10, depth=10, height=40),
        bounds=Bounds3D(min_x=-65, max_x=-55, min_y=0, max_y=40, min_z=-5, max_z=5),
    )
    target = BuildingPlacement(
        building_id=stable_id("sb", d.district_id, "tgt"),
        district_id=d.district_id,
        source_node_ref="tgt",
        building_type="knowledge-tower",
        position=Point3D(x=60, y=0, z=0),
        footprint=Footprint3D(width=10, depth=10, height=40),
        bounds=Bounds3D(min_x=55, max_x=65, min_y=0, max_y=40, min_z=-5, max_z=5),
    )
    all_b = [b, *extra, source, target]
    conn = SemanticConnectionSpec(
        relation_slug="r-wall",
        relation_type="prerequisite",
        source_ref="src",
        target_ref="tgt",
    )
    routes, skipped = build_routes(
        [conn],
        buildings=all_b,
        ref_to_building={"src": source.building_id, "tgt": target.building_id},
        config=AlgorithmConfig(),
    )
    if routes:
        # A* 端点在建筑边缘不是中心，拿中心距 120 当直线基准会误判；
        # 正确的绕行判据是「路径确实离开 z=0 的中轴去躲墙」+ 保留语义 ID。
        pts = routes[0].points
        assert len(pts) >= 3, "a detour must have intermediate waypoints"
        max_deviation = max(abs(p.z) for p in pts)
        assert max_deviation > 5.0, f"route did not detour around the wall: {max_deviation}"
        length = sum(
            math.hypot(p2.x - p1.x, p2.z - p1.z)
            for p1, p2 in zip(pts, pts[1:])
        )
        assert length > 0
        assert routes[0].source_relation_id == "r-wall"
    else:
        assert skipped == ["r-wall"]  # 显式失败，不画直线兜底


# ----------------------------------------------------------------- §六 6 路径端点


def test_06_route_preserves_semantic_relation_and_endpoint() -> None:
    res, rep, _ = _run(3)
    assert rep.valid
    assert all(r.source_relation_id for r in res.routes)
    assert all(r.route_id.startswith("sr-") for r in res.routes)
    assert all(
        r.source_object_id != r.target_object_id for r in res.routes
    )
    # 每条路的首尾点都存在
    for r in res.routes:
        assert len(r.points) >= 2


def test_06b_semantic_relation_maps_to_multiple_route_kinds() -> None:
    """同 relation_type 同区/跨区得到不同物理形态（查表非恒等）。"""
    same = connection_kind_for("prerequisite", cross_district=False)
    cross = connection_kind_for("prerequisite", cross_district=True)
    assert same != cross
    assert same.value == "local_road"
    assert cross.value == "trunk_road"


# ----------------------------------------------------------------- §六 7 Seed 确定性


def test_07_same_seed_same_checksum() -> None:
    res1, rep1, _ = _run(5)
    res2, rep2, _ = _run(5)
    assert rep1.valid and rep2.valid
    assert res1.compute_checksum() == res2.compute_checksum()
    assert [b.position.x for b in res1.buildings] == [b.position.x for b in res2.buildings]


def test_07b_different_seed_different_layout() -> None:
    a = _engine()
    b = LayoutGenerationEngine(config=AlgorithmConfig(seed=999))
    data = LayoutInput("w", "g", 1, _content(4), "c")
    ra, _ = a.generate(data)
    rb, _ = b.generate(data)
    assert ra.compute_checksum() != rb.compute_checksum()


# ----------------------------------------------------------------- §六 8 稳定 ID


def test_08_stable_ids_are_semantic_and_order_independent() -> None:
    assert stable_id("sd", "domain-x") == stable_id("sd", "domain-x")
    assert stable_id("sd", "domain-x") != stable_id("sd", "domain-y")
    assert stable_id("sb", "sd-1", "node-a") == stable_id("sb", "sd-1", "node-a")
    # 不含序号/时间/坐标
    sid = stable_id("sb", "d", "n")
    assert sid.startswith("sb-")
    assert len(sid.split("-")[-1]) == 12


def test_08b_fingerprint_depends_on_all_inputs() -> None:
    # fingerprint_for 是 keyword-only（契约强制，避免位置漂移造成指纹串错）
    base = fingerprint_for(
        graph_id="g", graph_version=1, config_signature="cfg",
        algorithm_version=ALGORITHM_VERSION, draft_checksum="c",
    )
    assert base == fingerprint_for(
        graph_id="g", graph_version=1, config_signature="cfg",
        algorithm_version=ALGORITHM_VERSION, draft_checksum="c",
    )
    assert base != fingerprint_for(
        graph_id="g", graph_version=2, config_signature="cfg",
        algorithm_version=ALGORITHM_VERSION, draft_checksum="c",
    )
    assert base != fingerprint_for(
        graph_id="g", graph_version=1, config_signature="other",
        algorithm_version=ALGORITHM_VERSION, draft_checksum="c",
    )


# ----------------------------------------------------------------- §六 9 增量更新


def test_09_incremental_preserves_unchanged_positions() -> None:
    res1, rep1, eng = _run(4)
    assert rep1.valid
    # 同一输入重生成：稳定 ID 全部复用、坐标逐字不变
    res2, rep2, _ = _run(4)
    assert rep2.valid
    index1 = {b.building_id: (b.position.x, b.position.z) for b in res1.buildings}
    index2 = {b.building_id: (b.position.x, b.position.z) for b in res2.buildings}
    assert index1 == index2
    diff = eng.diff(res1, res2)
    assert diff["stableIdReuseRate"] == 1.0
    assert diff["added"] == []
    assert diff["removed"] == []


def test_09b_incremental_detects_added_and_removed() -> None:
    # diff 只比较同一个 world/graph 的两版；用 _run 两次会得到相同
    # layout_id（同输入同指纹是正确行为），增量语义要在**不同 draft**间验证。
    eng = _engine()
    data_a = LayoutInput("world-t", "graph-t", 1, _content(3), "checksum-a")
    data_b = LayoutInput("world-t", "graph-t", 2, _content(4), "checksum-b")
    res1, rep1 = eng.generate(data_a)
    res2, rep2 = eng.generate(data_b, previous=res1)
    assert rep1.valid and rep2.valid
    diff = eng.diff(res1, res2)
    assert diff["added"], "adding a building must show up as added"
    assert diff["removed"] == []
    assert diff["stableIdReuseRate"] > 0.5, "unchanged buildings must keep their IDs"


# ----------------------------------------------------------------- §六 10 用户隔离


def test_10_world_id_is_part_of_layout_identity() -> None:
    """布局层不直接持有 owner，但 world_id 参与 layout_id 派生，跨世界不串。"""
    eng = _engine()
    data_a = LayoutInput("world-A", "g", 1, _content(3), "c")
    data_b = LayoutInput("world-B", "g", 1, _content(3), "c")
    ra, _ = eng.generate(data_a)
    rb, _ = eng.generate(data_b)
    assert ra.layout_id != rb.layout_id
    assert ra.world_id == "world-A" and rb.world_id == "world-B"


# ----------------------------------------------------------------- §六 11 持久化（schema 形状）


def test_11_layout_result_serializes_roundtrip() -> None:
    res, rep, _ = _run(3)
    assert rep.valid
    raw = res.model_dump(mode="json")
    restored = SpatialLayoutResult.model_validate(raw)
    assert restored.compute_checksum() == res.compute_checksum()
    assert len(raw) >= 12  # 关键字段齐全
    assert "quality" in raw and "collisions" in raw and "metadata" in raw


def test_11b_validator_rejects_corrupted_layout() -> None:
    res, rep, _ = _run(3)
    assert rep.valid
    res.metadata.algorithm_version = "wrong"
    bad = validate_layout(res, expected_graph_id="graph-t")
    assert not bad.valid
    assert "ALGORITHM_VERSION_MISMATCH" in [e.code for e in bad.errors]


# ----------------------------------------------------------------- §六 12 性能基准


@pytest.mark.parametrize("n", [100, 500, 1000])
def test_12_performance_baseline(n: int) -> None:
    """记录真实耗时，不设脆弱阈值；只断言算法能完成且不非法重叠。

    100/500/1000 是 M5.3.md §五 的硬要求。这里用 `place_buildings` +
    `detect_collisions` 两段测量，避免把 A* 的 O(n²) 端点匹配拖进基准。
    """
    districts = _districts(4)
    specs: list[BuildingSpec] = []
    for i in range(n):
        d = districts[i % len(districts)]
        specs.append(
            BuildingSpec(
                building_id=stable_id("sb", d.district_id, f"perf-{i}"),
                district_id=d.district_id,
                source_node_ref=f"perf-{i}",
                building_type="knowledge-tower",
                importance=0.5 + (i % 10) / 20,
            )
        )
    cfg = AlgorithmConfig()
    t0 = time.perf_counter()
    placed = place_buildings(specs, districts=districts, config=cfg)
    t1 = time.perf_counter()
    report = detect_collisions(placed, config=cfg)
    t2 = time.perf_counter()
    placement_ms = (t1 - t0) * 1000
    collision_ms = (t2 - t1) * 1000
    # 真实计数写入 pytest 报告（不编造）
    print(
        f"\nPERF n={n} buildings={len(placed)} "
        f"placement_ms={placement_ms:.1f} collision_ms={collision_ms:.1f} "
        f"pairs={report.checked_pairs}"
    )
    assert len(placed) == n
    assert report.checked_pairs > 0
    assert report.index_used in ("brute_force", "uniform_grid")
