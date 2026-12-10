"""空间学习单元派生：把 M5.3 布局 + M5.2 草稿摊平成三层可点击单元。

**为什么房间层来自 M5.2 而不是 M5.3**：M5.3 的 `BuildingPlacement` 只有
`source_node_ref`（单个字符串），没有房间层；房间结构在 M5.2
`PlanningDraftContent.buildings[].room_groups`（`RoomGroupPlan`）里。强行在 M5.3
补房间层会改动已验收契约（M5.5 §七 禁止项），因此在读取侧 join —— 布局给几何与
位置，草稿给房间语义。

**确定性**：所有单元按 `unit_type` 权重 + `unit_id` 字典序排序；`node_ref` 取该
单元 `node_refs` 里字典序最小的那个。同一份 layout + draft 在任何机器上产出逐字
相同的单元列表与相同的 `node_ref`。
"""
from __future__ import annotations

import re
from typing import Any

from app.learning.dto import SpaceUnit
from app.learning.schemas import stable_id

#: 单元排序权重：城区在前（导航），建筑居中（点击目标），房间在后（细节）。
_TYPE_ORDER = {"district": 0, "building": 1, "room": 2}

#: 房间名清洗：保留字母数字与中文，其余折叠成单个连字符。
_NON_SLUG = re.compile(r"[^0-9a-zA-Z\u4e00-\u9fff]+")


def _slug(value: str) -> str:
    cleaned = _NON_SLUG.sub("-", (value or "").strip()).strip("-").lower()
    return cleaned or "unit"


def _first_ref(refs: list[str]) -> str:
    """确定性首选：字典序最小。空列表返回空串，调用方据此判 `learnable`。"""
    cleaned = sorted({r for r in refs if r and r.strip()})
    return cleaned[0] if cleaned else ""


def _as_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [str(v) for v in value if v and str(v).strip()]


def district_units(layout: Any) -> list[SpaceUnit]:
    """城区单元。`node_ref` 用 `domain_id` —— 城区在知识图里就是领域节点。"""
    units: list[SpaceUnit] = []
    for district in getattr(layout, "districts", None) or []:
        domain_id = (getattr(district, "domain_id", "") or "").strip()
        district_id = getattr(district, "district_id", "")
        units.append(
            SpaceUnit(
                unit_id=f"district:{district_id}",
                unit_type="district",
                node_ref=domain_id or district_id,
                node_refs=[domain_id] if domain_id else [],
                label=getattr(district, "name", "") or district_id,
                district_id=district_id,
                importance=float(getattr(district, "importance", 0.5) or 0.5),
                learnable=bool(domain_id),
            )
        )
    return units


def building_units(layout: Any) -> list[SpaceUnit]:
    """建筑单元。`node_ref` 用 `source_node_ref`（语义 slug），不是 `building_id`。

    理由：进度表要能在 M5.2 重新生成草稿后仍然匹配同一知识节点；`building_id`
    是布局内的顺序编号，草稿重排就变。
    """
    units: list[SpaceUnit] = []
    for placement in getattr(layout, "buildings", None) or []:
        node_ref = (getattr(placement, "source_node_ref", "") or "").strip()
        building_id = getattr(placement, "building_id", "")
        district_id = getattr(placement, "district_id", "")
        units.append(
            SpaceUnit(
                unit_id=f"building:{building_id}",
                unit_type="building",
                node_ref=node_ref or building_id,
                node_refs=[node_ref] if node_ref else [],
                label=getattr(placement, "building_type", "") or building_id,
                district_id=district_id or None,
                building_id=building_id,
                parent_unit_id=f"district:{district_id}" if district_id else None,
                importance=float(getattr(placement, "importance", 0.5) or 0.5),
                learnable=bool(node_ref),
            )
        )
    return units


def _room_plans(draft: Any) -> dict[str, list[Any]]:
    """`building_id → room_groups`。草稿缺失时返回空 dict（房间层整层不产出）。"""
    content = getattr(draft, "content", None)
    buildings = getattr(content, "buildings", None) if content is not None else None
    index: dict[str, list[Any]] = {}
    for plan in buildings or []:
        building_id = (getattr(plan, "building_id", "") or "").strip()
        groups = getattr(plan, "room_groups", None) or []
        if building_id and groups:
            index[building_id] = list(groups)
    return index


