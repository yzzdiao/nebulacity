"""M5.1 确定性空间布局（§5）。

**这一层绝对不含随机状态机**。所有「随机」都来自 `uniform(*parts)`：把语义键
（node ref / district id / slot index）哈希成 [0,1) 的浮点数。三个性质：

- 无状态：不存在「先调 A 还是先调 B」的顺序依赖，checksum 就不会因遍历顺序漂移；
- 可复现：同键永远同值，跨进程、跨 Python 版本一致（sha256，不用内置 `hash()`）；
- 可局部化：给某城区加一栋楼，不会改变其它城区的取值。

**`seed` 只进哈希前缀**，因此换 seed = 换视觉细节（variant/抖动），不换分组与层级。
这条是 §5「同图谱同配置可复现」与「不同风格世界」共存的关键。

**碰撞检测**是迭代式径向推开：按 (stable_id) 排序后逐对检查，冲突的一方沿
「离开放置原点」的方向外推。迭代次数与步长固定，超过上限只记 warning 而不
无限循环 —— 布局算法不能因为一个坏输入卡死请求。
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field

from app.world.mapping import (
    DomainView,
    NodeView,
    SemanticPlan,
    anchor_kind_for,
    connection_geometry,
    connection_kind_for,
    district_signature_for,
    domain_label_and_color,
    evidence_status_of,
)
from app.world.schemas import (
    AnchorKind,
    AssetReference,
    Bounds2D,
    ConnectionKind,
    Footprint,
    MemoryAnchor,
    Point2D,
    SpatialBuilding,
    SpatialConnection,
    SpatialConnectionEndpoint,
    SpatialDistrict,
    SpatialRoom,
    TraceRef,
    WorldGenerationConfig,
    WorldObjectKind,
    stable_id,
)

# ----------------------------------------------------------------- 确定性「随机」


def uniform(*parts: object) -> float:
    """由语义键得到 [0,1) 的确定性浮点。**无状态、跨进程一致**。"""
    raw = "\x1f".join(str(p) for p in parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return int(digest[:16], 16) / float(1 << 64)


def pick(*parts: object, lo: float, hi: float) -> float:
    """确定性区间取值。"""
    return lo + (hi - lo) * uniform(*parts)


def quantize(value: float, quantum: float) -> float:
    """量化到网格：docs/03 §1.2 要求 0.5u 网格防 z-fighting。"""
    if quantum <= 0:
        return value
    return round(value / quantum) * quantum


# ----------------------------------------------------------------- 尺寸表

#: 五类建筑的体量包络 (w_min, w_max, d_min, d_max, h_min, h_max)。
#: 取自 `apps/web/src/data/cityData.ts` 的 `KIND_SIZE`，保持视觉与现有城市一致。
KIND_ENVELOPE: dict[str, tuple[float, float, float, float, float, float]] = {
    "knowledge-tower": (16.0, 22.0, 16.0, 22.0, 82.0, 132.0),
    "research-building": (30.0, 44.0, 22.0, 32.0, 28.0, 46.0),
    "data-center": (34.0, 48.0, 34.0, 48.0, 18.0, 30.0),
    "residential-tower": (14.0, 20.0, 14.0, 20.0, 44.0, 76.0),
    "energy-core": (20.0, 27.0, 20.0, 27.0, 22.0, 34.0),
}

#: 建筑类型 → GLB 资产 ID（docs/03 §8.2 的 `bld.*` 命名，前端 Adapter 负责映射到
#: 现有五组件。蓝图只给设计图语义，不绑定实现）。
KIND_ASSET: dict[str, str] = {
    "knowledge-tower": "bld.core",
    "research-building": "bld.lab",
    "data-center": "bld.archive",
    "residential-tower": "bld.block",
    "energy-core": "bld.bridge",
}

_DIFFICULTY_INDEX = {"foundation": 0, "intermediate": 1, "advanced": 2}


# ----------------------------------------------------------------- 布局结果

@dataclass(slots=True)
class LayoutResult:
    """`SemanticPlan` + 配置 → 全部空间对象（还没拼成 WorldBlueprint）。

    `object_index` 是 node ref → 承载对象的映射，最后会被转成蓝图的 `trace_index`。
    """

    districts: list[SpatialDistrict] = field(default_factory=list)
    connections: list[SpatialConnection] = field(default_factory=list)
    object_index: dict[str, str] = field(default_factory=dict)
    bounds: Bounds2D = field(
        default_factory=lambda: Bounds2D(min_x=-300.0, max_x=300.0, min_z=-300.0, max_z=300.0)
    )
    warnings: list[str] = field(default_factory=list)

    @property
    def building_count(self) -> int:
        return sum(len(d.buildings) for d in self.districts)

    @property
    def room_count(self) -> int:
        return sum(len(b.rooms) for d in self.districts for b in d.buildings)

    @property
    def anchor_count(self) -> int:
        return sum(
            len(r.anchors) for d in self.districts for b in d.buildings for r in b.rooms
        )


# ----------------------------------------------------------------- 城区布局


def _district_center(
    index: int,
    total: int,
    *,
    ring_radius: float,
) -> Point2D:
    """区块中心沿圆周均分。

    `total == 1` 时放原点（单域图谱不该出现四角空地块）；`total == 4` 时
    角度从 π/4 起算，得到 (+,+)/(-,+)/(-,-)/(+,-) 四角，与现有静态城市一致。
    """
    if total <= 1:
        return Point2D(x=0.0, z=0.0)
    if total == 2:
        return Point2D(
            x=0.0 if index == 0 else 0.0,
            z=-ring_radius if index == 0 else ring_radius,
        )
    angle = math.pi / 4 + (2 * math.pi * index) / total
    return Point2D(x=ring_radius * math.cos(angle), z=ring_radius * math.sin(angle))


def _building_size(
    *,
    kind: str,
    importance: float,
    difficulty: str,
    district_id: str,
    node_ref: str,
    seed: int,
    config: WorldGenerationConfig,
) -> tuple[float, float, float]:
    """(width, depth, height)。包络内插值，量化到网格。"""
    envelope = KIND_ENVELOPE.get(kind, KIND_ENVELOPE["knowledge-tower"])
    w_min, w_max, d_min, d_max, h_min, h_max = envelope
    # importance 决定在同类型包络里的位置；difficulty 只给 6% 的额外加成
    # —— 难度已经是 archetype 的选择依据，再大幅影响尺寸会让高难楼群失衡。
    diff_bonus = _DIFFICULTY_INDEX.get(difficulty, 0) * 0.06
    t = min(1.0, importance + diff_bonus)
    width = quantize(pick(seed, district_id, node_ref, "w", lo=w_min, hi=w_max), config.geometry.coordinate_quantum)
    depth = quantize(pick(seed, district_id, node_ref, "d", lo=d_min, hi=d_max), config.geometry.coordinate_quantum)
    height = h_min + (h_max - h_min) * t
    height = round(height / 0.5) * 0.5
    return max(width, 4.0), max(depth, 4.0), max(height, 6.0)


def _slot_positions(
    district: SpatialDistrict,
    *,
    count: int,
    config: WorldGenerationConfig,
) -> list[Point2D]:
    """城区内的槽位坐标：0 号是 hero（中心），其余环形均分。

    环形角度与现有 `cityData.buildDistrict` 同步（`2π*(i-1)/(slots-1) + 0.36`），
    这样「4 域 × 8 楼」的默认配置在视觉上与静态城市重合，切换时不会突兀。
    """
    if count <= 0:
        return []
    slots = max(count, config.geometry.building_slot_count) if count > 1 else 1
    positions: list[Point2D] = [
        Point2D(
            x=quantize(district.center.x, config.geometry.coordinate_quantum),
            z=quantize(district.center.z, config.geometry.coordinate_quantum),
        )
    ]
    ring_min = district.radius * config.geometry.building_ring_min
    ring_max = district.radius * config.geometry.building_ring_max
    for i in range(1, count):
        angle = ((i - 1) / max(1, slots - 1)) * 2 * math.pi + 0.36
        distance = pick(
            config.seed, district.district_id, "slot", i,
            lo=ring_min, hi=ring_max,
        )
        positions.append(
            Point2D(
                x=quantize(
                    district.center.x + distance * math.cos(angle),
                    config.geometry.coordinate_quantum,
                ),
                z=quantize(
                    district.center.z + distance * math.sin(angle),
                    config.geometry.coordinate_quantum,
                ),
            )
        )
    return positions


def _resolve_collisions(
    buildings: list[SpatialBuilding],
    *,
    district_center: Point2D,
    config: WorldGenerationConfig,
    max_iterations: int = 8,
    warning_sink: list[str] | None = None,
) -> list[str]:
    """径向推开重叠建筑。返回 warning 列表（无法消解时留痕，**不静默**）。

    只推开「同一个城区内」的建筑：跨城区重叠由 `district_ring_ratio` 与
    `district_radius_ratio` 保证不成立。推开方向始终是「远离城区中心」，
    因此多次迭代收敛（不会来回顶）。

    `warning_sink` 传入时再就地追加一份，调用方能把告警汇总到同一个列表。
    """
    warnings: list[str] = []
    if len(buildings) <= 1:
        return warnings
    factor = config.geometry.min_spacing_factor
    quantum = config.geometry.coordinate_quantum
    for _ in range(max_iterations):
        moved = False
        ordered = sorted(buildings, key=lambda b: b.building_id)
        for i, first in enumerate(ordered):
            for second in ordered[i + 1:]:
                dx = second.position.x - first.position.x
                dz = second.position.z - first.position.z
                min_gap = factor * (
                    max(first.footprint.width, first.footprint.depth)
                    + max(second.footprint.width, second.footprint.depth)
                ) / 2.0
                distance = math.hypot(dx, dz)
                if distance >= min_gap:
                    continue
                # 圆心重合时给一个确定性偏移方向（按 second 的 id 决定，避免 NaN）。
                if distance < 1e-6:
                    angle = uniform(second.building_id, "overlap") * 2 * math.pi
                    dx, dz, distance = math.cos(angle), math.sin(angle), 1.0
                push = (min_gap - distance) + quantum
                outward_x = second.position.x - district_center.x
                outward_z = second.position.z - district_center.z
                norm = math.hypot(outward_x, outward_z)
                if norm < 1e-6:
                    outward_x, outward_z, norm = dx, dz, distance
                second.position = Point2D(
                    x=quantize(second.position.x + push * outward_x / norm, quantum),
                    z=quantize(second.position.z + push * outward_z / norm, quantum),
                )
                moved = True
        if not moved:
            return warnings
    message = (
        "collision resolution hit its iteration cap; some buildings may still overlap"
    )
    warnings.append(message)
    if warning_sink is not None:
        warning_sink.append(message)
    return warnings


# ----------------------------------------------------------------- 房间 / 锚点


def _golden_angle(index: int) -> float:
    """黄金角：第 i 个锚点的角度。用 2π/φ 保证任何 n 都不成规整多边形。"""
    return (index * 2.399963229728653) % (2 * math.pi)


def _split_by_room_plan(
    *,
    district: "SpatialDistrict",
    plan: SemanticPlan,
    member_nodes: list[NodeView],
) -> tuple[dict[str, list[NodeView]], list[NodeView]]:
    """按 `plan.room_plan` 把成员拆成 (已规划: building_id → 有序成员, 未规划列表)。

    三条防御：
    1. `room_plan` 的键是 **hub node ref**（M5.2 规划层用 node ref 说话），到我
       们这里要换成 building_id。映射不上就当作没规划过，**不静默丢节点**。
    2. 同一个节点若被多个楼同时认领（AI 给了重复分配），只认第一栋，其余记
       warning —— 这是「重复归属」在几何层的最后一道拦截。
    3. `room_plan` 里提到的节点若本区没有（跨区误规划），直接忽略并记 warning。
    """
    if not plan.room_plan:
        return {}, list(member_nodes)
    by_ref = {node.ref: node for node in member_nodes}
    hub_to_building = {b.trace.source_ref: b.building_id for b in district.buildings}
    planned: dict[str, list[NodeView]] = {}
    claimed: set[str] = set()
    for hub_ref, member_refs in plan.room_plan.items():
        building_id = hub_to_building.get(hub_ref)
        if building_id is None:
            continue
        bucket = planned.setdefault(building_id, [])
        for ref in member_refs:
            node = by_ref.get(ref)
            if node is None:
                plan.warnings.append(
                    f"room_plan references unknown node {ref} for building {building_id}"
                )
                continue
            if ref in claimed:
                plan.warnings.append(
                    f"node {ref} planned into multiple buildings; kept the first"
                )
                continue
            claimed.add(ref)
            bucket.append(node)
    unplanned = [node for node in member_nodes if node.ref not in claimed]
    return planned, unplanned


def _make_room(
    *,
    building: SpatialBuilding,
    node: NodeView,
    index: int,
    config: WorldGenerationConfig,
) -> SpatialRoom:
    room_id = stable_id("sr", building.building_id, node.ref)
    anchor = MemoryAnchor(
        anchor_id=stable_id("ma", room_id, node.ref),
        kind=anchor_kind_for(node),
        trace=node.trace(),
        angle=round(_golden_angle(0), 4),
        radius=3.2,
        height=1.5,
        label=node.display_name,
        asset=AssetReference(
            asset_id=f"artifact.{anchor_kind_for(node).value}",
            variant_params={"emissive": 0.8},
        ),
    )
    floors = max(1, int(building.height // 12))
    return SpatialRoom(
        room_id=room_id,
        building_id=building.building_id,
        name=node.display_name,
        level=min(199, index // 4 % floors),
        trace=node.trace(),
        radius=6.0,
        height=4.0,
        anchors=[anchor] if config.include_anchors else [],
        merged_node_refs=[],
    )


# ----------------------------------------------------------------- 主入口


def build_layout(plan: SemanticPlan, *, config: WorldGenerationConfig) -> LayoutResult:
    """`SemanticPlan` → `LayoutResult`（§5 的确定性部分）。

    顺序：城区 → 建筑 → 房间 → 连接。连接必须最后算，因为它的端点要解析成
    已经存在的 building / room / district ID。
    """
    result = LayoutResult()
    geometry = config.geometry
    domains = [d for d in plan.domains if d.nodes]
    total = len(domains)
    ring_radius = geometry.platform_radius * geometry.district_ring_ratio / math.sqrt(2)
    district_radius = geometry.platform_radius * geometry.district_radius_ratio

    # ---- 1. 城区 ----
    for order, domain in enumerate(domains):
        label, accent = domain_label_and_color(
            domain.domain_id, palette=config.districts.palette
        )
        center = _district_center(order, total, ring_radius=ring_radius)
        # 城区中心也量化：建筑坐标由「中心 + 半径偏移」得出，中心带小数会让
        # 量化后的绝对坐标出现 ±0.25 之类的零头（实测 -288.4995）。
        center = Point2D(
            x=quantize(center.x, geometry.coordinate_quantum),
            z=quantize(center.z, geometry.coordinate_quantum),
        )
        district = SpatialDistrict(
            district_id=stable_id("sd", domain.domain_id),
            name=domain.domain_id,
            cn_name=label,
            domain_id=domain.domain_id,
            description=f"{len(domain.nodes)} nodes · {domain.total_degree} internal relations",
            center=center,
            radius=round(district_radius, 3),
            accent=accent,
            signature=district_signature_for(
                domain, difficulty_kind=config.buildings.difficulty_kind
            ),
            order_index=order,
            bounds=Bounds2D(
                min_x=round(center.x - district_radius, 3),
                max_x=round(center.x + district_radius, 3),
                min_z=round(center.z - district_radius, 3),
                max_z=round(center.z + district_radius, 3),
            ),
            orphan_node_refs=list(plan.orphans.get(domain.domain_id, [])),
        )
        result.districts.append(district)

    # ---- 2. 建筑 ----
    for district, domain in zip(result.districts, domains):
        hub_refs = plan.hubs.get(domain.domain_id, [])
        hub_nodes = [plan.node(ref) for ref in hub_refs]
        hub_nodes = [n for n in hub_nodes if n is not None]
        if not hub_nodes:
            result.warnings.append(
                f"district {district.district_id} has no hub; it renders as an empty plot"
            )
            continue
        max_degree = max((plan.degrees.get(n.ref, 0) for n in hub_nodes), default=1) or 1
        positions = _slot_positions(district, count=len(hub_nodes), config=config)
        for index, (node, node_degree) in enumerate(
            zip(hub_nodes, [plan.degrees.get(n.ref, 0) for n in hub_nodes])
        ):
            importance = min(1.0, 0.3 + 0.7 * (node_degree / max_degree))
            kind = config.buildings.difficulty_kind.get(
                node.difficulty, "knowledge-tower"
            )
            width, depth, height = _building_size(
                kind=kind,
                importance=importance,
                difficulty=node.difficulty,
                district_id=district.district_id,
                node_ref=node.ref,
                seed=config.seed,
                config=config,
            )
            is_hero = index == 0
            if is_hero:
                height = round(height * geometry.hero_height_multiplier / 0.5) * 0.5
            building_id = stable_id("sb", district.district_id, node.ref)
            building = SpatialBuilding(
                building_id=building_id,
                district_id=district.district_id,
                name=node.display_name,
                kind=kind,
                trace=node.trace(),
                position=positions[index],
                rotation_y=0.0 if is_hero else round(
                    (math.atan2(
                        positions[index].z - district.center.z,
                        positions[index].x - district.center.x,
                    ) + math.pi / 2) % (2 * math.pi) - math.pi,
                    4,
                ),
                footprint=Footprint(width=width, depth=depth),
                height=height,
                variant=int(uniform(config.seed, building_id, "variant") * 1000),
                units=1,
                degree=node_degree,
                is_hub=True,
                asset=AssetReference(
                    asset_id=KIND_ASSET.get(kind, "bld.core"),
                    variant_params={
                        "floors": max(2, min(5, int(height // 24))),
                        "crown": "ring" if is_hero else "none",
                        "palette": "cold",
                    },
                ),
                description=node.definition[:2000],
            )
            district.buildings.append(building)
            result.object_index[node.ref] = building_id
            if is_hero:
                district.signature = kind

        collisions = _resolve_collisions(
            district.buildings,
            district_center=district.center,
            config=config,
        )
        result.warnings.extend(collisions)

        # ---- 3. 房间：本域的 member 节点分配进 hub 建筑 ----
        #
        # 默认（`plan.room_plan` 为空）是 M5.1 的**轮流分配**：第 i 个成员进第
        # `i % len(buildings)` 栋楼。
        #
        # M5.2 的 AI 若给了楼内组织（hub ref → 成员 refs），那几栋楼按给定顺序
        # 收人，其余成员仍按轮流转给「没有规划组的楼」。这样「AI 只规划了一部分
        # 建筑」不会让其余建筑的房间凭空消失，也不会因为某栋楼被 AI 规划了就把
        # 未规划成员全塞进它。
        member_refs = plan.members.get(domain.domain_id, [])
        member_nodes = [plan.node(ref) for ref in member_refs]
        member_nodes = [n for n in member_nodes if n is not None]
        if member_nodes:
            planned, unplanned = _split_by_room_plan(
                district=district, plan=plan, member_nodes=member_nodes
            )
            queues: dict[str, list[NodeView]] = {}
            for building in district.buildings:
                queues[building.building_id] = list(planned.get(building.building_id, []))
            targets = [
                b.building_id
                for b in district.buildings
                if not planned.get(b.building_id)
            ] or [b.building_id for b in district.buildings]
            for i, node in enumerate(unplanned):
                queues[targets[i % len(targets)]].append(node)

            per_building_cap = config.buildings.max_rooms_per_building
            for building in district.buildings:
                for node in queues.get(building.building_id, []):
                    if len(building.rooms) < per_building_cap:
                        room = _make_room(
                            building=building,
                            node=node,
                            index=len(building.rooms),
                            config=config,
                        )
                        building.rooms.append(room)
                        building.units += 1
                        building.anchor_count += len(room.anchors)
                        result.object_index[node.ref] = room.room_id
                    else:
                        # 满员：合并进同建筑内 room 数最少的那个，**不丢弃、不静默**。
                        target = min(
                            building.rooms,
                            key=lambda r: (len(r.merged_node_refs), r.room_id),
                        )
                        target.merged_node_refs.append(node.ref)
                        building.units += 1
                        result.object_index[node.ref] = target.room_id
                        result.warnings.append(
                            f"node {node.ref} merged into room {target.room_id}: "
                            f"building {building.building_id} reached max_rooms_per_building="
                            f"{per_building_cap}"
                        )
        if not district.buildings:
            result.warnings.append(f"district {district.district_id} produced no building")

    # ---- 4. 连接 ----
    result.connections = _build_connections(plan, result, config=config)

    # ---- 5. 总包围盒 ----
    xs: list[float] = []
    zs: list[float] = []
    for district in result.districts:
        xs.extend([district.bounds.min_x, district.bounds.max_x])
        zs.extend([district.bounds.min_z, district.bounds.max_z])
        for building in district.buildings:
            half_w = building.footprint.width / 2
            half_d = building.footprint.depth / 2
            xs.extend([building.position.x - half_w, building.position.x + half_w])
            zs.extend([building.position.z - half_d, building.position.z + half_d])
    if xs and zs:
        margin = geometry.coordinate_quantum * 4
        result.bounds = Bounds2D(
            min_x=round(min(xs) - margin, 3),
            max_x=round(max(xs) + margin, 3),
            min_z=round(min(zs) - margin, 3),
            max_z=round(max(zs) + margin, 3),
        )
    return result


def _build_connections(
    plan: SemanticPlan,
    layout: LayoutResult,
    *,
    config: WorldGenerationConfig,
) -> list[SpatialConnection]:
    """关系 → 连接（§4）。端点解析顺序：building → room → district。

    **未知端点的关系不静默丢弃**：它要么被 `normalize_relation` 挡掉（节点不在
    集合内），要么在这里因为「节点没有落位」被记 warning。两者都在 `warnings` 里。
    """
    connections: list[SpatialConnection] = []
    for rel in plan.relations:
        source_ref = layout.object_index.get(rel.source_ref)
        target_ref = layout.object_index.get(rel.target_ref)
        if not source_ref or not target_ref:
            layout.warnings.append(
                f"relation {rel.slug} dropped: endpoint {rel.source_ref}->{rel.target_ref} "
                "has no spatial object"
            )
            continue
        source_domain = plan.domain_of(rel.source_ref)
        target_domain = plan.domain_of(rel.target_ref)
        cross = source_domain != target_domain
        kind = connection_kind_for(rel.relation_type, cross_district=cross)
        width, flow = connection_geometry(kind)
        bend = round(
            pick(config.seed, rel.slug, "bend", lo=-32.0, hi=32.0), 3
        )
        connections.append(
            SpatialConnection(
                connection_id=stable_id("sc", rel.slug),
                relation_slug=rel.slug,
                relation_type=rel.relation_type,
                kind=kind,
                source=SpatialConnectionEndpoint(
                    kind=_endpoint_kind(source_ref), object_id=source_ref
                ),
                target=SpatialConnectionEndpoint(
                    kind=_endpoint_kind(target_ref), object_id=target_ref
                ),
                weight=rel.weight,
                evidence_status=evidence_status_of(
                    rel, propagate=config.propagate_evidence_status
                ),
                directed=rel.directed,
                width=width,
                flow=flow,
                bend=bend,
                cross_district=cross,
                reason=rel.reason[:1000],
            )
        )
    connections.sort(key=lambda c: c.connection_id)
    return connections


def _endpoint_kind(object_id: str) -> WorldObjectKind:
    """按 ID 前缀判定对象类型 —— 与 `stable_id` 的前缀约定一致。"""
    if object_id.startswith("sb-"):
        return WorldObjectKind.BUILDING
    if object_id.startswith("sr-"):
        return WorldObjectKind.ROOM
    if object_id.startswith("sd-"):
        return WorldObjectKind.DISTRICT
    return WorldObjectKind.ANCHOR


__all__ = [
    "KIND_ASSET",
    "KIND_ENVELOPE",
    "LayoutResult",
    "build_layout",
    "pick",
    "quantize",
    "uniform",
]
