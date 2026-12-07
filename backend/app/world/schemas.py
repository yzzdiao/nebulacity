"""M5.1 World Blueprint —— 知识图谱到 3D 空间世界的稳定数据契约。

**这一层解决什么问题**：M4 的产出是「知识」（节点、关系、证据、冲突），前端
消费的是「渲染」（`BuildingSpec[]` + `KnowledgeNode` Map）。中间缺一层能被版本化、
被 diff、被复现的**空间设计图**。没有它，每次改知识都只能靠前端随机数重排，
「这栋楼为什么在这里」永远答不上来。

三条不可动摇的约束（都来自 `M5.1.md`）：

1. **独立于 Three.js**（§6）。本文件不 import 任何 three / DTO 里不出现 Mesh /
   Vector3 / 材质。位置是 `[x, z]` 两个 float，朝向是一个弧度，几何是
   `footprint{width,depth} + height` —— 这些恰好是现有 `BuildingSpec` 已经在用的
   原语，但语义上属于「设计图」，Three.js 只是它的一种消费者。
2. **可复现**（§5）。同 `(graph_version_no, config_signature, schema_version)` 必须
   得出同一个 `checksum`。因此所有 ID 都是**语义派生**的（哈希），绝不含顺序号、
   时间戳、随机数。
3. **可反查**（§2）。每个空间对象都带 `graphNodeRef`（= M4.2 plan node id）或
   `graphNodeSlug`，`connections` 带原始 `relationSlug` + `relationType` +
   `weight` + `evidenceStatus`。任何一栋楼都能回答「我对应哪个知识节点、哪条关系」。

**为什么 ID 是哈希而不是序号**（§3 最后一条「节点合并后的空间 ID 稳定性」）：
序号型 ID 在增删一个节点时必然整体位移。语义哈希有三个性质：同语义 → 同 ID
（合并前后只要 canonical_name 与 domain 不变就不变）；不同语义 → 不同 ID；
父级变化不影响子级（子级只哈希自己的语义键 + 父 ID）。
"""
from __future__ import annotations

import hashlib
from enum import Enum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas._base import CamelModel

# ----------------------------------------------------------------- 版本常量

#: 蓝图结构版本。字段增删改必须 +1，旧蓝图读取时据此走兼容分支。
BLUEPRINT_SCHEMA_VERSION = "m5.1.0"
#: 生成配置版本。配置语义变化（如同一字段含义变了）+1，用于判断旧配置能否复现。
GENERATION_CONFIG_VERSION = "m5.1.0"
#: 资产清单版本。GLB 换绑时 +1，蓝图不变也能让前端知道要换资产。
ASSET_MANIFEST_VERSION = "m5.1.0"


# ----------------------------------------------------------------- 枚举

class WorldObjectKind(str, Enum):
    """空间对象四类。与 `world_objects.kind` 的 CHECK 一一对应。"""

    DISTRICT = "district"
    BUILDING = "building"
    ROOM = "room"
    ANCHOR = "anchor"


class SpatialUnit(str, Enum):
    """空间尺度：知识宇宙 → 城市 → 建筑 → 房间（§3 五层语义的前四层）。

    第五层「记忆线索 → 物品」由 `MemoryAnchor` 表达，不再是独立容器。
    """

    WORLD = "world"
    DISTRICT = "district"
    BUILDING = "building"
    ROOM = "room"


class ConnectionKind(str, Enum):
    """空间连接形态。**刻意不是一对一映射 relation_type**。

    一条 `prerequisite` 在跨区时是主干道、同区时是区内路（docs/03 §4.4），
    所以「关系类型 → 连接形态」是一次**查表**，不是恒等。这里枚举的是形态本身。
    """

    TRUNK_ROAD = "trunk_road"        # prerequisite，跨城区
    LOCAL_ROAD = "local_road"        # prerequisite，同城区
    HIERARCHY_LINK = "hierarchy_link"  # contains：父容器到子容器（垂直归属）
    DEPENDENCY_LINK = "dependency_link"  # depends_on：并列依赖，虚线
    SPAN_BRIDGE = "span_bridge"      # related_to：跨城区空中连廊
    IMPL_CONDUIT = "impl_conduit"    # implements：实现关系，管道形态
    CONTRAST_CHANNEL = "contrast_channel"  # contrasts_with：对照通道，双线对开
    ORPHAN_DOCK = "orphan_dock"      # 无父节点知识的接入坞（§3 明确要处理）


