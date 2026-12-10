"""M5.3 Module B：城区布局引擎。

输入是「城区规格」（domain_id / importance / node_count），输出 `DistrictLayout`。
支持 circular / ring / grid / radial / organic / custom 六种 pattern，默认
CORE_RING。所有坐标经过 quantum 量化，中心位置确定性派生。

**为什么不用 M5.1 的 `_district_center`**：那个函数写死 ring（total==4 四角），
M5.3 要求六种形态。这里复用它的确定性思想（sha256 派生 + 量化），但把
pattern 做成策略表，避免污染已冻结的 M5.1 契约。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.layout.schemas import (
    AlgorithmConfig,
    Bounds3D,
    DistrictLayout,
    DistrictPattern,
    Point3D,
    stable_id,
)
from app.world.layout import quantize, uniform


@dataclass(frozen=True, slots=True)
class DistrictSpec:
    """城区输入规格（与上游契约解耦的窄接口）。"""

    domain_id: str
    name: str
    node_count: int = 1
    importance: float = 0.5
    order_index: int = 0


def _center_for(
    index: int,
    total: int,
    pattern: DistrictPattern,
    *,
    config: AlgorithmConfig,
) -> Point3D:
    ring = config.platform_radius * config.district_ring_ratio
    if total <= 1:
        x, z = 0.0, 0.0
    elif pattern in (
        DistrictPattern.CORE_RING,
        DistrictPattern.RING,
        DistrictPattern.CIRCULAR,
    ):
        if total == 2:
            x, z = 0.0, -ring if index == 0 else ring
        else:
            angle = math.pi / 4 + (2 * math.pi * index) / total
            x, z = ring * math.cos(angle), ring * math.sin(angle)
    elif pattern == DistrictPattern.GRID:
        cols = math.ceil(math.sqrt(total))
        row, col = divmod(index, cols)
        span = ring * 2
        x = -ring + (span * col) / max(1, cols - 1) if cols > 1 else 0.0
        z = -ring + (span * row) / max(1, math.ceil(total / cols) - 1)
    elif pattern == DistrictPattern.RADIAL:
        # 半径交错，避免与 ring 同心重合
        radius = ring * (0.55 if index % 2 else 1.0)
        angle = (2 * math.pi * index) / total
        x, z = radius * math.cos(angle), radius * math.sin(angle)
    elif pattern == DistrictPattern.ORGANIC:
        # 角度与半径都由 seed+domain 派生的扰动，仍可复现
        angle = uniform(config.seed, "organic", index, "angle") * 2 * math.pi
        jitter = uniform(config.seed, "organic", index, "radius")
        radius = ring * (0.72 + 0.28 * jitter)
        x, z = radius * math.cos(angle), radius * math.sin(angle)
    else:  # CUSTOM —— 无自定义坐标时退回 ring，由调用方覆盖 center
        if total == 2:
            x, z = 0.0, -ring if index == 0 else ring
        else:
            angle = math.pi / 4 + (2 * math.pi * index) / total
            x, z = ring * math.cos(angle), ring * math.sin(angle)
    return Point3D(
        x=quantize(x, config.quantum), y=config.ground_height, z=quantize(z, config.quantum)
    )


def _bounds(center: Point3D, radius: float, *, config: AlgorithmConfig) -> Bounds3D:
    r = quantize(radius, config.quantum)
    return Bounds3D(
        min_x=quantize(center.x - r, config.quantum),
        max_x=quantize(center.x + r, config.quantum),
        min_y=config.ground_height,
        max_y=config.ground_height + quantize(config.platform_radius * 0.12, config.quantum),
        min_z=quantize(center.z - r, config.quantum),
        max_z=quantize(center.z + r, config.quantum),
    )


def layout_districts(
    specs: list[DistrictSpec],
    *,
    config: AlgorithmConfig,
    ground_height: float = 0.0,
) -> list[DistrictLayout]:
    """按 pattern 算所有城区中心/半径/包围盒。稳定 ID = `stable_id("sd", domain_id)`，
    与 M5.1 `build_layout` 逐字一致（跨阶段可追溯）。"""
    ordered = sorted(specs, key=lambda s: (-s.node_count, -s.importance, s.domain_id))
    total = len(ordered)
    result: list[DistrictLayout] = []
    for index, spec in enumerate(ordered):
        # 面积 ∝ 节点数，半径按 sqrt 缩放，避免大域挤爆
        base = config.platform_radius * config.district_radius_ratio
        scale = math.sqrt(max(1, spec.node_count))
        radius = quantize(base * (0.7 + 0.3 * min(2.0, scale / 3.0)), config.quantum)
        center = _center_for(index, total, config.district_pattern, config=config)
        center.y = ground_height
        result.append(
            DistrictLayout(
                district_id=stable_id("sd", spec.domain_id),
                domain_id=spec.domain_id,
                name=spec.name,
                center=center,
                radius=radius,
                bounds=_bounds(center, radius, config=config),
                pattern=config.district_pattern,
                order_index=index,
                importance=spec.importance,
            )
        )
    return result


__all__ = ["DistrictSpec", "layout_districts"]
