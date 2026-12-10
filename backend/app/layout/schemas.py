"""M5.3 Spatial Layout Result —— 布局引擎的唯一对外契约。

**这层解决什么**：M5.1 `WorldBlueprint` 是「世界长什么样」的设计图，M5.2
`PlanningDraftContent` 是「城市该有什么」的可审核意图。M5.3 要把后者变成
「建筑到底放在哪、路怎么走、有没有撞」的**确定性空间结果**——它既不是蓝图
（不含 room/anchor/资产），也不是渲染结构（不含 Mesh），是 M5.4 的唯一输入。

四条硬约束（来自 M5.3.md §一/§三/§八）：
1. **独立于 Three.js**：坐标是 `{x,y,z}` float，朝向是弧度，尺寸是标量；
   不 import three，不出现 Mesh / Vector3 / 材质。
2. **语义与物理分离**：`SpatialConnection` 保留知识关系 ID，`PhysicalRoute`
   是道路几何，两者靠 `sourceRelationId` 关联，不允许把关系直接画直线。
3. **确定性可复现**：`seed + algorithmVersion + inputFingerprint` 相同 → 逐字节相同；
   所有稳定 ID 语义派生（`sha256[:12]`），不含序号/时间/坐标。
4. **质量是可审计的**：八项指标 + 问题明细，不是一个裸 `success=True`。
"""
from __future__ import annotations

import hashlib
from enum import Enum
from typing import Any

from pydantic import Field, field_validator, model_validator

from app.schemas._base import CamelModel

# ----------------------------------------------------------------- 版本常量

#: 布局结果结构版本。字段增删改 +1，旧结果读取据此走兼容分支。
LAYOUT_SCHEMA_VERSION = "m5.3.0"
#: 算法版本。任何影响坐标/路由计算的规则变化 +1，是复现性的必要组成。
ALGORITHM_VERSION = "m5.3.v1"

# ----------------------------------------------------------------- 枚举


class DistrictPattern(str, Enum):
    """城区布局形态。默认 CORE_RING（中心核心 + 环形知识城区）。

    `CORE_RING` 与 `RING` 的坐标算法相同（都沿环均分），区别是语义：CORE_RING
    明确表示「0 号域占中心、其余域环列」，是 M5.3.md §三 Module B 的默认值。
    """

    CORE_RING = "core_ring"
    CIRCULAR = "circular"
    RING = "ring"
    GRID = "grid"
    RADIAL = "radial"
    ORGANIC = "organic"
    CUSTOM = "custom"


class PlacementStatus(str, Enum):
    PLACED = "placed"
    """正常放置。"""
    CLAMPED = "clamped"
    """被约束收紧（越界拉回 / 尺寸裁剪），仍可用。"""
    FALLBACK = "fallback"
    """极端输入下走了兜底槽位，需人工关注。"""
    REJECTED = "rejected"
    """无法放置，不进最终结果。"""


class RouteKind(str, Enum):
    """物理道路形态。由语义关系类型 + 同区/跨区查表决定，不由 LLM 选。"""

    TRUNK_ROAD = "trunk_road"
    LOCAL_ROAD = "local_road"
    HIERARCHY_LINK = "hierarchy_link"
    DEPENDENCY_LINK = "dependency_link"
    SPAN_BRIDGE = "span_bridge"
    IMPL_CONDUIT = "impl_conduit"
    CONTRAST_CHANNEL = "contrast_channel"
    ORPHAN_DOCK = "orphan_dock"


class CollisionKind(str, Enum):
    AABB = "aabb"
    OBB = "obb"
    BOUNDARY = "boundary"
    ROAD_BUILDING = "road_building"
    MIN_SPACING = "min_spacing"


# ----------------------------------------------------------------- 坐标契约