class LayoutStrategy(str, Enum):
    """确定性布局策略。M5.1 只实现 `SLOT_RING`，其余为 M5.2 预留枚举值。"""

    SLOT_RING = "slot_ring"          # 中心主楼 + 环形槽位（沿用现有静态城市观感）
    GRID = "grid"                     # 网格街区（节点多时更省空间）
    VORONOI = "voronoi"              # 不规则分区（docs/03 §4.2 的设计目标）
    MANUAL = "manual"                # 人工指定坐标


class BlueprintStatus(str, Enum):
    DRAFT = "draft"
    READY = "ready"
    STALE = "stale"          # 图谱已前进，本蓝图基于旧版本
    ARCHIVED = "archived"


class AnchorKind(str, Enum):
    """记忆物五种语义（docs/03 §4.5），M5.1 直接采用该分类。"""

    CORE_DEFINITION = "cube"   # 核心定义
    PITFALL = "shard"          # 易错点
    ANALOGY = "orb"            # 类比 / 直觉
    QUOTE = "tablet"           # 原文引文
    RELATION = "ring"          # 关联关系


# ----------------------------------------------------------------- 哈希 / 派生根

def _digest(*parts: str) -> str:
    """稳定摘要：与 `hash()` 无关（后者有 PYTHONHASHSEED 随机盐）。"""
    raw = "\x1f".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def stable_id(prefix: str, *parts: str) -> str:
    """`prefix-<12 hex>`：语义派生 ID。

    只取 12 位（48 bit）是刻意的：同世界内对象数上限约 10^4（§8），
    碰撞概率 ~ 10^4^2 / 2^49 ≈ 2e-7，与 UUID4 剩 122 bit 相比更省存储与带宽，
    而 12 位在日志里还能一眼对上。
    """
    return f"{prefix}-{_digest(*parts)[:12]}"


def config_signature(config: "WorldGenerationConfig") -> str:
    """配置内容哈希。同签名 = 同布局输入 = 应得同蓝图。

    **只哈希影响布局的字段**：`style_preset` 只打标签不改几何，`include_anchors`
    改变输出内容所以必须进签名，`propagate_evidence_status` 同理。
    """
    return _digest(
        config.layout_strategy.value,
        config.style_preset,
        str(config.seed),
        str(config.districts.max_districts),
        str(config.buildings.max_buildings_per_district),
        str(config.buildings.max_rooms_per_building),
        str(config.buildings.hub_degree_threshold),
        ",".join(f"{k}={v}" for k, v in sorted(config.buildings.difficulty_kind.items())),
        f"{config.geometry.platform_radius:.3f}",
        f"{config.geometry.district_ring_ratio:.3f}",
        f"{config.geometry.district_radius_ratio:.3f}",
        str(config.geometry.building_slot_count),
        f"{config.geometry.building_ring_min:.3f}",
        f"{config.geometry.building_ring_max:.3f}",
        f"{config.geometry.core_building_height:.3f}",
        f"{config.geometry.hero_height_multiplier:.3f}",
        f"{config.geometry.coordinate_quantum:.3f}",
        f"{config.geometry.min_spacing_factor:.3f}",
        "1" if config.buildings.group_by_domain else "0",
        "1" if config.buildings.promote_hubs else "0",
        "1" if config.include_anchors else "0",
        "1" if config.propagate_evidence_status else "0",
        ",".join(config.districts.palette),
    )[:32]


# ----------------------------------------------------------------- 资产引用

class AssetReference(CamelModel):
    """视觉资产引用。**只存引用与参数，不存 GLB 内容**（§6）。

    `assetId` 指向 `asset-manifest.json` 里的条目；`variantParams` 是 docs/03 §4.3
    的 `BuildingParams`（floors / crown / glass_ratio / emissive_strips / roof_type /
    wings / palette），前端 Adapter 拿它去开关 GLB 内预置子节点。
    """

    asset_id: str = Field(min_length=1, max_length=64, description="如 bld.block / artifact.orb")
    manifest_version: str = Field(default=ASSET_MANIFEST_VERSION, max_length=16)
    variant_params: dict[str, Any] = Field(
        default_factory=dict,
        description="GLB 内变体开关参数；语义由 assetId 决定，蓝图不解释其内容",
    )
    scale: float = Field(default=1.0, gt=0.0, le=8.0)


# ----------------------------------------------------------------- 生成配置