def room_units(layout: Any, draft: Any = None) -> list[SpaceUnit]:
    """房间单元。`room_groups` 缺失时整层不产出 —— 不编造房间。

    `unit_id` 用 `room:{building_id}:{room_slug}`，而 `node_ref` 用组内最小 slug，
    因为房间的语义身份是它承载的节点，不是它的显示名（显示名在 M5.2 里可自由改）。
    """
    rooms_by_building = _room_plans(draft)
    if not rooms_by_building:
        return []

    units: list[SpaceUnit] = []
    for placement in getattr(layout, "buildings", None) or []:
        building_id = getattr(placement, "building_id", "")
        groups = rooms_by_building.get(building_id)
        if not groups:
            continue
        district_id = getattr(placement, "district_id", "")
        for group in groups:
            name = (getattr(group, "name", "") or "").strip()
            refs = _as_list(getattr(group, "node_refs", None))
            node_ref = _first_ref(refs)
            if not name and not node_ref:
                continue
            label = name or node_ref
            units.append(
                SpaceUnit(
                    unit_id=f"room:{building_id}:{_slug(label)}",
                    unit_type="room",
                    node_ref=node_ref or f"room:{building_id}:{_slug(label)}",
                    node_refs=refs,
                    label=label,
                    district_id=district_id or None,
                    building_id=building_id,
                    room_name=label,
                    parent_unit_id=f"building:{building_id}",
                    importance=float(getattr(placement, "importance", 0.5) or 0.5),
                    learnable=bool(node_ref),
                )
            )
    return units


def build_space_units(layout: Any, draft: Any = None) -> list[SpaceUnit]:
    """三层合并 + 确定性排序 + 去重。

    去重按 `unit_id`；同一 `unit_id` 重复出现时保留**信息更全**的那条（`node_refs`
    更多者优先），避免同一房间因草稿重复条目被列两次。
    """
    merged: dict[str, SpaceUnit] = {}
    for unit in (
        district_units(layout) + building_units(layout) + room_units(layout, draft)
    ):
        existing = merged.get(unit.unit_id)
        if existing is None or len(unit.node_refs) > len(existing.node_refs):
            merged[unit.unit_id] = unit

    ordered = sorted(
        merged.values(),
        key=lambda u: (_TYPE_ORDER.get(u.unit_type, 9), u.unit_id),
    )
    # 按父单元聚拢：同级内部保持字典序，但子级紧跟在父级之后，方便前端渲染树。
    parent_index = {u.unit_id: u for u in ordered}
    grouped: list[SpaceUnit] = []
    for unit in ordered:
        if unit.parent_unit_id and unit.parent_unit_id in parent_index:
            continue
        grouped.append(unit)
        if unit.unit_type == "district":
            children = [u for u in ordered if u.parent_unit_id == unit.unit_id]
            grouped.extend(children)
            for child in children:
                grouped.extend(
                    u for u in ordered if u.parent_unit_id == child.unit_id
                )
    # 兜底：父单元缺失（草稿里有房间但布局里没对应建筑）的孤儿也要出现。
    seen = {u.unit_id for u in grouped}
    grouped.extend(u for u in ordered if u.unit_id not in seen)
    return grouped


def learnable_refs(units: list[SpaceUnit]) -> list[str]:
    """展平出全部可学习节点 slug，去重保序。进度聚合与统计都用它。"""
    seen: set[str] = set()
    ordered: list[str] = []
    for unit in units:
        for ref in unit.node_refs or [unit.node_ref]:
            if ref and ref not in seen:
                seen.add(ref)
                ordered.append(ref)
    return ordered


def unit_for_ref(units: list[SpaceUnit], node_ref: str) -> SpaceUnit | None:
    """把节点 slug 反查回最具体的单元：优先房间 → 建筑 → 城区。"""
    candidates = [u for u in units if node_ref in (u.node_refs or [u.node_ref])]
    if not candidates:
        return None
    candidates.sort(key=lambda u: (-_TYPE_ORDER.get(u.unit_type, 0), u.unit_id))
    return candidates[0]


def anchor_label(unit: SpaceUnit) -> str:
    """给 LLM 生成记忆线索时用的空间锚点文本，例如
    `记忆金穹 › 存档塔 › 第一层索引室`。缺父级时用现有层级拼接。"""
    parts = [unit.label]
    if unit.room_name and unit.room_name != unit.label:
        parts.insert(0, unit.room_name)
    if unit.building_id:
        parts.append(unit.building_id)
    if unit.district_id:
        parts.append(unit.district_id)
    return " › ".join(dict.fromkeys(p for p in parts if p))


def unit_signature(units: list[SpaceUnit]) -> str:
    """单元集合的指纹。用于判断「布局没变则不必重建学习索引」。"""
    return stable_id(
        "space", *[f"{u.unit_id}={u.node_ref}" for u in sorted(units, key=lambda x: x.unit_id)]
    )


__all__ = [
    "district_units",
    "building_units",
    "room_units",
    "build_space_units",
    "learnable_refs",
    "unit_for_ref",
    "anchor_label",
    "unit_signature",
]
