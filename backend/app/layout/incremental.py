"""M5.3 Module G/H：确定性指纹 + 增量更新。

§三 Module G：Seed / Algorithm Version / Stable IDs / Layout Version / Input Fingerprint；
§三 Module H：新增/删除/尺寸变更/重要度变更/连接变化，保留未变对象位置。

核心策略：对象 ID 语义派生（不含序号/坐标/时间），因此「同一语义 → 同一 ID」；
对比前后对象索引，只重算 added/removed/reshaped，kept 对象坐标逐字保留。
"""
from __future__ import annotations

from dataclasses import dataclass

from app.layout.schemas import (
    BuildingPlacement,
    DistrictLayout,
    PhysicalRoute,
    input_fingerprint,
    stable_id,
)


@dataclass(frozen=True, slots=True)
class LayoutDiff:
    added: list[str]
    removed: list[str]
    kept: int
    reshaped: list[str]
    moved: list[dict]
    stable_id_reuse_rate: float


def _index(
    districts: list[DistrictLayout],
    buildings: list[BuildingPlacement],
    routes: list[PhysicalRoute],
) -> dict[str, tuple[str, str]]:
    """stable id → (kind, 位置/形状指纹)。"""
    out: dict[str, tuple[str, str]] = {}
    for d in districts:
        out[d.district_id] = (
            "district",
            f"{d.center.x:.3f},{d.center.z:.3f},{d.radius:.3f}",
        )
    for b in buildings:
        out[b.building_id] = (
            "building",
            f"{b.position.x:.3f},{b.position.z:.3f},{b.rotation_y:.4f},"
            f"{b.footprint.width:.3f},{b.footprint.depth:.3f},{b.footprint.height:.3f}",
        )
    for r in routes:
        path = ",".join(f"{p.x:.3f},{p.z:.3f}" for p in r.points)
        out[r.route_id] = ("route", path)
    return out


def diff_layouts(
    previous: tuple[list[DistrictLayout], list[BuildingPlacement], list[PhysicalRoute]] | None,
    current: tuple[list[DistrictLayout], list[BuildingPlacement], list[PhysicalRoute]],
) -> LayoutDiff:
    before = _index(*previous) if previous else {}
    after = _index(*current)
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    kept = sorted(set(before) & set(after))
    reshaped = sorted(k for k in kept if before[k][1] != after[k][1])
    moved = [
        {"stableId": k, "kind": after[k][0], "from": before[k][1], "to": after[k][1]}
        for k in reshaped
    ]
    total = len(after)
    return LayoutDiff(
        added=added,
        removed=removed,
        kept=len(kept),
        reshaped=reshaped,
        moved=moved,
        stable_id_reuse_rate=round(len(kept) / total, 6) if total else 1.0,
    )


def incremental_ids(*semantic_parts_per_object: tuple[str, ...]) -> dict[str, str]:
    """批量派生稳定 ID。输入是每对象一组语义串，输出 {join → id}。"""
    return {
        "\x1f".join(parts): stable_id("obj", *parts)
        for parts in semantic_parts_per_object
    }


def fingerprint_for(
    *,
    graph_id: str,
    graph_version: int,
    config_signature: str,
    algorithm_version: str,
    draft_checksum: str = "",
) -> str:
    """输入指纹：所有影响布局的上游语义串。同指纹同算法必得同布局。"""
    return input_fingerprint(
        graph_id, graph_version, config_signature, algorithm_version, draft_checksum
    )


__all__ = ["LayoutDiff", "diff_layouts", "fingerprint_for", "incremental_ids"]