class DistrictGenerationConfig(CamelModel):
    max_districts: int = Field(default=8, ge=1, le=24)
    min_buildings_per_district: int = Field(default=1, ge=0, le=200)
    #: 域色板（docs/03 §4.6 八色），按 `hash(domain) % len(palette)` 分配。
    palette: list[str] = Field(
        default_factory=lambda: [
            "#34e0c8", "#8f6bff", "#4a6fd0", "#ffb84d",
            "#5ee39a", "#ff6b7a", "#7f93b8", "#c084fc",
        ],
        max_length=24,
    )

    @field_validator("palette")
    @classmethod
    def _check_palette(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("palette must not be empty")
        for item in value:
            if not item.startswith("#") or len(item) not in (4, 7):
                raise ValueError(f"palette entry {item!r} is not a #RGB / #RRGGBB color")
        return value


class BuildingGenerationConfig(CamelModel):
    max_buildings_per_district: int = Field(default=12, ge=1, le=64)
    max_rooms_per_building: int = Field(default=16, ge=1, le=64)
    #: 按 `metadata.domain_id` 分组（§3「知识领域 → 城区」）。
    group_by_domain: bool = True
    #: 度数高的节点升级为建筑（而不是塞进别人的房间）——「主题 → 建筑」的判定。
    promote_hubs: bool = True
    #: 入度 + 出度达到该值即视为「主题」。默认 3：一条前置 + 一条后继 + 一条相关。
    hub_degree_threshold: int = Field(default=3, ge=1, le=64)
    #: 难度 → 建筑 archetype 的映射（§3 要求用 difficulty）。
    difficulty_kind: dict[str, str] = Field(
        default_factory=lambda: {
            "foundation": "residential-tower",
            "intermediate": "research-building",
            "advanced": "knowledge-tower",
        },
    )


class GeometryConfig(CamelModel):
    """空间几何常数。这些是**约束**，不是建议值 —— 布局器必须遵守。"""

    platform_radius: float = Field(default=300.0, gt=0.0, le=4000.0)
    district_ring_ratio: float = Field(
        default=0.68, gt=0.0, le=2.0, description="城区中心距 = platform_radius * 该比例 / sqrt(2)"
    )
    district_radius_ratio: float = Field(default=0.26, gt=0.0, le=1.0)
    building_slot_count: int = Field(default=8, ge=1, le=32)
    building_ring_min: float = Field(default=0.56, gt=0.0, le=2.0, description="槽位环带内半径占城区半径比例")
    building_ring_max: float = Field(default=1.02, gt=0.0, le=2.0)
    core_building_height: float = Field(default=236.0, gt=0.0, le=4000.0)
    hero_height_multiplier: float = Field(default=1.34, ge=1.0, le=4.0)
    #: 坐标量化步长：0.5u 网格，避免浮点抖动（docs/03 §1.2）。
    coordinate_quantum: float = Field(default=0.5, gt=0.0, le=10.0)
    #: 建筑最小间距（中心距下限系数 × (w1+w2)/2 ），防穿模。
    min_spacing_factor: float = Field(default=1.15, ge=1.0, le=4.0)


class WorldGenerationConfig(CamelModel):
    """一次生成的完整输入。同 config 必须复现同蓝图（§5）。

    `seed` 只影响**确定性伪随机**的视觉细节（variant / 尺寸抖动），不影响分组与
    层级 —— 换 seed 应得到「同一座城市的不同细节」，而不是另一座城市。
    """

    layout_strategy: LayoutStrategy = LayoutStrategy.SLOT_RING
    #: 风格预设名。M5.1 只用于打标签与选择调色，不改变几何算法。
    style_preset: str = Field(default="nebula-noir", max_length=64)
    seed: int = Field(default=1337, ge=0, le=2**31 - 1)
    districts: DistrictGenerationConfig = Field(default_factory=DistrictGenerationConfig)
    buildings: BuildingGenerationConfig = Field(default_factory=BuildingGenerationConfig)
    geometry: GeometryConfig = Field(default_factory=GeometryConfig)
    #: 是否生成记忆物（docs/03 §4.5）。关掉后 anchor 层为空但结构不变。
    include_anchors: bool = True
    #: 是否把 evidence_status 透传到连接上（M4.5 的规则算值，不是模型自报）。
    propagate_evidence_status: bool = True

    @field_validator("layout_strategy")
    @classmethod
    def _reject_unimplemented_layout(cls, value: LayoutStrategy) -> LayoutStrategy:
        """只接受已实现的布局策略。

        `GRID` / `VORONOI` / `MANUAL` 是给 M5.2 预留的枚举值，`build_layout()` 目前
        没有任何分支会读它们 —— 静默按 `SLOT_RING` 生成是最糟的结果：调用方以为
        自己拿到了网格街区，实际是环形城市，且 checksum 完全正常。宁可 422。
        """
        if value is not LayoutStrategy.SLOT_RING:
            raise ValueError(
                f"layoutStrategy={value.value} is not implemented yet; "
                f"only {LayoutStrategy.SLOT_RING.value} is supported in {BLUEPRINT_SCHEMA_VERSION}"
            )
        return value

    @property
    def signature(self) -> str:
        return config_signature(self)


# ----------------------------------------------------------------- 空间对象

class Point2D(CamelModel):
    """平面坐标 (x, z)，单位 u（1u ≈ 1m），与现有 `BuildingSpec.position` 同序。"""

    x: float
    z: float

    def as_tuple(self) -> tuple[float, float]:
        return (self.x, self.z)


class Bounds2D(CamelModel):
    min_x: float
    max_x: float
    min_z: float
    max_z: float

    @property
    def width(self) -> float:
        return self.max_x - self.min_x

    @property
    def depth(self) -> float:
        return self.max_z - self.min_z

    @property
    def center(self) -> Point2D:
        return Point2D(x=(self.min_x + self.max_x) / 2, z=(self.min_z + self.max_z) / 2)


class Footprint(CamelModel):
    width: float = Field(gt=0.0, le=2000.0)
    depth: float = Field(gt=0.0, le=2000.0)


class TraceRef(CamelModel):
    """一条空间对象 → 知识侧的引用。**M5.1 的反查能力全靠它**。

    `graph_node_slug` 与 `source_ref` 二者至少一个：前者是 M4.4 正式表
    `graph_nodes.slug`（commit 后才有），后者是 M4.2 的 plan node id（build 阶段
    就有）。M5.1 允许只用后者生成蓝图（不要求先 commit），但一旦 commit 过，
    生成器会把两者都填上。
    """

    source_ref: str = Field(default="", max_length=128, description="M4.2 plan node id")
    graph_node_slug: str = Field(default="", max_length=128, description="M4.4 graph_nodes.slug")
    canonical_name: str = Field(default="", max_length=256)
    domain_id: str = Field(default="", max_length=64)
    category: str = Field(default="", max_length=32)
    difficulty: str = Field(default="", max_length=32)

    @model_validator(mode="after")
    def _at_least_one_ref(self) -> "TraceRef":
        if not self.source_ref and not self.graph_node_slug:
            raise ValueError("TraceRef requires source_ref or graph_node_slug")
        return self


class MemoryAnchor(CamelModel):
    """记忆线索 → 房间中的物品（§3 第五层语义）。

    位置是**相对房间中心**的极坐标（角度 + 半径 + 高度），不是绝对坐标：
    房间会随建筑缩放，相对坐标才能在缩放后仍落在房间里。
    """

    anchor_id: str = Field(min_length=1, max_length=96)
    kind: AnchorKind
    #: 该物品锚定的知识节点（一个房间可有多条线索指向不同节点）。
    trace: TraceRef
    angle: float = Field(ge=0.0, le=6.2832, description="弧度，房间局部坐标")
    radius: float = Field(gt=0.0, le=100.0)
    height: float = Field(ge=0.0, le=100.0)
    label: str = Field(default="", max_length=256)
    #: 关联到哪条关系（`ring` 类通常有；其余可空）。
    relation_slug: str = Field(default="", max_length=160)
    asset: AssetReference = Field(default_factory=lambda: AssetReference(asset_id="artifact.cube"))


class SpatialRoom(CamelModel):
    """知识概念 → 房间（§3 第四层语义）。一个建筑内多个房间。"""

    room_id: str = Field(min_length=1, max_length=96)
    building_id: str = Field(min_length=1, max_length=96)
    name: str = Field(min_length=1, max_length=256)
    #: 房间在建筑内的垂直层位（0 = 底层），M5.1 不要求精确楼层几何。
    level: int = Field(default=0, ge=0, le=200)
    trace: TraceRef
    #: 房间内侧半径（u）。docs/03 §5 设计值 6u，但现有 InteriorScene 用 17u
    #: 作为知识点环半径 —— 蓝图存半径，Adapter 决定怎么用。
    radius: float = Field(default=6.0, gt=0.0, le=200.0)
    height: float = Field(default=4.0, gt=0.0, le=200.0)
    anchors: list[MemoryAnchor] = Field(default_factory=list, max_length=64)
    #: 该房间聚合了哪些「非主题」知识点（一个主题含大量概念时，概念=房间内锚点）。
    merged_node_refs: list[str] = Field(default_factory=list, max_length=256)

    @model_validator(mode="after")
    def _anchors_belong(self) -> "SpatialRoom":
        for anchor in self.anchors:
            if not anchor.anchor_id.startswith("ma-"):
                raise ValueError(f"anchor id {anchor.anchor_id!r} must start with 'ma-'")
        return self


class SpatialBuilding(CamelModel):
    """知识主题 → 建筑（§3 第三层语义）。

    关键点：**不是每个知识节点都变成建筑**。只有「主题」（hub：度数 ≥ 阈值，
    或是其 domain 下唯一节点）才升级成建筑；其余节点作为 `rooms` 里的概念出现。
    这条规则写在 `mapping.py`，结果体现在 `is_hub` 与 `merged_node_refs`。
    """

    building_id: str = Field(min_length=1, max_length=96)
    district_id: str = Field(min_length=1, max_length=96)
    name: str = Field(min_length=1, max_length=256)
    kind: str = Field(
        default="knowledge-tower",
        max_length=32,
        description="与前端 BuildingKind 同名；蓝图不 import 前端类型，用 str 承载",
    )
    trace: TraceRef
    position: Point2D
    rotation_y: float = Field(default=0.0, ge=-7.0, le=7.0)
    footprint: Footprint
    height: float = Field(gt=0.0, le=4000.0)
    #: 程序化变体种子（确定性，来自 seed + stable_id）。
    variant: int = Field(default=0, ge=0, le=100000)
    #: 该建筑承载的知识节点数（= 直属节点 + 合并进房间的概念）。
    units: int = Field(default=0, ge=0, le=10000)
    #: 度数（入度 + 出度），布局用它定 importance（docs/03 §4.3）。
    degree: int = Field(default=0, ge=0, le=10000)
    is_hub: bool = Field(default=True)
    rooms: list[SpatialRoom] = Field(default_factory=list, max_length=64)
    #: 直接挂在建筑上（没进房间）的节点引用 —— 只有 `merged_node_refs` 为空时才可能。
    merged_node_refs: list[str] = Field(default_factory=list, max_length=256)
    asset: AssetReference = Field(default_factory=lambda: AssetReference(asset_id="bld.core"))
    description: str = Field(default="", max_length=2000)
    #: 所属记忆物的数量（供前端 LOD 预算估算）。
    anchor_count: int = Field(default=0, ge=0, le=1000)

    @model_validator(mode="after")
    def _ids_consistent(self) -> "SpatialBuilding":
        if not self.building_id.startswith("sb-"):
            raise ValueError(f"building id {self.building_id!r} must start with 'sb-'")
        for room in self.rooms:
            if room.building_id != self.building_id:
                raise ValueError(
                    f"room {room.room_id} claims building {room.building_id}, expected {self.building_id}"
                )
        return self


class SpatialDistrict(CamelModel):
    """知识领域 → 城区（§3 第二层语义）。

    `center` / `radius` / `accent` / `signature` 四个字段与前端 `DistrictMeta`
    **逐字对应**，Adapter 可以零成本转换。
    """

    district_id: str = Field(min_length=1, max_length=96)
    name: str = Field(min_length=1, max_length=128)
    cn_name: str = Field(default="", max_length=128)
    #: 该城区对应的知识域（`metadata.domain_id`），空表示兜底区。
    domain_id: str = Field(default="", max_length=64)
    description: str = Field(default="", max_length=2000)
    center: Point2D
    radius: float = Field(gt=0.0, le=4000.0)
    accent: str = Field(default="#7C8CFF", max_length=16)
    #: 该区主建筑类型，与前端 `DistrictMeta.signature` 同名。
    signature: str = Field(default="knowledge-tower", max_length=32)
    order_index: int = Field(default=0, ge=0, le=255)
    bounds: Bounds2D
    buildings: list[SpatialBuilding] = Field(default_factory=list, max_length=64)
    #: 直接挂区级的知识节点（无法归到任何建筑时，作为「区级广场」）。
    orphan_node_refs: list[str] = Field(default_factory=list, max_length=256)

    @model_validator(mode="after")
    def _ids_consistent(self) -> "SpatialDistrict":
        if not self.district_id.startswith("sd-"):
            raise ValueError(f"district id {self.district_id!r} must start with 'sd-'")
        for building in self.buildings:
            if building.district_id != self.district_id:
                raise ValueError(
                    f"building {building.building_id} claims district {building.district_id}, "
                    f"expected {self.district_id}"
                )
        return self


class SpatialConnectionEndpoint(CamelModel):
    """连接端点：既可以是 district / building，也可以是 room（层级归属需要）。"""

    kind: WorldObjectKind
    object_id: str = Field(min_length=1, max_length=96)


class SpatialConnection(CamelModel):
    """知识关系 → 空间连接（§4）。

    **必须保留原始 relation ID 与 type**：`relation_slug` / `relation_type` 是
    `graph_relations` 的原值，`kind` 是空间形态。两者的映射由 `mapping.py` 的
    查表决定 —— 跨区 prerequisite 与同区 prerequisite 得到不同的 `kind`，所以
    一个 `relation_type` 可以对应多个 `kind`，这是设计意图不是缺陷。
    """

    connection_id: str = Field(min_length=1, max_length=96)
    relation_slug: str = Field(min_length=1, max_length=160, description="graph_relations.slug 原值")
    relation_type: str = Field(min_length=1, max_length=32, description="六值原值，不翻译")
    kind: ConnectionKind
    source: SpatialConnectionEndpoint
    target: SpatialConnectionEndpoint
    weight: float = Field(default=0.5, ge=0.0, le=1.0, description="graph_relations.weight 原值")
    evidence_status: str = Field(
        default="unsupported", max_length=24, description="规则算出的四值，不是模型自报"
    )
    #: 有方向的连接才有；无向连接（related_to）为空字符串。
    directed: bool = Field(default=True)
    #: 渲染提示：宽度（u）、是否画流动光带（docs/03 §4.4）。
    width: float = Field(default=0.6, gt=0.0, le=100.0)
    flow: bool = Field(default=False)
    #: 曲线控制点的侧向偏移（u），0 = 直线。确定性算出的绕行量，避免连接重叠。
    bend: float = Field(default=0.0, ge=-200.0, le=200.0)
    #: 是否跨城区（决定道路等级）。
    cross_district: bool = Field(default=False)
    reason: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _ids_consistent(self) -> "SpatialConnection":
        if not self.connection_id.startswith("sc-"):
            raise ValueError(f"connection id {self.connection_id!r} must start with 'sc-'")
        if self.source.object_id == self.target.object_id:
            raise ValueError(f"connection {self.connection_id} is a self loop")
        if not self.directed:
            self.weight = min(self.weight, 1.0)
        return self


# ----------------------------------------------------------------- 元数据

class WorldGenerationMetadata(CamelModel):
    """生成过程的可审计记录。

    与 `GenerationTrace`（M4.4 的 LLM 调用轨迹）不同：这里记的是**确定性布局**
    的输入与代价。`semantic_plan_ref` 指向 AI 产出的分组建议（M5.2 才有内容），
    留空表示本次完全按规则分组。
    """

    generator: str = Field(default="nebula-world-generator", max_length=64)
    generator_version: str = Field(default=BLUEPRINT_SCHEMA_VERSION, max_length=16)
    layout_strategy: LayoutStrategy = LayoutStrategy.SLOT_RING
    config_signature: str = Field(default="", max_length=64)
    seed: int = 0
    #: 确定性哈希，同输入必同值。
    checksum: str = Field(default="", max_length=64)
    #: AI 语义规划产物引用（M5.2）。空 = 未使用 AI 建议，全规则。
    semantic_plan_ref: str = Field(default="", max_length=160)
    #: 统计
    node_count: int = 0
    relation_count: int = 0
    district_count: int = 0
    building_count: int = 0
    room_count: int = 0
    anchor_count: int = 0
    connection_count: int = 0
    orphan_count: int = 0
    merged_node_count: int = 0
    #: 耗时（毫秒），仅用于观测，不参与 checksum。
    elapsed_ms: float = Field(default=0.0, ge=0.0)
    warnings: list[str] = Field(default_factory=list, max_length=256)


# ----------------------------------------------------------------- 蓝图本体

class WorldBlueprint(CamelModel):
    """**M5.1 的核心产物**：一份可版本化、可复现、可反查的空间设计图。

    字段顺序刻意与 `M5.1.md` §2 的「至少需要」列表一致，便于逐条核对。
    """

    # --- §2 必需字段 ---
    world_id: str = Field(min_length=1, max_length=96)
    graph_id: str = Field(min_length=1, max_length=128)
    graph_version: int = Field(ge=0, description="= graph_versions.version_no；0 表示用未提交的草稿")
    schema_version: str = Field(default=BLUEPRINT_SCHEMA_VERSION, max_length=16)
    generation_config: WorldGenerationConfig = Field(default_factory=WorldGenerationConfig)
    districts: list[SpatialDistrict] = Field(default_factory=list, max_length=24)
    connections: list[SpatialConnection] = Field(default_factory=list, max_length=4000)
    generation_metadata: WorldGenerationMetadata = Field(default_factory=WorldGenerationMetadata)

    # --- §7 版本配套 ---
    blueprint_version: int = Field(default=1, ge=1)
    config_version: str = Field(default=GENERATION_CONFIG_VERSION, max_length=16)
    asset_version: str = Field(default=ASSET_MANIFEST_VERSION, max_length=16)
    status: BlueprintStatus = BlueprintStatus.READY

    # --- 反查索引（§2「必须支持反向追溯」）---
    #: 节点引用 → 所在 building_id / room_id。生成时算好，查询 O(1)。
    trace_index: dict[str, str] = Field(
        default_factory=dict,
        description="source_ref 或 graph_node_slug → 承载它的空间对象 ID",
    )

    # --- 空间预算（§8「领域模型不能阻碍扩展」）---
    #: 视锥剔除用的总包围盒；分区加载按 district 的 bounds 判定。
    bounds: Bounds2D = Field(default_factory=lambda: Bounds2D(min_x=-300.0, max_x=300.0, min_z=-300.0, max_z=300.0))

    @model_validator(mode="after")
    def _district_ids_unique(self) -> "WorldBlueprint":
        seen: set[str] = set()
        for district in self.districts:
            if district.district_id in seen:
                raise ValueError(f"duplicate district id {district.district_id}")
            seen.add(district.district_id)
        building_ids: set[str] = set()
        room_ids: set[str] = set()
        for district in self.districts:
            for building in district.buildings:
                if building.building_id in building_ids:
                    raise ValueError(f"duplicate building id {building.building_id}")
                building_ids.add(building.building_id)
                for room in building.rooms:
                    if room.room_id in room_ids:
                        raise ValueError(f"duplicate room id {room.room_id}")
                    room_ids.add(room.room_id)
        connection_ids: set[str] = set()
        for connection in self.connections:
            if connection.connection_id in connection_ids:
                raise ValueError(f"duplicate connection id {connection.connection_id}")
            connection_ids.add(connection.connection_id)
        return self

    # --- 派生视图（不做存储，只读计算）---

    def iter_buildings(self):
        for district in self.districts:
            for building in district.buildings:
                yield district, building

    def iter_rooms(self):
        for _district, building in self.iter_buildings():
            for room in building.rooms:
                yield building, room

    def iter_anchors(self):
        for _building, room in self.iter_rooms():
            for anchor in room.anchors:
                yield room, anchor

    def find_building(self, building_id: str) -> SpatialBuilding | None:
        for _district, building in self.iter_buildings():
            if building.building_id == building_id:
                return building
        return None

    def compute_checksum(self) -> str:
        """内容哈希：**排除 volatile 字段**（耗时、时间戳），只哈希结构。

        为什么不用 `model_dump_json()` 直接哈希：字段顺序会随 Pydantic 版本变化，
        而 checksum 是跨版本复现的判据 —— 用显式排序的规范化串才稳。
        """
        parts: list[str] = [
            self.schema_version,
            self.world_id,
            self.graph_id,
            str(self.graph_version),
            self.generation_config.signature,
        ]
        for district in self.districts:
            parts.append(
                f"D|{district.district_id}|{district.domain_id}|"
                f"{district.center.x:.3f}|{district.center.z:.3f}|{district.radius:.3f}|"
                f"{district.accent}|{district.order_index}"
            )
            for building in district.buildings:
                parts.append(
                    f"B|{building.building_id}|{district.district_id}|{building.kind}|"
                    f"{building.position.x:.3f}|{building.position.z:.3f}|"
                    f"{building.rotation_y:.4f}|{building.footprint.width:.2f}|"
                    f"{building.footprint.depth:.2f}|{building.height:.3f}|{building.variant}"
                )
                for room in building.rooms:
                    parts.append(
                        f"R|{room.room_id}|{building.building_id}|{room.level}|"
                        f"{room.radius:.3f}|{room.height:.3f}|{','.join(sorted(room.merged_node_refs))}"
                    )
                    for anchor in room.anchors:
                        parts.append(
                            f"A|{anchor.anchor_id}|{room.room_id}|{anchor.kind.value}|"
                            f"{anchor.angle:.4f}|{anchor.radius:.3f}|{anchor.height:.3f}"
                        )
        for connection in self.connections:
            parts.append(
                f"C|{connection.connection_id}|{connection.relation_slug}|"
                f"{connection.relation_type}|{connection.kind.value}|"
                f"{connection.source.object_id}|{connection.target.object_id}|"
                f"{connection.weight:.4f}|{connection.evidence_status}"
            )
        return hashlib.sha256("\n".join(sorted(parts)).encode("utf-8")).hexdigest()


# ----------------------------------------------------------------- 请求 / 响应

class GenerateBlueprintRequest(CamelModel):
    """生成请求。`graph_version=0` 表示「用当前最新已提交版本」，服务端解析后回填。"""

    graph_id: str = Field(min_length=1, max_length=128)
    graph_version: int = Field(default=0, ge=0)
    world_id: str = Field(default="", max_length=96, description="留空则按 (owner, graph_id, config) 派生")
    config: WorldGenerationConfig = Field(default_factory=WorldGenerationConfig)
    #: 只重建指定 district（§7「局部重建」）。空 = 全量。
    rebuild_districts: list[str] = Field(default_factory=list, max_length=24)
    #: 是否复用上一版本的 stable ID（默认 true；false 用于强制换风格重新分布）。
    reuse_stable_ids: bool = True


class BlueprintSummary(CamelModel):
    """列表项摘要。计数取自 `generation_metadata`，不重复扫描蓝图本体。"""

    world_id: str
    blueprint_version: int
    graph_id: str
    graph_version: int
    schema_version: str
    status: BlueprintStatus
    checksum: str
    district_count: int
    building_count: int
    room_count: int
    anchor_count: int
    connection_count: int
    stale_reason: str = ""
    created_at: str


class BlueprintDetail(CamelModel):
    """单版本详情：蓝图本体 + 生成元数据 + 与上一版的差异。"""

    world_id: str
    blueprint_version: int
    graph_id: str
    graph_version: int
    schema_version: str
    status: BlueprintStatus
    checksum: str
    stale_reason: str = ""
    created_at: str
    blueprint: WorldBlueprint
    generation_metadata: WorldGenerationMetadata
    #: 与上一版相比的对象级差异（新增 / 移除 / 移动 / 形状变化 / 复用率）。
    diff: dict[str, Any] = Field(default_factory=dict)


class WorldSummary(CamelModel):
    world_id: str
    graph_id: str
    name: str
    description: str = ""
    status: str
    generation_config: dict[str, Any] = Field(default_factory=dict)
    current_blueprint_version: int
    latest_graph_version_no: int
    created_at: str
    updated_at: str


class WorldObjectSummary(CamelModel):
    """对象索引的一行。

    为什么要有显式模型而不是裸 `dict`：FastAPI 的 `response_model` 对裸 `dict`
    无法推导字段 schema，运行期直接 500（不是启动期报错）。前端也要按字段名取，
    裸 dict 等于把契约藏在代码里。
    """

    stable_id: str
    kind: WorldObjectKind
    parent_stable_id: str = ""
    graph_node_ref: str = ""
    graph_node_id: str | None = None
    first_version: int
    last_version: int
    #: 非 null 表示该对象在某次重建中消失，但行保留可追溯（§7 节点删除）。
    removed_in_version: int | None = None
    position: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)