class CoordinateContract(CamelModel):
    """§三 Module A：统一坐标契约。与 M5.1 `Point2D{x,z}` 完全兼容。

    - 地面是 XZ 平面，Y 是高度（`ground_height` 是地面 Y）；
    - `building_anchor` 是建筑中心的水平坐标，`origin` 是占地包围盒的南-西角；
    - 所有输出坐标都是 `quantum` 的整数倍（M5.1 实测 0.5u），量化在写入前完成；
    - `unit` 固定 1u≈1m，不改 M5.1 的尺度约定。
    """

    axis_up: str = "y"
    ground_plane: str = "xz"
    unit: str = "1u = 1m"
    ground_height: float = 0.0
    quantum: float = Field(default=0.5, gt=0)
    building_anchor: str = "center"
    bounds_min: float = -300.0
    bounds_max: float = 300.0

    @field_validator("axis_up", "ground_plane", "building_anchor")
    @classmethod
    def _nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("coordinate contract string fields must not be empty")
        return value


class AlgorithmConfig(CamelModel):
    """M5.3 生成配置。签名参与 input fingerprint，决定复现性。"""

    algorithm_version: str = ALGORITHM_VERSION
    district_pattern: DistrictPattern = DistrictPattern.CORE_RING
    seed: int = 1337
    quantum: float = Field(default=0.5, gt=0)
    ground_height: float = 0.0
    """地面高度（Y）。下游 district/building/road 统一从这里取，避免各自假设。"""
    platform_radius: float = 300.0
    core_radius_ratio: float = Field(default=0.22, ge=0.05, le=0.8)
    district_ring_ratio: float = Field(default=0.68, ge=0.1, le=1.0)
    district_radius_ratio: float = Field(default=0.26, ge=0.05, le=0.9)
    min_spacing_factor: float = Field(default=1.15, ge=1.0, le=4.0)
    road_width_trunk: float = Field(default=1.6, gt=0)
    road_width_local: float = Field(default=1.2, gt=0)
    max_collision_iterations: int = Field(default=8, ge=1, le=100)
    spatial_index_threshold: int = Field(default=64, ge=8)
    """超过该建筑数启用 Uniform Grid / R-tree；小规模用 O(n²) 足够。"""

    @property
    def signature(self) -> str:
        parts = [
            self.algorithm_version,
            self.district_pattern.value,
            str(self.seed),
            f"{self.quantum:.4f}",
            f"{self.ground_height:.4f}",
            f"{self.platform_radius:.2f}",
            f"{self.core_radius_ratio:.4f}",
            f"{self.district_ring_ratio:.4f}",
            f"{self.district_radius_ratio:.4f}",
            f"{self.min_spacing_factor:.4f}",
            f"{self.road_width_trunk:.3f}",
            f"{self.road_width_local:.3f}",
            str(self.max_collision_iterations),
            str(self.spatial_index_threshold),
        ]
        return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:32]


# ----------------------------------------------------------------- 几何原语


class Point3D(CamelModel):
    x: float
    y: float
    z: float

    def as_tuple(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)


class Bounds3D(CamelModel):
    min_x: float
    max_x: float
    min_y: float
    max_y: float
    min_z: float
    max_z: float

    @property
    def width(self) -> float:
        return self.max_x - self.min_x

    @property
    def depth(self) -> float:
        return self.max_z - self.min_z

    @property
    def height(self) -> float:
        return self.max_y - self.min_y


