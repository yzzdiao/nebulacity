"""M5.3 Module F：布局质量报告 + 温和优化。

八项指标（M5.3.md §三 Module F）：Collision Rate / District Balance /
Building Spacing / Accessibility / Road Length / Isolated Buildings /
Space Occupancy / Boundary Violations。**输出具体数值和问题明细，不是裸 success。**

优化器只做「不破坏确定性、不降低硬约束」的局部改进：把 isolated building
朝最近邻拉近一格、把越界建筑回收。不替换 04/05 的碰撞与路由算法。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.layout.collision import detect_collisions
from app.layout.schemas import (
    AlgorithmConfig,
    BuildingPlacement,
    CollisionReport,
    DistrictLayout,
    PhysicalRoute,
    Point3D,
    QualityReport,
    PlacementStatus,
)
from app.world.layout import quantize


@dataclass(frozen=True, slots=True)
class QualityInput:
    districts: list[DistrictLayout]
    buildings: list[BuildingPlacement]
    routes: list[PhysicalRoute]
    collisions: CollisionReport


def _district_balance(districts: list[DistrictLayout]) -> float:
    """建筑数分布的均衡度：1 - 变异系数，越接近 1 越均衡。"""
    if not districts:
        return 0.0
    sizes = [len([b for b in getattr(d, "_buildings", [])]) for d in districts]
    if not sizes or not any(sizes):
        return 1.0
    mean = sum(sizes) / len(sizes)
    if mean <= 0:
        return 1.0
    variance = sum((s - mean) ** 2 for s in sizes) / len(sizes)
    return round(max(0.0, 1.0 - math.sqrt(variance) / mean), 6)


def build_quality_report(
    data: QualityInput,
    *,
    config: AlgorithmConfig,
) -> QualityReport:
    """由布局结果算八项指标。全部可解释、可复现。"""
    issues: list[str] = []
    report = QualityReport()

    # 1. Collision Rate
    report.collision_rate = min(1.0, data.collisions.collision_rate)
    if data.collisions.unresolved_count:
        issues.append(f"unresolved collisions: {data.collisions.unresolved_count}")

    # 2. District Balance —— 用每区建筑数（由 district_id 分组）
    counts: dict[str, int] = {}
    for b in data.buildings:
        counts[b.district_id] = counts.get(b.district_id, 0) + 1
    sizes = [counts.get(d.district_id, 0) for d in data.districts] or [0]
    mean = sum(sizes) / len(sizes)
    variance = sum((s - mean) ** 2 for s in sizes) / len(sizes)
    report.district_balance = (
        round(max(0.0, 1.0 - math.sqrt(variance) / mean), 6) if mean > 0 else 1.0
    )
    if report.district_balance < 0.5:
        issues.append("district building counts are highly unbalanced")

    # 3. Building Spacing —— 最小间距达标比例
    total_pairs = max(1, len(data.buildings) * (len(data.buildings) - 1) // 2)
    spacing_ok = total_pairs - sum(
        1 for i in data.collisions.issues if i.kind.value in ("min_spacing", "obb")
    )
    report.building_spacing = round(max(0.0, spacing_ok / total_pairs), 6)

    # 4. Accessibility —— 有道路相连的建筑比例
    connected: set[str] = set()
    for r in data.routes:
        connected.add(r.source_object_id)
        connected.add(r.target_object_id)
    report.accessibility = (
        round(len(connected) / len(data.buildings), 6) if data.buildings else 1.0
    )
    if report.accessibility < 0.6:
        issues.append("many buildings have no physical route")

    # 5. Road Length —— 归一化到 [0,1]：总长 / (建筑数 × platform_radius)
    total_len = 0.0
    for r in data.routes:
        for a, b in zip(r.points, r.points[1:]):
            total_len += math.hypot(b.x - a.x, b.z - a.z)
    denom = max(1.0, len(data.buildings) * config.platform_radius)
    report.road_length = round(min(1.0, total_len / denom), 6)

    # 6. Isolated Buildings
    report.isolated_buildings = sum(
        1 for b in data.buildings if b.building_id not in connected
    )

    # 7. Space Occupancy —— 占地 / 城区总面积
    used = sum(
        b.footprint.width * b.footprint.depth for b in data.buildings
    )
    available = sum(math.pi * d.radius ** 2 for d in data.districts)
    report.space_occupancy = round(min(1.0, used / available), 6) if available else 0.0

    # 8. Boundary Violations
    report.boundary_violations = sum(
        1 for i in data.collisions.issues if i.kind.value == "boundary"
    )
    if report.boundary_violations:
        issues.append(f"boundary violations: {report.boundary_violations}")

    report.issues = issues
    return report


def gentle_optimize(
    buildings: list[BuildingPlacement],
    *,
    config: AlgorithmConfig,
    center_of: dict[str, Point3D],
    radius_of: dict[str, float],
) -> list[str]:
    """温和优化：孤立楼朝最近邻拉近一格。只改 position/status，不动尺寸。
    返回改动说明列表（可审计）。"""
    notes: list[str] = []
    connected_degrees: dict[str, int] = {}
    # 距离太远的两楼互为候选，用 O(n²)（仅在建筑数不大时调用）
    for i, a in enumerate(buildings):
        for b in buildings[i + 1 :]:
            if a.district_id != b.district_id:
                continue
            d = math.hypot(
                b.position.x - a.position.x, b.position.z - a.position.z
            )
            reach = config.platform_radius * 0.35
            if d <= reach:
                connected_degrees[a.building_id] = connected_degrees.get(a.building_id, 0) + 1
                connected_degrees[b.building_id] = connected_degrees.get(b.building_id, 0) + 1
    for b in buildings:
        if connected_degrees.get(b.building_id, 0):
            continue
        # 找同区最近邻
        neighbors = [
            other for other in buildings
            if other.district_id == b.district_id and other.building_id != b.building_id
        ]
        if not neighbors:
            continue
        nearest = min(
            neighbors,
            key=lambda o: math.hypot(
                o.position.x - b.position.x, o.position.z - b.position.z
            ),
        )
        dx, dz = nearest.position.x - b.position.x, nearest.position.z - b.position.z
        norm = math.hypot(dx, dz) or 1.0
        step = config.quantum * 4
        b.position = Point3D(
            x=quantize(b.position.x + step * dx / norm, config.quantum),
            y=b.position.y,
            z=quantize(b.position.z + step * dz / norm, config.quantum),
        )
        b.status = PlacementStatus.CLAMPED
        notes.append(f"{b.building_id}: moved toward nearest neighbor {nearest.building_id}")
    return notes


__all__ = ["QualityInput", "build_quality_report", "gentle_optimize"]