class GenerateBlueprintResponse(CamelModel):
    world: WorldSummary
    blueprint: BlueprintSummary
    detail: BlueprintDetail
    #: 与上一版蓝图的差异（与 `detail.diff` 同值，顶层放一份便于前端不取 detail）。
    diff: dict[str, Any] = Field(default_factory=dict)
    #: world 是已存在被复用（true）还是本次新建（false）。
    reused_world: bool = False


# ----------------------------------------------------------------- 导出

__all__ = [
    "ASSET_MANIFEST_VERSION",
    "BLUEPRINT_SCHEMA_VERSION",
    "GENERATION_CONFIG_VERSION",
    "AnchorKind",
    "AssetReference",
    "BlueprintDetail",
    "BlueprintStatus",
    "BlueprintSummary",
    "Bounds2D",
    "BuildingGenerationConfig",
    "ConnectionKind",
    "DistrictGenerationConfig",
    "Footprint",
    "GenerateBlueprintRequest",
    "GenerateBlueprintResponse",
    "GeometryConfig",
    "LayoutStrategy",
    "MemoryAnchor",
    "Point2D",
    "SpatialBuilding",
    "SpatialConnection",
    "SpatialConnectionEndpoint",
    "SpatialDistrict",
    "SpatialRoom",
    "SpatialUnit",
    "TraceRef",
    "WorldBlueprint",
    "WorldGenerationConfig",
    "WorldGenerationMetadata",
    "WorldObjectKind",
    "WorldObjectSummary",
    "WorldSummary",
    "config_signature",
    "stable_id",
]
