"""建筑规划（§4.4）：簇 → 楼。**一个知识节点不等于一栋建筑。**

**楼层级的判据是「簇」，不是「节点」**

一栋楼的主题必须是「一组概念的共同点」而不是「某一条概念」。所以规则基线按簇
切楼：一个有明确中心（度数最高者）且成员 ≥ 2 的簇 → 一栋楼，中心节点当 `hub_ref`，
其余成员当楼内房间。单节点簇不单独成楼 —— 它们并入同区最相关的楼，否则 100
节点的图谱会变成 100 栋楼。

这个规则还有个副作用是好的：**建筑数量自然随内容变化**，一个 3 簇的区和 9 簇的区
得到不同楼数（§4.3「不许所有城区强制同构」在建筑层的投影）。

**`building_id` 必须与 M5.1 逐字一致**

`build_layout` 用 `stable_id("sb", district_id, node.ref)` 命名建筑。所以这里的
`building_id` 只能是 `stable_id("sb", district_id, hub_ref)` —— 用别的派法，规划
对象与空间对象就对不上，「规划可追溯到空间对象」变成需要一张映射表来维护，而
映射表迟早会漏。

**房间上限是硬的**

`WorldGenerationConfig.buildings.max_rooms_per_building` 默认 16。超出的成员在
`build_layout` 里会被合并进已有房间并写 warning（M5.1 行为，不丢弃）。规划层提前
按这个上限分组，是为了让审核者看到「这栋楼有 22 个概念，会挤进 16 个房间」，
而不是等渲染完才发现。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.world.schemas import stable_id
from app.world_planning.context import PlanningContext
from app.world_planning.schemas import (
    BuildingPlan,
    DistrictPlan,
    PlanningCluster,
    PlanningSource,
    RoomGroupPlan,
)

#: 一个簇要成为一栋独立的楼，至少要有这么多成员。
#: 1 会让「每条概念一栋楼」，3 会让小图谱只剩两三栋 —— 2 是「一对有对比/依赖
#: 关系的概念」这个最小有意义单元的大小。
MIN_CLUSTER_SIZE_FOR_BUILDING = 2

#: 一个房间建议容纳的概念数。低于 2 房间太碎，高于 6 楼内层级就不可读。
ROOM_GROUP_SIZE = 4


@dataclass(slots=True)
class BuildingResult:
    buildings: list[BuildingPlan] = field(default_factory=list)
    repaired: int = 0
    notes: list[str] = field(default_factory=list)

    def by_district(self) -> dict[str, list[BuildingPlan]]:
        out: dict[str, list[BuildingPlan]] = {}
        for building in self.buildings:
            out.setdefault(building.district_id, []).append(building)
        return out

    def hub_refs_by_district(self) -> dict[str, list[str]]:
        """给 `SemanticPlan.hubs` 用。**顺序 = 楼的顺序**，`build_layout` 取 index 0 当 hero。"""
        out: dict[str, list[str]] = {}
        for building in self.buildings:
            out.setdefault(building.district_id, []).append(building.hub_ref)
        return out

    def members_by_district(self) -> dict[str, list[str]]:
        """给 `SemanticPlan.members` 用：不是 hub 的全部节点。"""
        out: dict[str, list[str]] = {}
        for building in self.buildings:
            out.setdefault(building.district_id, []).extend(building.node_refs)
        return out

    def room_plan_by_hub(self) -> dict[str, list[str]]:
        """给 `SemanticPlan.room_plan` 用：hub ref → 该楼内的成员序列。

        `build_layout` 按这个序列切房间（每 `max_rooms_per_building` 个一间），
        所以顺序要稳定 —— 下面按度数降序固定下来。
        """
        return {b.hub_ref: list(b.node_refs) for b in self.buildings if b.node_refs}


def _district_nodes(context: PlanningContext, district: DistrictPlan) -> list[str]:
    return [ref for ref in district.node_refs if ref in context.baseline_refs]


def _sorted_by_prominence(context: PlanningContext, refs: list[str]) -> list[str]:
    return sorted(
        refs,
        key=lambda r: (
            -context.degree_of(r),
            context.nodes[r].canonical_name if r in context.nodes else r,
            r,
        ),
    )


def _clusters_of(district: DistrictPlan, clusters: dict[str, PlanningCluster]) -> list[PlanningCluster]:
    out: list[PlanningCluster] = []
    for cluster_id in district.cluster_ids:
        cluster = clusters.get(cluster_id)
        if cluster is not None:
            out.append(cluster)
    return out


def _rule_buildings(
    context: PlanningContext,
    district: DistrictPlan,
    clusters: list[PlanningCluster],
    *,
    max_buildings: int,
    max_rooms: int,
) -> list[BuildingPlan]:
    """纯规则切楼。返回**已按 prominence 排序**的楼（第一栋会是 hero）。"""
    nodes = _district_nodes(context, district)
    if not nodes:
        return []

    # ---- 1. 每个够大的簇 → 一栋楼，簇内最中心的节点当 hub ----
    units: list[tuple[str, list[str], PlanningCluster | None]] = []
    loose: list[str] = []
    for cluster in clusters:
        members = [ref for ref in cluster.node_refs if ref in nodes]
        if not members:
            continue
        ordered = _sorted_by_prominence(context, members)
        if len(ordered) >= MIN_CLUSTER_SIZE_FOR_BUILDING and len(units) < max_buildings:
            units.append((ordered[0], ordered[1:], cluster))
        else:
            loose.extend(ordered)

    # ---- 2. 楼数不足时从「散节点」里再拆楼，保证区里至少有一栋 ----
    if not units and loose:
        ordered = _sorted_by_prominence(context, loose)
        units.append((ordered[0], ordered[1:], None))
        loose = []
    elif loose and len(units) < max_buildings:
        # 散节点按规模打包：每满 MIN_CLUSTER_SIZE_FOR_BUILDING 再开一栋，
        # 但仅在还有名额且散节点够多时。剩下的一律并进已有楼，不新开。
        ordered = _sorted_by_prominence(context, loose)
        while len(ordered) >= MIN_CLUSTER_SIZE_FOR_BUILDING * 2 and len(units) < max_buildings:
            head = ordered[0]
            take = ordered[1:]
            units.append((head, take, None))
            ordered = []
            loose = []
        # 未成楼的散节点并进「成员最少」的楼（不是「第一个」，避免小图谱里
        # 全部挤进 hero 楼导致其它楼没有房间）。
        if loose:
            target = min(range(len(units)), key=lambda i: (len(units[i][1]), i))
            hub, members, cluster = units[target]
            merged = [*members, *_sorted_by_prominence(context, ordered if ordered else loose)]
            units[target] = (hub, merged, cluster)

    # ---- 3. 超名额：把最小的楼并进最大的楼 ----
    if len(units) > max_buildings:
        units.sort(key=lambda u: (-len(u[1]) - 1, u[0]))
        keep = units[:max_buildings]
        dropped = units[max_buildings:]
        notes_refs: list[str] = []
        for hub, members, _c in dropped:
            notes_refs.append(hub)
            notes_refs.extend(members)
        target = min(range(len(keep)), key=lambda i: (len(keep[i][1]), i))
        hub, members, cluster = keep[target]
        keep[target] = (hub, [*members, *_sorted_by_prominence(context, notes_refs)], cluster)
        units = keep

    # ---- 4. 组装 ----
    out: list[BuildingPlan] = []
    for hub, members, cluster in units:
        ordered_members = _sorted_by_prominence(context, [m for m in members if m != hub])
        # 去重（同一节点可能因合并被带进来两次）
        seen: set[str] = set()
        clean = [m for m in ordered_members if not (m in seen or seen.add(m))]
        node = context.nodes.get(hub)
        name = (cluster.name if cluster is not None else (node.display_name if node else hub))
        theme = (cluster.theme if cluster is not None else "")
        purpose = (cluster.semantic_purpose if cluster is not None else "")
        out.append(
            BuildingPlan(
                building_id=stable_id("sb", district.district_id, hub),
                district_id=district.district_id,
                name=name[:120],
                description=(node.definition[:2000] if node and node.definition else ""),
                building_theme=theme[:200] or (node.display_name if node else ""),
                building_type="knowledge-tower",
                semantic_purpose=purpose[:400]
                or f"承载 {len(clean)} 个概念的楼内组织",
                hub_ref=hub,
                node_refs=clean,
                room_groups=_room_groups(context, clean, max_rooms=max_rooms),
                source_refs=[context.nodes[r].trace() for r in [hub, *clean[:8]] if r in context.nodes],
                source=PlanningSource.RULE,
            )
        )

    out.sort(key=lambda b: (-context.degree_of(b.hub_ref), b.building_id))
    return out


def _room_groups(
    context: PlanningContext, refs: list[str], *, max_rooms: int
) -> list[RoomGroupPlan]:
    """把楼内成员切成房间组。**顺序即楼层顺序**（`build_layout` 按序切）。"""
    if not refs:
        return []
    chunks: list[list[str]] = []
    remaining = list(refs)
    room_cap = max(1, max_rooms)
    while remaining and len(chunks) < room_cap:
        take = min(ROOM_GROUP_SIZE, len(remaining))
        # 最后一组若只剩 1 个而上一组还有余量，把它并进上一组，避免「一间房只有一个
        # 概念」的碎房间。
        if take == 1 and chunks:
            chunks[-1].extend(remaining)
            remaining = []
            break
        chunks.append(remaining[:take])
        remaining = remaining[take:]
    if remaining:  # 房间数已满，剩下的并进最后一组（与 build_layout 的合并语义一致）
        chunks[-1].extend(remaining)

    groups: list[RoomGroupPlan] = []
    for index, chunk in enumerate(chunks):
        first = context.nodes.get(chunk[0])
        label = first.display_name if first is not None else f"Section {index + 1}"
        groups.append(
            RoomGroupPlan(
                name=label[:120],
                node_refs=chunk,
                purpose=f"{len(chunk)} 个概念同层（第 {index + 1} 层）",
            )
        )
    return groups


def plan_buildings(
    context: PlanningContext,
    districts: list[DistrictPlan],
    clusters: list[PlanningCluster],
    *,
    suggestions: list[dict[str, Any]] | None = None,
    max_buildings_per_district: int = 12,
    max_rooms_per_building: int = 16,
) -> BuildingResult:
    """入口：规则切楼 → 尝试用 AI 建议替换 → 修复 → 兜底覆盖。

    **AI 建议不是「覆盖」，是「改进」**：只有当一个建议相对规则结果确实更好
    （hub 合法、成员覆盖不减少、楼数不超限）才采纳；否则保留规则结果并记 note。
    理由：模型经常只回一半的区，直接覆盖会让另一半的楼凭空消失。
    """
    result = BuildingResult()
    cluster_index = {c.cluster_id: c for c in clusters}
    by_district_rule: dict[str, list[BuildingPlan]] = {}

    for district in districts:
        inside = _clusters_of(district, cluster_index)
        by_district_rule[district.district_id] = _rule_buildings(
            context,
            district,
            inside,
            max_buildings=max_buildings_per_district,
            max_rooms=max_rooms_per_building,
        )

    # ---- 对齐 AI 建议 ----
    proposals: dict[str, list[dict[str, Any]]] = {}
    for raw_district in suggestions or []:
        if not isinstance(raw_district, dict):
            result.repaired += 1
            continue
        district_id = str(raw_district.get("district_id") or "").strip()
        if district_id not in by_district_rule:
            result.repaired += 1
            result.notes.append(f"建筑建议引用了不存在的城区 {district_id!r}，已忽略")
            continue
        buildings = raw_district.get("buildings")
        if not isinstance(buildings, list) or not buildings:
            result.repaired += 1
            continue
        proposals[district_id] = buildings

    for district in districts:
        rule_buildings = by_district_rule[district.district_id]
        raw_buildings = proposals.get(district.district_id)
        if not raw_buildings:
            result.buildings.extend(rule_buildings)
            continue
        accepted = _accept_proposals(
            context,
            district,
            rule_buildings,
            raw_buildings,
            max_buildings=max_buildings_per_district,
            max_rooms=max_rooms_per_building,
            result=result,
        )
        result.buildings.extend(accepted)

    # ---- 全局兜底：任何基线节点都不许消失 ----
    planned = {ref for b in result.buildings for ref in b.all_refs}
    missing = context.baseline_refs - planned
    if missing:
        # 极端情况（AI 建议把某区清空）才走到这里；把漏掉的节点并进同区成员最少的楼。
        result.notes.append(
            f"{len(missing)} 个节点未被任何建筑认领，已并进所属城区成员最少的建筑"
        )
        district_of = {ref: d.district_id for d in districts for ref in d.node_refs}
        for ref in sorted(missing):
            district_id = district_of.get(ref)
            candidates = [b for b in result.buildings if b.district_id == district_id]
            if not candidates:
                continue
            target = min(candidates, key=lambda b: (len(b.node_refs), b.building_id))
            target.node_refs.append(ref)
            target.node_refs = _sorted_by_prominence(context, target.node_refs)
            target.room_groups = _room_groups(
                context, target.node_refs, max_rooms=max_rooms_per_building
            )
            result.repaired += 1

    result.buildings.sort(
        key=lambda b: (
            b.district_id,
            -context.degree_of(b.hub_ref),
            b.building_id,
        )
    )
    return result


def _accept_proposals(
    context: PlanningContext,
    district: DistrictPlan,
    rule_buildings: list[BuildingPlan],
    raw_buildings: list[dict[str, Any]],
    *,
    max_buildings: int,
    max_rooms: int,
    result: BuildingResult,
) -> list[BuildingPlan]:
    """把一个城区的 AI 建筑建议修成合法楼；不合法时退回规则结果。"""
    district_nodes = set(_district_nodes(context, district))
    used: set[str] = set()
    out: list[BuildingPlan] = []

    for raw in raw_buildings:
        if not isinstance(raw, dict):
            result.repaired += 1
            continue
        hub_ref = str(raw.get("hub_ref") or "").strip()
        if hub_ref not in district_nodes or hub_ref in used:
            result.repaired += 1
            result.notes.append(
                f"城区 {district.district_id} 的建筑 hub {hub_ref!r} 不在该城区或已被占用，已剔除"
            )
            continue
        members: list[str] = []
        dirty = 0
        for value in raw.get("node_refs") or []:
            ref = str(value or "").strip()
            if not ref or ref == hub_ref:
                if ref == hub_ref:
                    dirty += 1
                continue
            if ref not in district_nodes or ref in used:
                dirty += 1
                continue
            if ref in members:
                dirty += 1
                continue
            members.append(ref)
        if dirty:
            result.repaired += dirty
            result.notes.append(
                f"建筑 {raw.get('name')!r} 的 {dirty} 个成员引用无效/跨区/重复，已剔除"
            )
        used.add(hub_ref)
        used.update(members)

        ordered = _sorted_by_prominence(context, members)
        node = context.nodes.get(hub_ref)
        room_names = [str(n).strip() for n in (raw.get("room_names") or []) if str(n).strip()]
        out.append(
            BuildingPlan(
                building_id=stable_id("sb", district.district_id, hub_ref),
                district_id=district.district_id,
                name=str(raw.get("name") or (node.display_name if node else hub_ref))[:120],
                description=str(raw.get("description") or "")[:2000],
                building_theme=str(raw.get("building_theme") or "")[:200],
                building_type="knowledge-tower",
                semantic_purpose=str(raw.get("semantic_purpose") or "")[:400],
                hub_ref=hub_ref,
                node_refs=ordered,
                room_groups=_named_room_groups(context, ordered, room_names, max_rooms=max_rooms),
                source_refs=[
                    context.nodes[r].trace() for r in [hub_ref, *ordered[:8]] if r in context.nodes
                ],
                source=PlanningSource.AI,
            )
        )

    if not out:
        result.repaired += 1
        result.notes.append(
            f"城区 {district.district_id} 的建筑建议全部无效，已退回规则切楼"
        )
        return list(rule_buildings)

    if len(out) > max_buildings:
        result.repaired += len(out) - max_buildings
        result.notes.append(
            f"城区 {district.district_id} 的建筑数 {len(out)} 超过上限 {max_buildings}，"
            "已把多出的楼并进成员最少的楼"
        )
        keep = out[:max_buildings]
        for extra in out[max_buildings:]:
            target = min(range(len(keep)), key=lambda i: (len(keep[i].node_refs), i))
            merged = [*keep[target].node_refs, *extra.node_refs, *extra.all_refs]
            seen: set[str] = set()
            clean = [r for r in merged if r != keep[target].hub_ref and not (r in seen or seen.add(r))]
            keep[target].node_refs = _sorted_by_prominence(context, clean)
            keep[target].room_groups = _room_groups(
                context, keep[target].node_refs, max_rooms=max_rooms
            )
        out = keep

    # 覆盖检查：建议漏掉的区内节点，并进成员最少的楼（不静默丢）
    covered = {ref for b in out for ref in b.all_refs}
    missing = sorted(district_nodes - covered)
    if missing:
        result.repaired += len(missing)
        result.notes.append(
            f"城区 {district.district_id} 有 {len(missing)} 个节点未被 AI 分配，"
            "已并进成员最少的建筑"
        )
        target = min(out, key=lambda b: (len(b.node_refs), b.building_id))
        merged = [*target.node_refs, *missing]
        target.node_refs = _sorted_by_prominence(context, merged)
        target.room_groups = _room_groups(context, target.node_refs, max_rooms=max_rooms)

    out.sort(key=lambda b: (-context.degree_of(b.hub_ref), b.building_id))
    return out


def _named_room_groups(
    context: PlanningContext,
    refs: list[str],
    room_names: list[str],
    *,
    max_rooms: int,
) -> list[RoomGroupPlan]:
    """按模型给的房间名顺序分组：`room_names[i]` 对应前若干成员的组。

    模型只说「我有 4 个房间，分别叫 A/B/C/D」而不给每组的成员时，按等分兜底 ——
    这是唯一允许「按数量」的地方，因为组名数量本身就是模型对「几层楼」的判断。
    """
    if not refs:
        return []
    if not room_names:
        return _room_groups(context, refs, max_rooms=max_rooms)
    groups_count = min(len(room_names), max(1, max_rooms), len(refs))
    base = len(refs) // groups_count
    extra = len(refs) % groups_count
    out: list[RoomGroupPlan] = []
    cursor = 0
    for index in range(groups_count):
        size = base + (1 if index < extra else 0)
        if size <= 0:
            continue
        chunk = refs[cursor : cursor + size]
        cursor += size
        out.append(
            RoomGroupPlan(
                name=room_names[index][:120],
                node_refs=chunk,
                purpose=f"{len(chunk)} 个概念同层（第 {index + 1} 层）",
            )
        )
    if cursor < len(refs):
        out[-1].node_refs.extend(refs[cursor:])
    return out


__all__ = [
    "MIN_CLUSTER_SIZE_FOR_BUILDING",
    "ROOM_GROUP_SIZE",
    "BuildingResult",
    "plan_buildings",
]
