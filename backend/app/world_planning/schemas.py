"""M5.2 World Generation Planner 的数据契约（§3 / §4 / §6）。

**这一层与 M5.1 的关系**：M5.1 定的是「可渲染的事实」（坐标、尺寸、连通），本模块
定的是「可审的意图」（谁和谁一组、这栋楼叫什么、为什么这么分）。两者不合并 ——
把意图和几何塞进一个模型，审核就变成审核坐标，而坐标是机器算的，没有审核价值。

**三条边界**（§6 / §9）

1. 这里没有 Three.js 类型。坐标只有 `Point2D{x,z}` 与标量 `height`，转换在前端 Adapter
   （`apps/web/src/data/blueprintAdapter.ts` 已有）。
2. 这里没有 Mesh 参数。`building_type` 是 M5.1 `KIND_ENVELOPE` 的五类之一，具体几何由
   `app/world/layout.py` 派生。
3. 这里的 ID 全部是**语义哈希**：同一个（图谱版本 + 配置 + 规划决策）永远得到同一批 ID。
   因为 `district_id` / `building_id` 与 M5.1 `build_layout` 用同一套 `stable_id` 语义键
   派生，规划阶段的 ID 与最终蓝图的 ID 逐字相同 —— 这是「规划可追溯到空间对象」的实现
   方式，而不是靠一张映射表。
"""
from __future__ import annotations

import hashlib
from enum import Enum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas._base import CamelModel
from app.world.schemas import (
    ConnectionKind,
    TraceRef,
    WorldGenerationConfig,
    stable_id,
)

#: 规划契约版本。**任何字段增删或语义变化都要改它**，因为已持久化的草稿是按旧
#: 版本写的，读取时必须能判断「这份草稿还能不能按现在的规则重算」。
PLANNING_SCHEMA_VERSION = "m5.2.0"
PROMPT_VERSION = "m5.2.v1"

#: 五种建筑形态，与 `app/world/layout.py:KIND_ENVELOPE` 的键逐字一致。
BUILDING_TYPES = (
    "knowledge-tower",
    "research-building",
    "data-center",
    "residential-tower",
    "energy-core",
)

#: 六种知识关系（M4.4 `GraphRelationType`），§4.5 要求全部覆盖。
PLANNING_RELATION_TYPES = (
    "prerequisite",
    "contains",
    "depends_on",
    "related_to",
    "implements",
    "contrasts_with",
)


class PlanningDraftStatus(str, Enum):
    """草稿状态机（§4.7）。

    `generating` 是唯一非终态之外的「进行中」；`pending_review` 之后才可以确认。
    `failed` 表示生成失败，可重新生成（新 revision），不是终态 —— 但**已失败
    的草稿不允许被确认**，这条在 service 层拒绝。
    """

    GENERATING = "generating"
    PENDING_REVIEW = "pending_review"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    FAILED = "failed"


#: 不能再改的终态。`failed` 不在内（可重新生成），但也不能确认。
TERMINAL_STATUSES = frozenset({PlanningDraftStatus.CONFIRMED, PlanningDraftStatus.REJECTED})

#: 允许确认的状态。
CONFIRMABLE_STATUSES = frozenset({PlanningDraftStatus.PENDING_REVIEW})


class PlanningSource(str, Enum):
    """一个规划对象的来源。§5「AI 与 Python 分工」在数据层的落点。

    审计时按这个字段就能回答「这条是我的规则算出来的，还是模型建议的」。
    """

    RULE = "rule"
    AI = "ai"
    USER = "user"


class PlanningObjectKind(str, Enum):
    """可被 PATCH 修改的规划对象类型（§4.7「修改」）。"""

    CLUSTER = "cluster"
    DISTRICT = "district"
    BUILDING = "building"


class ClusterGranularity(str, Enum):
    """用户聚类偏好的粗粒度旋钮（§4.2「支持用户聚类偏好」）。

    刻意只给三档而不是「期望组数」：用户说「分 7 组」是猜测，说「细一点」是偏好。
    真正的组数由图谱结构决定，不由数字决定。
    """

    COARSE = "coarse"
    BALANCED = "balanced"
    FINE = "fine"


# ----------------------------------------------------------------- 规划对象