class Footprint3D(CamelModel):
    width: float
    depth: float
    height: float

    @field_validator("width", "depth", "height")
    @classmethod
    def _positive(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("footprint dimensions must be positive")
        return value


# ----------------------------------------------------------------- 布局对象


class DistrictLayout(CamelModel):
    """§三 Module B 输出。稳定 ID 与 M5.1 `SpatialDistrict.district_id` 同源。"""

    district_id: str
    domain_id: str
    name: str
    center: Point3D
    radius: float
    bounds: Bounds3D
    pattern: DistrictPattern
    order_index: int
    importance: float = Field(default=0.5, ge=0, le=1)

    @field_validator("district_id")
    @classmethod
    def _prefix(cls, value: str) -> str:
        if not value.startswith("sd-"):
            raise ValueError("district_id must start with 'sd-'")
        return value


class BuildingPlacement(CamelModel):
    """§三 Module C 输出。不含 room/anchor（那是 M5.1 蓝图的事）。"""

    building_id: str
    district_id: str
    source_node_ref: str
    building_type: str
    position: Point3D
    rotation_y: float = 0.0
    scale: float = 1.0
    footprint: Footprint3D
    bounds: Bounds3D
    status: PlacementStatus = PlacementStatus.PLACED
    importance: float = Field(default=0.5, ge=0, le=1)

    @field_validator("building_id")
    @classmethod
    def _prefix(cls, value: str) -> str:
        if not value.startswith("sb-"):
            raise ValueError("building_id must start with 'sb-'")
        return value

    @field_validator("district_id")
    @classmethod
    def _district_prefix(cls, value: str) -> str:
        if not value.startswith("sd-"):
            raise ValueError("district_id must start with 'sd-'")
        return value


class PhysicalRoute(CamelModel):
    """§三 Module E：物理道路。**与语义连接分离**，靠 `source_relation_id` 追溯。

    `points` 是折线路径（A* / 曲线采样的结果），第一个点接 source、最后一个点接
    target；`waypoint_ids` 记录绕行的障碍对象，便于审计「为什么绕」。
    """

    route_id: str
    source_relation_id: str
    source_object_id: str
    target_object_id: str
    relation_type: str
    kind: RouteKind
    points: list[Point3D] = Field(min_length=2)
    width: float = Field(default=1.0, gt=0)
    directed: bool = False
    cross_district: bool = False
    detour_of: list[str] = Field(default_factory=list)
    evidence_status: str = "unspecified"

    @field_validator("route_id")
    @classmethod
    def _prefix(cls, value: str) -> str:
        if not value.startswith("sr-"):
            raise ValueError("route_id must start with 'sr-'")
        return value

    @model_validator(mode="after")
    def _no_self_route(self) -> "PhysicalRoute":
        if self.source_object_id == self.target_object_id:
            raise ValueError("physical route must not be a self-loop")
        return self


class CollisionIssue(CamelModel):
    kind: CollisionKind
    object_id: str
    other_id: str | None = None
    detail: str = ""
    resolved: bool = False


class CollisionReport(CamelModel):
    """§三 Module D：碰撞检测与解算结果。禁止只返回 success。"""

    checked_pairs: int = 0
    issues: list[CollisionIssue] = Field(default_factory=list)
    resolved_count: int = 0
    unresolved_count: int = 0
    index_used: str = "brute_force"
    converged: bool = True

    @property
    def collision_rate(self) -> float:
        if self.checked_pairs == 0:
            return 0.0
        return round(self.unresolved_count / self.checked_pairs, 6)


class QualityReport(CamelModel):
    """§三 Module F：八项质量指标 + 问题明细，不是一个裸布尔。"""

    collision_rate: float = 0.0
    district_balance: float = 0.0
    building_spacing: float = 0.0
    accessibility: float = 0.0
    road_length: float = 0.0
    isolated_buildings: int = 0
    space_occupancy: float = 0.0
    boundary_violations: int = 0
    issues: list[str] = Field(default_factory=list)

    @field_validator(
        "collision_rate",
        "district_balance",
        "building_spacing",
        "accessibility",
        "space_occupancy",
    )
    @classmethod
    def _unit_interval(cls, value: float) -> float:
        if not 0.0 <= value <= 1.0:
            raise ValueError("quality ratios must be within [0,1]")
        return value


class LayoutMetadata(CamelModel):
    """§三 Module G：确定性/版本/追溯元信息。"""

    seed: int
    algorithm_version: str
    layout_version: int = Field(default=1, ge=1)
    input_fingerprint: str
    config_signature: str
    schema_version: str = LAYOUT_SCHEMA_VERSION
    stable_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    elapsed_ms: float = 0.0

    @field_validator("input_fingerprint", "config_signature")
    @classmethod
    def _nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("fingerprint / signature must not be empty")
        return value


class SpatialLayoutResult(CamelModel):
    """M5.3 最终输出。M5.4 的唯一输入契约。"""

    layout_id: str
    world_id: str
    graph_id: str
    graph_version: int
    districts: list[DistrictLayout] = Field(default_factory=list)
    buildings: list[BuildingPlacement] = Field(default_factory=list)
    routes: list[PhysicalRoute] = Field(default_factory=list)
    collisions: CollisionReport = Field(default_factory=CollisionReport)
    quality: QualityReport = Field(default_factory=QualityReport)
    metadata: LayoutMetadata
    coordinate: CoordinateContract = Field(default_factory=CoordinateContract)
    trace_index: dict[str, str] = Field(default_factory=dict)
    """source node ref → building_id，供 M5.4 反查知识节点。"""

    @field_validator("layout_id")
    @classmethod
    def _prefix(cls, value: str) -> str:
        if not value.startswith("lay-"):
            raise ValueError("layout_id must start with 'lay-'")
        return value

    @field_validator("trace_index")
    @classmethod
    def _refs(cls, value: dict[str, str]) -> dict[str, str]:
        for ref, building in value.items():
            if not building.startswith("sb-"):
                raise ValueError(f"trace_index[{ref}] must point to an sb- building id")
        return value

    def compute_checksum(self) -> str:
        """确定性校验和。排除 elapsed_ms / warnings（运行期噪声不入哈希）。"""
        parts: list[str] = [
            self.layout_id,
            self.world_id,
            self.graph_id,
            str(self.graph_version),
            self.metadata.input_fingerprint,
            self.metadata.config_signature,
            self.metadata.algorithm_version,
            str(self.metadata.layout_version),
        ]
        for d in sorted(self.districts, key=lambda x: x.district_id):
            parts.append(
                f"D|{d.district_id}|{d.domain_id}|{d.center.x:.3f}|{d.center.z:.3f}|{d.radius:.3f}"
            )
        for b in sorted(self.buildings, key=lambda x: x.building_id):
            parts.append(
                f"B|{b.building_id}|{b.district_id}|{b.position.x:.3f}|{b.position.z:.3f}"
                f"|{b.rotation_y:.4f}|{b.footprint.width:.3f}|{b.footprint.height:.3f}"
            )
        for r in sorted(self.routes, key=lambda x: x.route_id):
            path = ",".join(f"{p.x:.3f},{p.z:.3f}" for p in r.points)
            parts.append(f"R|{r.route_id}|{r.kind.value}|{r.source_relation_id}|{path}")
        return hashlib.sha256("\x1f".join(sorted(parts)).encode("utf-8")).hexdigest()


# ----------------------------------------------------------------- 工具函数


def stable_id(prefix: str, *parts: object) -> str:
    """语义派生稳定 ID。与 M5.1/M5.2 的 `stable_id` 同一算法，跨模块一致。"""
    digest = hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode("utf-8")
    ).hexdigest()
    return f"{prefix}-{digest[:12]}"


def input_fingerprint(*parts: object) -> str:
    """输入指纹：参与复现判定的所有上游语义串。"""
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode("utf-8")
    ).hexdigest()


__all__ = [
    "ALGORITHM_VERSION",
    "LAYOUT_SCHEMA_VERSION",
    "AlgorithmConfig",
    "Bounds3D",
    "BuildingPlacement",
    "CollisionIssue",
    "CollisionKind",
    "CollisionReport",
    "CoordinateContract",
    "DistrictLayout",
    "DistrictPattern",
    "Footprint3D",
    "LayoutMetadata",
    "PhysicalRoute",
    "PlacementStatus",
    "Point3D",
    "QualityReport",
    "RouteKind",
    "SpatialLayoutResult",
    "input_fingerprint",
    "stable_id",
]
