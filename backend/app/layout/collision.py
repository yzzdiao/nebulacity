"""M5.3 Module D：几何与碰撞引擎。

提供 AABB / OBB（旋转矩形 SAT）/ 边界 / 最小间距 / 建筑-道路 五类检测。
小规模用 O(n²)；超过 `AlgorithmConfig.spatial_index_threshold` 用 Uniform Grid
（避免过早引 R-tree 复杂度，Grid 对建筑分布均匀的场景已足够）。

解算只做径向推开（与 M5.1 `_resolve_collisions` 同思路），但支持 OBB —— M5.1
只按圆形间距处理，旋转后的角点会漏检，这是本模块要补的能力。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.layout.schemas import (
    AlgorithmConfig,
    CollisionIssue,
    CollisionKind,
    CollisionReport,
    Footprint3D,
    PhysicalRoute,
    PlacementStatus,
    Point3D,
)
from app.world.layout import quantize, uniform

# 复用 BuildingPlacement 但避免循环 import：本模块只声明窄协议
from typing import Protocol


class Placeable(Protocol):
    building_id: str
    district_id: str
    position: Point3D
    rotation_y: float
    footprint: Footprint3D
    status: PlacementStatus


def _corners(b: Placeable) -> list[tuple[float, float]]:
    """旋转矩形的四个角（XZ 平面）。"""
    hw, hd = b.footprint.width / 2, b.footprint.depth / 2
    c, s = math.cos(b.rotation_y), math.sin(b.rotation_y)
    out: list[tuple[float, float]] = []
    for dx, dz in ((-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd)):
        out.append(
            (b.position.x + dx * c - dz * s, b.position.z + dx * s + dz * c)
        )
    return out


def _aabb(b: Placeable) -> tuple[float, float, float, float]:
    corners = _corners(b)
    xs = [p[0] for p in corners]
    zs = [p[1] for p in corners]
    return min(xs), min(zs), max(xs), max(zs)


def aabb_overlap(a: Placeable, b: Placeable) -> bool:
    ax0, az0, ax1, az1 = _aabb(a)
    bx0, bz0, bx1, bz1 = _aabb(b)
    return ax0 < bx1 and bx0 < ax1 and az0 < bz1 and bz0 < az1


def obb_overlap(a: Placeable, b: Placeable) -> bool:
    """分离轴定理（SAT）：四个轴（各自两对边法线）全重叠才判碰撞。"""
    ca, cb = _corners(a), _corners(b)
    axes: list[tuple[float, float]] = []
    for corners in (ca, cb):
        for i in range(4):
            x1, z1 = corners[i]
            x2, z2 = corners[(i + 1) % 4]
            dx, dz = x2 - x1, z2 - z1
            length = math.hypot(dx, dz)
            if length > 1e-9:
                axes.append((-dz / length, dx / length))
    for ax, az in axes:
        pa = [x * ax + z * az for x, z in ca]
        pb = [x * ax + z * az for x, z in cb]
        if max(pa) <= min(pb) or max(pb) <= min(pa):
            return False
    return True


def spacing_violation(a: Placeable, b: Placeable, *, factor: float) -> bool:
    """最小间距：以两建筑最大边长均值 × factor 为阈值。"""
    need = factor * (
        max(a.footprint.width, a.footprint.depth)
        + max(b.footprint.width, b.footprint.depth)
    ) / 2.0
    distance = math.hypot(
        b.position.x - a.position.x, b.position.z - a.position.z
    )
    return distance < need


def boundary_violation(
    b: Placeable,
    *,
    center: Point3D,
    radius: float,
) -> bool:
    """建筑包围盒任一点超出城区半径即越界。"""
    for x, z in _corners(b):
        if math.hypot(x - center.x, z - center.z) > radius + 1e-6:
            return True
    return False


def route_building_overlap(route: PhysicalRoute, b: Placeable, *, clearance: float = 0.5) -> bool:
    """道路折线任一段与建筑 OBB 相交（用段中点 + 端点粗筛，避免引入 shapely）。"""
    corners = _corners(b)
    minx = min(p[0] for p in corners) - clearance
    maxx = max(p[0] for p in corners) + clearance
    minz = min(p[1] for p in corners) - clearance
    maxz = max(p[1] for p in corners) + clearance
    for p in route.points:
        if minx <= p.x <= maxx and minz <= p.z <= maxz:
            return True
    return False


def _candidate_pairs(
    buildings: list[Placeable], *, threshold: int
) -> list[tuple[Placeable, Placeable]]:
    """Uniform Grid：把空间切成 ~sqrt(n) 的格子，只比同格及邻格。"""
    if len(buildings) <= threshold:
        return [
            (buildings[i], buildings[j])
            for i in range(len(buildings))
            for j in range(i + 1, len(buildings))
        ]
    cell = max(16.0, math.sqrt((600.0 * 2) ** 2 / max(1, len(buildings))))
    buckets: dict[tuple[int, int], list[Placeable]] = {}
    for b in buildings:
        key = (int(b.position.x // cell), int(b.position.z // cell))
        buckets.setdefault(key, []).append(b)
    pairs: list[tuple[Placeable, Placeable]] = []
    seen: set[tuple[str, str]] = set()
    for (cx, cz), group in buckets.items():
        nearby = [
            item
            for dx in (-1, 0, 1)
            for dz in (-1, 0, 1)
            for item in buckets.get((cx + dx, cz + dz), ())
        ]
        for a in group:
            for b in nearby:
                if a.building_id >= b.building_id:
                    continue
                key = (a.building_id, b.building_id)
                if key in seen:
                    continue
                seen.add(key)
                pairs.append((a, b))
    return pairs


def detect_collisions(
    buildings: list[Placeable],
    *,
    config: AlgorithmConfig,
    district_centers: dict[str, Point3D] | None = None,
    district_radii: dict[str, float] | None = None,
    routes: list[PhysicalRoute] | None = None,
) -> CollisionReport:
    """检测 AABB + OBB + 边界 + 间距 + 道路碰撞，返回结构化报告。"""
    pairs = _candidate_pairs(buildings, threshold=config.spatial_index_threshold)
    index_used = "brute_force" if len(buildings) <= config.spatial_index_threshold else "uniform_grid"
    report = CollisionReport(
        checked_pairs=len(pairs),
        index_used=index_used,
    )
    for a, b in pairs:
        if not aabb_overlap(a, b):
            continue
        if obb_overlap(a, b):
            report.issues.append(
                CollisionIssue(
                    kind=CollisionKind.OBB,
                    object_id=a.building_id,
                    other_id=b.building_id,
                    detail="rotated footprints overlap",
                )
            )
        elif spacing_violation(a, b, factor=config.min_spacing_factor):
            report.issues.append(
                CollisionIssue(
                    kind=CollisionKind.MIN_SPACING,
                    object_id=a.building_id,
                    other_id=b.building_id,
                    detail="minimum spacing violated",
                )
            )
    if district_centers and district_radii:
        for b in buildings:
            center = district_centers.get(b.district_id)
            radius = district_radii.get(b.district_id)
            if center and radius and boundary_violation(b, center=center, radius=radius):
                report.issues.append(
                    CollisionIssue(
                        kind=CollisionKind.BOUNDARY,
                        object_id=b.building_id,
                        detail="footprint outside district boundary",
                    )
                )
    for route in routes or ():
        for b in buildings:
            if b.building_id in (route.source_object_id, route.target_object_id):
                continue
            if route_building_overlap(route, b):
                report.issues.append(
                    CollisionIssue(
                        kind=CollisionKind.ROAD_BUILDING,
                        object_id=route.route_id,
                        other_id=b.building_id,
                        detail="road passes through building footprint",
                    )
                )
    report.unresolved_count = sum(1 for i in report.issues if not i.resolved)
    report.resolved_count = len(report.issues) - report.unresolved_count
    return report


def resolve_collisions(
    buildings: list[Placeable],
    *,
    config: AlgorithmConfig,
    center_of: dict[str, Point3D],
    radius_of: dict[str, float] | None = None,
    max_iterations: int | None = None,
) -> CollisionReport:
    """径向推开重叠建筑，并把它约束回所属城区边界内。

    就地修改 `position`/`status`，返回解算报告。`radius_of` 是必需的边界约束：
    实测只做径向推开会把建筑顶出城区（进入 BOUNDARY_VIOLATION + 下一轮
    UNRESOLVED_COLLISION 的死循环），因此每步推开后都要沿径向压回
    `radius - footprint - quantum`。
    """
    limit = max_iterations or config.max_collision_iterations
    report = CollisionReport(index_used="brute_force")
    pairs = _candidate_pairs(buildings, threshold=config.spatial_index_threshold)
    report.checked_pairs = len(pairs)
    radii = radius_of or {}
    for iteration in range(limit):
        moved = False
        for a, b in sorted(pairs, key=lambda p: (p[0].building_id, p[1].building_id)):
            if not obb_overlap(a, b) and not spacing_violation(
                a, b, factor=config.min_spacing_factor
            ):
                continue
            dx = b.position.x - a.position.x
            dz = b.position.z - a.position.z
            distance = math.hypot(dx, dz)
            if distance < 1e-6:
                angle = uniform(config.seed, b.building_id, "overlap") * 2 * math.pi
                dx, dz, distance = math.cos(angle), math.sin(angle), 1.0
            need = config.min_spacing_factor * (
                max(a.footprint.width, a.footprint.depth)
                + max(b.footprint.width, b.footprint.depth)
            ) / 2.0 + config.quantum
            push = need - distance
            if push <= 0:
                continue
            # 量化吞掉小步长会让解算陷入「每轮都推、位置不变」的假死循环，
            # 强制每轮至少推进一个 quantum。
            step = max(config.quantum, math.ceil(push / config.quantum) * config.quantum)
            center = center_of.get(b.district_id)
            if center is None:
                continue
            ox, oz = b.position.x - center.x, b.position.z - center.z
            norm = math.hypot(ox, oz)
            if norm < 1e-6:
                # 建筑正好在城区中心时径向无方向，改用两楼连线方向（distance<1e-6
                # 时已设为单位向量）。原写法 `norm = hypot(...) or 1.0` 会把 0
                # 伪装成 1.0 使这个分支永不触发，导致位置不动的死循环。
                ox, oz, norm = dx, dz, distance
            nx = b.position.x + step * ox / norm
            nz = b.position.z + step * oz / norm
            # 边界回收：推开后不得超出所属城区。若径向会越界，改为沿切线推动
            # （到中心距离不变），再强制 clamp 一次，避免与边界解算互相打架。
            radius = radii.get(b.district_id)
            if radius:
                # 用外接圆半径（勾股）而非 max(w,d)/2，否则旋转 45° 时角点越界
                foot_r = math.hypot(b.footprint.width, b.footprint.depth) / 2.0
                limit_r = max(config.quantum, radius - foot_r - config.quantum)
                nd = math.hypot(nx - center.x, nz - center.z)
                if nd > limit_r:
                    tx, tz = -ox / norm, oz / norm
                    if tx * dx + tz * dz < 0:
                        tx, tz = -tx, -tz
                    nx, nz = b.position.x + step * tx, b.position.z + step * tz
                    nd = math.hypot(nx - center.x, nz - center.z)
                    if nd > limit_r:
                        nx = center.x + (nx - center.x) / nd * limit_r
                        nz = center.z + (nz - center.z) / nd * limit_r
            b.position = Point3D(
                x=quantize(nx, config.quantum),
                y=b.position.y,
                z=quantize(nz, config.quantum),
            )
            b.status = PlacementStatus.CLAMPED
            report.issues.append(
                CollisionIssue(
                    kind=CollisionKind.OBB,
                    object_id=a.building_id,
                    other_id=b.building_id,
                    detail=f"resolved at iteration {iteration + 1}",
                    resolved=True,
                )
            )
            moved = True
        if not moved:
            report.converged = True
            break
    else:
        # 迭代上限耗尽 ≠ 仍有碰撞：每一步都 resolved 时可能刚好在最后一轮分开。
        # 只有确实还存在重叠/间距违例才算未收敛，否则会误报 UNRESOLVED_COLLISION。
        remaining = any(
            obb_overlap(a, b) or spacing_violation(a, b, factor=config.min_spacing_factor)
            for a, b in pairs
        )
        report.converged = not remaining
        if remaining:
            report.issues.append(
                CollisionIssue(
                    kind=CollisionKind.OBB,
                    object_id="*",
                    detail="collision resolution hit iteration cap",
                )
            )
    report.resolved_count = sum(1 for i in report.issues if i.resolved)
    report.unresolved_count = sum(1 for i in report.issues if not i.resolved)
    return report


__all__ = [
    "Placeable",
    "aabb_overlap",
    "boundary_violation",
    "detect_collisions",
    "obb_overlap",
    "resolve_collisions",
    "route_building_overlap",
    "spacing_violation",
]