class PlanningCluster(CamelModel):
    """一簇语义相近的知识节点（§4.2）。

    `cluster_id` 由成员集合的语义摘要派生 —— **不含序号**。所以同一批节点在任何
    生成顺序下都得到同一个 ID，重跑不会让「同一个概念簇」换号。
    """

    cluster_id: str = Field(min_length=4, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    theme: str = Field(default="", max_length=200)
    semantic_purpose: str = Field(default="", max_length=400)
    node_refs: list[str] = Field(min_length=1)
    source: PlanningSource = PlanningSource.RULE
    rationale: str = Field(default="", max_length=400)

    @field_validator("cluster_id")
    @classmethod
    def _prefix(cls, value: str) -> str:
        if not value.startswith("pc-"):
            raise ValueError(f"cluster_id must start with 'pc-', got {value!r}")
        return value

    @field_validator("node_refs")
    @classmethod
    def _unique_refs(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for ref in value:
            cleaned = ref.strip()
            if not cleaned:
                continue
            if cleaned in seen:
                raise ValueError(f"duplicate node_ref {cleaned!r} inside one cluster")
            seen.add(cleaned)
            out.append(cleaned)
        if not out:
            raise ValueError("cluster must contain at least one node")
        return out


class RoomGroupPlan(CamelModel):
    """建筑内部的一组概念（§4.4「building internal knowledge organization」）。

    这是**建议**而不是最终房间：`build_layout` 仍按 `max_rooms_per_building` 切分，
    超出上限的节点会合并进已有房间并写 warning（M5.1 已有行为，不丢弃）。这一层
    只表达「这几条概念应该待在同一层楼」，不表达「这一条就是一个房间」。
    """

    name: str = Field(min_length=1, max_length=120)
    node_refs: list[str] = Field(default_factory=list)
    purpose: str = Field(default="", max_length=300)


class BuildingPlan(CamelModel):
    """一栋规划建筑（§4.4）。**一个知识节点不等于一栋建筑**。

    `hub_ref` 是这栋楼的主节点（M5.1 里建筑由 hub 节点生成，`SpatialBuilding.trace`
    指向它）。`node_refs` 是**除 hub 之外**在楼内组织成房间的节点 —— 把 hub 也放进
    `node_refs` 会让它在自己的楼里再变成一个房间，几何上是对的、语义上是错的。
    """

    building_id: str = Field(min_length=4, max_length=64)
    district_id: str = Field(min_length=4, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    building_theme: str = Field(default="", max_length=200)
    building_type: str = Field(default="knowledge-tower")
    semantic_purpose: str = Field(default="", max_length=400)
    hub_ref: str = Field(min_length=1, max_length=128)
    node_refs: list[str] = Field(default_factory=list)
    room_groups: list[RoomGroupPlan] = Field(default_factory=list)
    source_refs: list[TraceRef] = Field(default_factory=list)
    source: PlanningSource = PlanningSource.RULE

    @field_validator("building_id")
    @classmethod
    def _prefix(cls, value: str) -> str:
        if not value.startswith("sb-"):
            raise ValueError(f"building_id must start with 'sb-', got {value!r}")
        return value

    @field_validator("district_id")
    @classmethod
    def _district_prefix(cls, value: str) -> str:
        if not value.startswith("sd-"):
            raise ValueError(f"district_id must start with 'sd-', got {value!r}")
        return value

    @field_validator("building_type")
    @classmethod
    def _known_type(cls, value: str) -> str:
        if value not in BUILDING_TYPES:
            raise ValueError(
                f"unknown building_type {value!r}; allowed: {', '.join(BUILDING_TYPES)}"
            )
        return value

    @field_validator("node_refs")
    @classmethod
    def _no_hub_duplicate(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for ref in value:
            cleaned = ref.strip()
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            out.append(cleaned)
        return out

    @model_validator(mode="after")
    def _hub_not_in_rooms(self) -> "BuildingPlan":
        if self.hub_ref in self.node_refs:
            raise ValueError(
                f"hub_ref {self.hub_ref!r} must not also appear in node_refs; the hub is "
                "the building itself, not a room inside it"
            )
        return self

    @property
    def all_refs(self) -> list[str]:
        """这栋楼负责的全部节点（hub + 房间内）。用于覆盖率统计。"""
        return [self.hub_ref, *self.node_refs]


class DistrictPlan(CamelModel):
    """一个规划城区（§4.3）。**不许所有城区强制同构**：

    `theme` / `semantic_purpose` / `building_count` 都由内容决定，不是「每个区固定
    N 栋楼」。`district_id` 与 M5.1 `build_layout` 用同一 `stable_id("sd", domain_key)`
    派生，因此规划 ID 就是最终空间 ID。
    """

    district_id: str = Field(min_length=4, max_length=64)
    domain_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    theme: str = Field(default="", max_length=200)
    semantic_purpose: str = Field(default="", max_length=400)
    cluster_ids: list[str] = Field(min_length=1)
    node_refs: list[str] = Field(default_factory=list)
    source_refs: list[TraceRef] = Field(default_factory=list)
    source: PlanningSource = PlanningSource.RULE

    @field_validator("district_id")
    @classmethod
    def _prefix(cls, value: str) -> str:
        if not value.startswith("sd-"):
            raise ValueError(f"district_id must start with 'sd-', got {value!r}")
        return value

    @model_validator(mode="after")
    def _id_matches_domain_key(self) -> "DistrictPlan":
        """**ID 与语义键必须是同一个哈希**。

        这条校验存在的理由：`district_id` 是给消费者用的稳定键，`domain_key` 是给
        `DomainView` 用的语义键。两者若不一致，规划阶段的 `district_id` 就与
        `build_layout` 产出的 `SpatialDistrict.district_id` 对不上，追溯链当场断掉。
        """
        expected = stable_id("sd", self.domain_key)
        if self.district_id != expected:
            raise ValueError(
                f"district_id must be stable_id('sd', domain_key): expected {expected}, "
                f"got {self.district_id}"
            )
        return self


class SpatialRelationPlan(CamelModel):
    """一条知识关系 → 空间连接的**规划记录**（§4.5）。

    注意这里记的是 `kind`（空间形态），但它**不是让 AI 选的**：`kind` 由
    `app/world/mapping.py:_CONNECTION_TABLE` 按 `relation_type × 是否跨区` 查表得出。
    本模型只是把查表结果**提前落在草稿里**，好让审核者看到「这条 prerequisite 会变成
    跨区主干道」，并且在确认时与 `build_layout` 的实际产物逐条比对（`validator`
    的 `RELATION_MISMATCH` 校验）。

    `source_object_id` / `target_object_id` 在装配蓝图后回填：规划阶段只知道节点，
    装配后才知道它落在那栋楼/那个房间。
    """

    relation_slug: str = Field(min_length=1, max_length=160)
    relation_type: str
    source_ref: str = Field(min_length=1, max_length=128)
    target_ref: str = Field(min_length=1, max_length=128)
    kind: ConnectionKind
    cross_district: bool = False
    directed: bool = True
    weight: float = Field(default=0.5, ge=0.0, le=1.0)
    evidence_status: str = Field(default="unsupported", max_length=32)
    reason: str = Field(default="", max_length=1000)
    source_object_id: str = ""
    target_object_id: str = ""
    source: PlanningSource = PlanningSource.RULE

    @field_validator("relation_type")
    @classmethod
    def _known_relation(cls, value: str) -> str:
        if value not in PLANNING_RELATION_TYPES:
            raise ValueError(
                f"unknown relation_type {value!r}; allowed: "
                f"{', '.join(PLANNING_RELATION_TYPES)}"
            )
        return value

    @model_validator(mode="after")
    def _no_self_loop(self) -> "SpatialRelationPlan":
        if self.source_ref == self.target_ref:
            raise ValueError("a spatial relation cannot connect a node to itself")
        return self


class PlanningDraftContent(CamelModel):
    """一份完整规划草稿的内容（§3 输出）。四个列表就是 §4.2–§4.5 四个模块的产物。"""

    clusters: list[PlanningCluster] = Field(default_factory=list)
    districts: list[DistrictPlan] = Field(default_factory=list)
    buildings: list[BuildingPlan] = Field(default_factory=list)
    spatial_relations: list[SpatialRelationPlan] = Field(default_factory=list)

    def cluster_ids(self) -> set[str]:
        return {c.cluster_id for c in self.clusters}

    def district_ids(self) -> set[str]:
        return {d.district_id for d in self.districts}

    def building_ids(self) -> set[str]:
        return {b.building_id for b in self.buildings}

    def planned_node_refs(self) -> dict[str, int]:
        """node_ref → 被分配的**次数**。>1 就是重复归属（§4.2 禁止）。

        只统计 buildings（建筑的 `node_refs` 与 `hub_ref` 是「节点落在哪」的唯一
        权威）。districts 的 `node_refs` 是从 cluster 派生的冗余视图，不参与计数 ——
        否则同一节点会因为「在区里」和「在楼里」被数两次，把正常情况报成重复。
        """
        counts: dict[str, int] = {}
        for building in self.buildings:
            for ref in building.all_refs:
                counts[ref] = counts.get(ref, 0) + 1
        return counts

    def object_counts(self) -> dict[str, int]:
        return {
            "clusters": len(self.clusters),
            "districts": len(self.districts),
            "buildings": len(self.buildings),
            "rooms": sum(len(b.room_groups) for b in self.buildings),
            "spatialRelations": len(self.spatial_relations),
        }


# ----------------------------------------------------------------- 校验报告


class PlanningIssue(CamelModel):
    """一条校验问题。`code` 是稳定字符串，前端按它做分支，不靠解析 message。"""

    code: str
    message: str
    ref: str = ""
    detail: dict[str, Any] = Field(default_factory=dict)


class ValidationReport(CamelModel):
    """§4.6 要求的字段一个不少。**由 Python 算，模型无权声明自己有效。**"""

    valid: bool = False
    errors: list[PlanningIssue] = Field(default_factory=list)
    warnings: list[PlanningIssue] = Field(default_factory=list)
    #: 覆盖率 = 已规划节点 / 基线节点。1.0 表示无遗漏。
    coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    duplicate_assignments: list[str] = Field(default_factory=list)
    missing_nodes: list[str] = Field(default_factory=list)
    invalid_relations: list[str] = Field(default_factory=list)
    checked_at: str = ""

    @model_validator(mode="after")
    def _valid_means_clean(self) -> "ValidationReport":
        """`valid` 不许与内容矛盾。这条防止调用方手填 `valid=True` 却带着错误。"""
        if self.valid and (self.errors or self.missing_nodes or self.duplicate_assignments):
            raise ValueError(
                "valid=True contradicts the report: errors/missing_nodes/"
                "duplicate_assignments must be empty when valid"
            )
        return self


# ----------------------------------------------------------------- 生成元数据


class PlanningStageTrace(CamelModel):
    """单阶段调用轨迹。字段与 M4.2 `StageTrace` 同构，便于复用前端展示逻辑。"""

    stage: str
    ok: bool
    latency_ms: int = 0
    retry_count: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    prompt_chars: int = 0
    error_code: str | None = None
    error_message: str | None = None
    #: 该阶段被采纳的建议条数（聚类数 / 城区数 / 建筑数）。修复前/后的对比靠它。
    accepted: int = 0
    #: 该阶段被 Python 修复或丢弃的建议条数。
    repaired: int = 0


class PlanningGenerationMetadata(CamelModel):
    """§5「记录模型 / Provider / Prompt Version / 耗时 / Token」。"""

    prompt_version: str = PROMPT_VERSION
    planner_version: str = PLANNING_SCHEMA_VERSION
    provider: str = ""
    model: str = ""
    stages: list[PlanningStageTrace] = Field(default_factory=list)
    total_latency_ms: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    stage_count: int = 0
    retry_count: int = 0
    #: **真实 AI 参与过吗**。Mock 跑通的草稿这里是 False —— §8「不许把 Mock 伪装成
    #: 真实 AI 生成」的落地字段。前端/审计必须先看它再看内容。
    ai_participated: bool = False
    #: 没有 AI 参与的原因（`graph_too_small` / `provider_unavailable` / `ai_disabled`）。
    fallback_reason: str = ""
    node_count: int = 0
    cluster_count: int = 0
    district_count: int = 0
    building_count: int = 0
    room_count: int = 0
    relation_count: int = 0
    #: 配置签名，用于判断「这份草稿是按哪套配置生成的」。
    config_signature: str = ""


# ----------------------------------------------------------------- 模型输出 Schema
#
# 三个 AI 阶段各有一个窄 Schema。**刻意不让模型直接吐 PlanningDraftContent**：
# 那样 schema 有 20 多个必填字段，模型一次要同时正确决定聚类、城区、建筑、房间、
# 连接，任一字段错整份作废（`AISchemaValidationError`）。拆成三个阶段，每段只错
# 一小块，而且每段的错误都能按 §4.2/§4.3/§4.4 的规则就地修复。


class ClusterSuggestion(CamelModel):
    name: str = Field(min_length=1, max_length=120)
    theme: str = Field(default="", max_length=200)
    semantic_purpose: str = Field(default="", max_length=400)
    node_refs: list[str] = Field(min_length=1)
    rationale: str = Field(default="", max_length=400)


class ClusterOutput(CamelModel):
    clusters: list[ClusterSuggestion] = Field(min_length=1)


class DistrictSuggestion(CamelModel):
    name: str = Field(min_length=1, max_length=120)
    theme: str = Field(default="", max_length=200)
    semantic_purpose: str = Field(default="", max_length=400)
    description: str = Field(default="", max_length=1000)
    cluster_ids: list[str] = Field(min_length=1)


class DistrictOutput(CamelModel):
    districts: list[DistrictSuggestion] = Field(min_length=1)


class BuildingSuggestion(CamelModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    building_theme: str = Field(default="", max_length=200)
    semantic_purpose: str = Field(default="", max_length=400)
    hub_ref: str = Field(min_length=1, max_length=128)
    node_refs: list[str] = Field(default_factory=list)
    room_names: list[str] = Field(default_factory=list)


class DistrictBuildings(CamelModel):
    district_id: str = Field(min_length=1, max_length=64)
    buildings: list[BuildingSuggestion] = Field(min_length=1)


class BuildingOutput(CamelModel):
    districts: list[DistrictBuildings] = Field(min_length=1)


# ----------------------------------------------------------------- 请求 / 响应


class UserPlanningPreferences(CamelModel):
    """§3 的「optional user preferences」。**刻意都是软偏好**：

    没有「必须分成 N 个区」这种硬旋钮，因为图谱结构不支持时硬分组只能靠编造。
    `excluded_node_refs` 是唯一的硬排除（用户明确说「这些内容先不进城」）。
    """

    cluster_granularity: ClusterGranularity = ClusterGranularity.BALANCED
    district_count_hint: int | None = Field(default=None, ge=1, le=8)
    preferred_district_names: list[str] = Field(default_factory=list)
    excluded_node_refs: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=1000)


class GeneratePlanningRequest(CamelModel):
    graph_id: str = Field(min_length=1, max_length=128)
    #: 0 = 取该图谱最新已提交版本。**不接受草稿 ID**（M4.5 §7 硬约束）。
    graph_version: int = Field(default=0, ge=0)
    #: 留空则按（owner, graph_id, 配置签名）派生一个稳定 world_id。
    world_id: str = Field(default="", max_length=96)
    generation_config: WorldGenerationConfig = Field(default_factory=WorldGenerationConfig)
    preferences: UserPlanningPreferences | None = None
    #: 非空则复用该草稿作为增量基线（§4.7「重新生成」），stable ID 尽量保持。
    baseline_draft_id: str = Field(default="", max_length=96)
    #: 关掉 AI，只用确定性规则生成（CI 与离线场景）。默认开启。
    use_ai: bool = True


class PlanningPatch(CamelModel):
    """§4.7「修改」的最小操作单元。只允许改**人可读**字段与归组，不允许改 ID。"""

    target: PlanningObjectKind
    object_id: str = Field(min_length=1, max_length=64)
    name: str | None = Field(default=None, max_length=120)
    theme: str | None = Field(default=None, max_length=200)
    semantic_purpose: str | None = Field(default=None, max_length=400)
    node_refs: list[str] | None = None


class UpdatePlanningDraftRequest(CamelModel):
    expected_revision: int = Field(ge=1)
    patches: list[PlanningPatch] = Field(default_factory=list)
    note: str = Field(default="", max_length=500)


class ConfirmPlanningRequest(CamelModel):
    expected_revision: int = Field(ge=1)
    #: 审核者。与 M4.4 `CommitRequest.actor` 同义。
    actor: str = Field(default="", max_length=64)
    #: 确认时是否立即写出 `world_blueprints` 正式版本。默认是 —— 不写出的话
    #: 「确认」只是个状态位，M5.3 还得再调一次接口。
    materialize: bool = True


class RejectPlanningRequest(CamelModel):
    expected_revision: int = Field(ge=1)
    reason: str = Field(default="", max_length=500)
    actor: str = Field(default="", max_length=64)


class PlanningDraftSummary(CamelModel):
    draft_id: str
    owner: str = ""
    graph_id: str
    graph_version: int
    world_id: str
    status: PlanningDraftStatus
    revision: int
    schema_version: str = PLANNING_SCHEMA_VERSION
    prompt_version: str = PROMPT_VERSION
    valid: bool = False
    coverage: float = 0.0
    ai_participated: bool = False
    node_count: int = 0
    district_count: int = 0
    building_count: int = 0
    committed_blueprint_version: int | None = None
    created_at: str = ""
    updated_at: str = ""


class PlanningDraftDetail(CamelModel):
    """§6「查询」的完整形状。含内容、校验报告、元数据与蓝图对照。"""

    draft_id: str
    owner: str = ""
    graph_id: str
    graph_version: int
    world_id: str
    status: PlanningDraftStatus
    revision: int
    schema_version: str = PLANNING_SCHEMA_VERSION
    content: PlanningDraftContent
    validation: ValidationReport
    metadata: PlanningGenerationMetadata
    #: 草稿的 `content` 与基线版本比对的摘要（`added`/`removed`/`kept`/`changed`）。
    changes: dict[str, Any] = Field(default_factory=dict)
    committed_blueprint_version: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: str = ""
    updated_at: str = ""


class GeneratePlanningResponse(CamelModel):
    draft: PlanningDraftDetail
    validation: ValidationReport
    #: 与基线草稿的复用情况：`reusedDraft` / `reusedObjects`（stableId 复用率）。
    reused_draft: bool = False
    reused_objects: float = 0.0


class ConfirmPlanningResponse(CamelModel):
    draft: PlanningDraftSummary
    #: `materialize=false` 时为 None。
    blueprint: dict[str, Any] | None = None
    blueprint_version: int | None = None
    already_confirmed: bool = False


class PlanningStatusResponse(CamelModel):
    draft_id: str
    status: PlanningDraftStatus
    revision: int
    valid: bool
    coverage: float
    #: 生成 → 审核 → 确认的进度百分比，前端用来画进度条。
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    next_actions: list[str] = Field(default_factory=list)


def cluster_id_for(node_refs: list[str]) -> str:
    """簇 ID = 成员集合的语义摘要。**与顺序无关**（先排序再去重）。

    不含序号的理由：同一个概念簇无论在哪次生成里被算出来，都该叫同一个名字。
    否则「重跑一次」会让所有簇 ID 变化，审核意见与前端缓存全部失效。
    """
    unique = sorted({ref.strip() for ref in node_refs if ref and ref.strip()})
    payload = "\x1f".join(unique)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"pc-{digest[:12]}"


__all__ = [
    "BUILDING_TYPES",
    "CONFIRMABLE_STATUSES",
    "PLANNING_RELATION_TYPES",
    "PLANNING_SCHEMA_VERSION",
    "PROMPT_VERSION",
    "TERMINAL_STATUSES",
    "BuildingOutput",
    "BuildingPlan",
    "BuildingSuggestion",
    "ClusterGranularity",
    "ClusterOutput",
    "ClusterSuggestion",
    "ConfirmPlanningRequest",
    "ConfirmPlanningResponse",
    "DistrictBuildings",
    "DistrictOutput",
    "DistrictPlan",
    "DistrictSuggestion",
    "GeneratePlanningRequest",
    "GeneratePlanningResponse",
    "PlanningCluster",
    "PlanningDraftContent",
    "PlanningDraftDetail",
    "PlanningDraftStatus",
    "PlanningDraftSummary",
    "PlanningGenerationMetadata",
    "PlanningIssue",
    "PlanningObjectKind",
    "PlanningPatch",
    "PlanningSource",
    "PlanningStageTrace",
    "PlanningStatusResponse",
    "RejectPlanningRequest",
    "RoomGroupPlan",
    "SpatialRelationPlan",
    "UpdatePlanningDraftRequest",
    "UserPlanningPreferences",
    "ValidationReport",
    "cluster_id_for",
]
