"""M5.3 Module C：建筑摆放引擎。

消费 M5.1 `SpatialBuilding` + 城区布局，输出 `BuildingPlacement`（position/rotation/
scale/bounds/status）。复用 `world.layout` 的 `_slot_positions` / `_building_size`
思想（槽位规则 + 包络插值），但用 M5.3 `AlgorithmConfig` 驱动、输出独立契约。

确定性：坐标来自 seed+building_id 派生，量化到 quantum；不依赖遍历顺序。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.layout.collision import boundary_violation
from app.layout.schemas import (
    AlgorithmConfig,
    Bounds3D,
    BuildingPlacement,
    DistrictLayout,
    Footprint3D,
    PlacementStatus,
    Point3D,
)
from app.world.layout import KIND_ENVELOPE, _DIFFICULTY_INDEX, pick, quantize


@dataclass(frozen=True, slots=True)
class BuildingSpec:
    """建筑输入规格。"""

    building_id: str
    district_id: str
    source_node_ref: str
    building_type: str
    importance: float = 0.5
    difficulty: str = "foundation"
    order_index: int = 0
    is_hero: bool = False


def _size(spec: BuildingSpec, *, config: AlgorithmConfig) -> Footprint3D:
    w_min, w_max, d_min, d_max, h_min, h_max = KIND_ENVELOPE.get(
        spec.building_type, KIND_ENVELOPE["knowledge-tower"]
    )
    bonus = _DIFFICULTY_INDEX.get(spec.difficulty, 0) * 0.06
    t = min(1.0, spec.importance + bonus)
    width = quantize(
        pick(config.seed, spec.district_id, spec.building_id, "w", lo=w_min, hi=w_max),
        config.quantum,
    )
    depth = quantize(
        pick(config.seed, spec.district_id, spec.building_id, "d", lo=d_min, hi=d_max),
        config.quantum,
    )
    height = h_min + (h_max - h_min) * t
    if spec.is_hero:
        height *= 1.34
    height = round(height / 0.5) * 0.5
    return Footprint3D(
        width=max(width, 4.0), depth=max(depth, 4.0), height=max(height, 6.0)
    )


def _bounds(position: Point3D, footprint: Footprint3D, rotation: float) -> Bounds3D:
    hw, hd = footprint.width / 2, footprint.depth / 2
    c, s = math.cos(rotation), math.sin(rotation)
    corners = [
        (
            position.x + dx * c - dz * s,
            position.z + dx * s + dz * c,
        )
        for dx, dz in ((-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd))
    ]
    xs = [p[0] for p in corners]
    zs = [p[1] for p in corners]
    return Bounds3D(
        min_x=min(xs),
        max_x=max(xs),
        min_y=position.y,
        max_y=position.y + footprint.height,
        min_z=min(zs),
        max_z=max(zs),
    )


def place_buildings(
    specs: list[BuildingSpec],
    *,
    districts: list[DistrictLayout],
    config: AlgorithmConfig,
) -> list[BuildingPlacement]:
    """按区分组，hero 居中，其余环形槽位；越界时向中心回收并标 CLAMPED。"""
    by_district: dict[str, list[BuildingSpec]] = {}
    for spec in specs:
        by_district.setdefault(spec.district_id, []).append(spec)
    district_map = {d.district_id: d for d in districts}
    result: list[BuildingPlacement] = []
    for district_id, group in sorted(by_district.items()):
        district = district_map.get(district_id)
        if district is None:
            continue
        ordered = sorted(
            group, key=lambda s: (-s.importance, not s.is_hero, s.building_id)
        )
        count = len(ordered)
        slots = max(count, 8) if count > 1 else 1
        for i, spec in enumerate(ordered):
            footprint = _size(spec, config=config)
            if i == 0:
                x, z = district.center.x, district.center.z
                rotation = 0.0
            else:
                angle = ((i - 1) / max(1, slots - 1)) * 2 * math.pi + 0.36
                distance = pick(
                    config.seed,
                    district_id,
                    "slot",
                    i,
                    lo=district.radius * 0.56,
                    hi=district.radius * 1.02,
                )
                x = district.center.x + distance * math.cos(angle)
                z = district.center.z + distance * math.sin(angle)
                rotation = quantize(angle + math.pi / 2, 0.01)
            x, z = quantize(x, config.quantum), quantize(z, config.quantum)
            position = Point3D(x=x, y=district.center.y, z=z)
            status = PlacementStatus.PLACED
            placement = BuildingPlacement(
                building_id=spec.building_id,
                district_id=district_id,
                source_node_ref=spec.source_node_ref,
                building_type=spec.building_type,
                position=position,
                rotation_y=rotation,
                scale=1.0,
                footprint=footprint,
                bounds=_bounds(position, footprint, rotation),
                status=status,
                importance=spec.importance,
            )
            # 越界回收：目标距离必须扣掉建筑自身半径，否则中心距 0.9R 时
            # 角点仍会越过 R（实测边界违例 + UNRESOLVED_COLLISION 死循环）。
            if boundary_violation(placement, center=district.center, radius=district.radius):
                dx, dz = x - district.center.x, z - district.center.z
                norm = math.hypot(dx, dz) or 1.0
                footprint_r = math.hypot(footprint.width, footprint.depth) / 2.0
                target = max(
                    config.quantum,
                    district.radius - footprint_r - config.quantum,
                )
                x = quantize(district.center.x + target * dx / norm, config.quantum)
                z = quantize(district.center.z + target * dz / norm, config.quantum)
                position = Point3D(x=x, y=district.center.y, z=z)
                placement.position = position
                placement.bounds = _bounds(position, footprint, rotation)
                placement.status = PlacementStatus.CLAMPED
            result.append(placement)
    return sorted(result, key=lambda b: b.building_id)


__all__ = ["BuildingSpec", "place_buildings"]
