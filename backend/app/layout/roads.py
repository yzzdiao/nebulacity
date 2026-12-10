"""M5.3 Module E：道路与语义路由引擎。

**核心边界（M5.3.md §三 Module E / §八）**：
- `SemanticConnection`（知识语义关系）≠ `PhysicalRoute`（物理道路路径）；
- 道路必须保留原始语义关系 ID（`source_relation_id`），**不把知识关系画成直线**；
- 物理路径由 A* 在网格上绕开建筑生成，端点匹配到建筑边缘而非中心。

语义 → 形态查表复用 `world.mapping.connection_kind_for`，不另造映射。
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

from app.layout.collision import _corners
from app.layout.schemas import (
    AlgorithmConfig,
    BuildingPlacement,
    PhysicalRoute,
    Point3D,
    RouteKind,
    stable_id,
)
from app.world.layout import quantize
from app.world.mapping import ConnectionKind, connection_geometry, connection_kind_for

# ----------------------------------------------------------------- 语义连接窄接口


@dataclass(frozen=True, slots=True)
class SemanticConnectionSpec:
    relation_slug: str
    relation_type: str
    source_ref: str
    target_ref: str
    weight: float = 0.5
    cross_district: bool = False
    evidence_status: str = "unspecified"
    directed: bool = False


# ----------------------------------------------------------------- A* 网格寻路


def _blocked_cells(
    buildings: list[BuildingPlacement],
    *,
    cell: float,
    clearance: float,
) -> set[tuple[int, int]]:
    blocked: set[tuple[int, int]] = set()
    for b in buildings:
        xs = [p[0] for p in _corners(b)]
        zs = [p[1] for p in _corners(b)]
        x0 = int((min(xs) - clearance) // cell)
        x1 = int((max(xs) + clearance) // cell)
        z0 = int((min(zs) - clearance) // cell)
        z1 = int((max(zs) + clearance) // cell)
        for gx in range(x0, x1 + 1):
            for gz in range(z0, z1 + 1):
                blocked.add((gx, gz))
    return blocked


def _astar(
    start: tuple[int, int],
    goal: tuple[int, int],
    blocked: set[tuple[int, int]],
    *,
    limit: int = 8000,
) -> list[tuple[int, int]] | None:
    """八方向 A*，对角代价 √2。超过 limit 扩展节点视为不可达（显式失败，不直线兜底）。"""
    if start == goal:
        return [start]
    if goal in blocked:
        return None

    def heuristic(a: tuple[int, int], b: tuple[int, int]) -> float:
        dx, dz = abs(a[0] - b[0]), abs(a[1] - b[1])
        return max(dx, dz) + (math.sqrt(2) - 1) * min(dx, dz)

    frontier: list[tuple[float, tuple[int, int]]] = [(heuristic(start, goal), start)]
    came: dict[tuple[int, int], tuple[int, int]] = {}
    g_score: dict[tuple[int, int], float] = {start: 0.0}
    expanded = 0
    directions = [
        (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
        (1, 1, math.sqrt(2)), (1, -1, math.sqrt(2)),
        (-1, 1, math.sqrt(2)), (-1, -1, math.sqrt(2)),
    ]
    while frontier and expanded < limit:
        _, current = heapq.heappop(frontier)
        if current == goal:
            path = [current]
            while path[-1] in came:
                path.append(came[path[-1]])
            path.reverse()
            return path
        expanded += 1
        for dx, dz, cost in directions:
            nxt = (current[0] + dx, current[1] + dz)
            if nxt in blocked:
                continue
            # 对角不允许穿过两个阻断格之间的缝
            if dx and dz and (
                (current[0] + dx, current[1]) in blocked
                or (current[0], current[1] + dz) in blocked
            ):
                continue
            tentative = g_score[current] + cost
            if tentative < g_score.get(nxt, math.inf):
                g_score[nxt] = tentative
                came[nxt] = current
                heapq.heappush(frontier, (tentative + heuristic(nxt, goal), nxt))
    return None


def _edge_point(b: BuildingPlacement, toward: Point3D, *, cell: float) -> tuple[int, int]:
    """从建筑中心朝目标方向退到包围盒外一格，作为道路端点。"""
    hw, hd = b.footprint.width / 2, b.footprint.depth / 2
    dx, dz = toward.x - b.position.x, toward.z - b.position.z
    norm = math.hypot(dx, dz) or 1.0
    ux, uz = dx / norm, dz / norm
    # 射线与 AABB 的交点
    tx = hw / abs(ux) if abs(ux) > 1e-9 else math.inf
    tz = hd / abs(uz) if abs(uz) > 1e-9 else math.inf
    t = min(tx, tz) + cell * 2
    return (
        int((b.position.x + ux * t) // cell),
        int((b.position.z + uz * t) // cell),
    )


def _to_route_kind(relation_type: str, *, cross_district: bool) -> RouteKind:
    kind = connection_kind_for(relation_type, cross_district=cross_district)
    return RouteKind(kind.value)


def build_routes(
    connections: list[SemanticConnectionSpec],
    *,
    buildings: list[BuildingPlacement],
    ref_to_building: dict[str, str],
    config: AlgorithmConfig,
    cell: float = 6.0,
) -> tuple[list[PhysicalRoute], list[str]]:
    """生成物理道路。返回 `(routes, skipped)`.

    端点匹配失败 / A* 不可达 → 记入 skipped，**不画直线兜底**（显式失败）。
    """
    by_id = {b.building_id: b for b in buildings}
    blocked = _blocked_cells(buildings, cell=cell, clearance=max(2.0, config.quantum * 4))
    routes: list[PhysicalRoute] = []
    skipped: list[str] = []
    for spec in sorted(
        connections, key=lambda c: (c.relation_slug, c.source_ref, c.target_ref)
    ):
        sid = ref_to_building.get(spec.source_ref)
        tid = ref_to_building.get(spec.target_ref)
        if not sid or not tid or sid not in by_id or tid not in by_id or sid == tid:
            skipped.append(spec.relation_slug)
            continue
        source, target = by_id[sid], by_id[tid]
        start = _edge_point(source, target.position, cell=cell)
        goal = _edge_point(target, source.position, cell=cell)
        path = _astar(start, goal, blocked)
        if path is None:
            skipped.append(spec.relation_slug)
            continue
        kind = _to_route_kind(spec.relation_type, cross_district=spec.cross_district)
        # connection_geometry 收的是 world.mapping.ConnectionKind 枚举；RouteKind
        # 与它值域相同，显式转回枚举，避免传字符串静默 fallback 到默认宽度。
        width, _flow = connection_geometry(ConnectionKind(kind.value))
        points = [
            Point3D(
                x=quantize(gx * cell + cell / 2, config.quantum),
                y=config.ground_height,
                z=quantize(gz * cell + cell / 2, config.quantum),
            )
            for gx, gz in path
        ]
        routes.append(
            PhysicalRoute(
                route_id=stable_id("sr", spec.relation_slug),
                source_relation_id=spec.relation_slug,
                source_object_id=sid,
                target_object_id=tid,
                relation_type=spec.relation_type,
                kind=kind,
                points=points,
                width=width,
                directed=spec.directed,
                cross_district=spec.cross_district,
                detour_of=[],
                evidence_status=spec.evidence_status,
            )
        )
    return sorted(routes, key=lambda r: r.route_id), skipped


__all__ = ["SemanticConnectionSpec", "build_routes"]
