"""M5.5 对外 DTO。全部继承 `CamelModel`，camelCase 出站。

`LayoutDetail.layout` 是 M5.3 的 `SpatialLayoutResult`，前端已经按 camelCase 消费，
本模块不重定义它，只引用 `node_ref` / `building_id` / `room` 这类身份字段。
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator

from app.learning.schemas import (
    LEARNING_SCHEMA_VERSION,
    QUESTION_TYPES,
    LearningStatus,
    QuestionType,
)
from app.schemas._base import CamelModel

# ---------------------------------------------------------------- 空间单元


SpaceUnitType = Literal["district", "building", "room"]
"""空间学习单元的三层。与 M5.3 的 district/building 对齐，`room` 由 M5.2
`room_groups` 派生（M5.3 不产出房间层，见 `learning/space.py` 模块 docstring）。"""


class SpaceUnit(CamelModel):
    """一个可点击的学习单元。**这是空间与学习的唯一桥接结构。**"""

    unit_id: str = Field(description="稳定 ID，前端点击时带回")
    unit_type: SpaceUnitType
    node_ref: str = Field(
        description="主学习节点的语义 slug —— 进度表的键，也是点击后默认打开的面板"
    )
    node_refs: list[str] = Field(
        default_factory=list,
        description="该单元包含的全部节点；`node_ref` 恒为其中的确定性首选（字典序最小）",
    )
    label: str
    district_id: str | None = None
    building_id: str | None = None
    room_name: str | None = None
    #: 三层里所属父单元，用于面板面包屑。
    parent_unit_id: str | None = None
    importance: float = 0.5
    #: 该单元是否绑定到真实知识节点。`false` 时前端只显示建筑信息、不给学习入口。
    learnable: bool = True


class SpaceMapResponse(CamelModel):
    """`GET /learning/space`：整城的单元树 + 每单元的进度快照（无进度则空）。"""

    layout_id: str
    world_id: str
    schema_version: str = LEARNING_SCHEMA_VERSION
    units: list[SpaceUnit]
    progress: dict[str, "ProgressDTO"] = Field(
        default_factory=dict, description="nodeRef → 进度，只含有记录的节点"
    )
    stats: "LearningStatsDTO"


# ---------------------------------------------------------------- 进度


class ProgressDTO(CamelModel):
    """单节点学习进度。九项指标 + 派生准确率。"""

    owner: str
    node_ref: str
    learning_status: LearningStatus
    mastery_score: float
    mastery_level: int
    confidence_level: float
    attempt_count: int
    correct_count: int
    incorrect_count: int
    correct_streak: int
    review_count: int
    on_time_reviews: int
    accuracy: float
    learning_duration_ms: int
    importance: float
    interval_days: int
    ease: float
    last_reviewed_at: str | None = None
    next_review_at: str | None = None
    mastery_reasons: list[str] = Field(default_factory=list)
    review_reasons: list[str] = Field(default_factory=list)
    mastery_algorithm: str = ""
    scheduler_version: str = ""
    updated_at: str = ""


class ProgressListResponse(CamelModel):
    items: list[ProgressDTO]
    total: int
    #: 是否只返回了到期的条目（`?due=true` 时）。
    due_only: bool = False


class LearningStatsDTO(CamelModel):
    """仪表盘用的聚合数字。全部由进度表算，不读 attempt 明细。"""

    total_nodes: int = 0
    not_started: int = 0
    learning: int = 0
    mastered: int = 0
    due_today: int = 0
    overdue: int = 0
    average_mastery: float = 0.0
    average_confidence: float = 0.0
    total_attempts: int = 0
    total_duration_ms: int = 0


class DashboardResponse(CamelModel):
    stats: LearningStatsDTO
    weak_nodes: list[ProgressDTO] = Field(default_factory=list)
    due_nodes: list[ProgressDTO] = Field(default_factory=list)
    recent_mastered: list[ProgressDTO] = Field(default_factory=list)
    schema_version: str = LEARNING_SCHEMA_VERSION


# ---------------------------------------------------------------- 记忆线索


class CueDTO(CamelModel):
    cue_id: str
    owner: str
    node_ref: str
    spatial_anchor: str
    visual_metaphor: str
    story: str
    mnemonic: str
    items: list[str] = Field(default_factory=list)
    revision: int
    source: Literal["ai", "user"]
    confirmed: bool
    provider: str = ""
    model: str = ""
    updated_at: str = ""


class GenerateCueRequest(CamelModel):
    #: 强制重新生成。不传时若已有 AI 线索则复用（省一次 LLM 调用）。
    regenerate: bool = False
    #: 生成时给 LLM 的额外提示（用户偏好，例如「用我熟悉的 Docker 类比」）。
    hint: str = ""


class GenerateCueResponse(CamelModel):
    cue: CueDTO
    #: true = 本次真的调了 LLM；false = 命中已有内容或降级到本地模板。
    generated: bool
    ai_participated: bool
    fallback_reason: str = ""


class UpdateCueRequest(CamelModel):
    spatial_anchor: str | None = None
    visual_metaphor: str | None = None
    story: str | None = None
    mnemonic: str | None = None
    items: list[str] | None = None
    confirmed: bool | None = None


# ---------------------------------------------------------------- 题目


class QuestionDTO(CamelModel):
    question_id: str
    node_ref: str
    question_type: QuestionType
    seq: int
    difficulty: int
    prompt: str
    explanation: str = ""
    #: 只在此处返回参考答；列表接口带 `?includeAnswer=false` 时清空。
    reference_answer: str = ""
    rubric: list["RubricDimensionDTO"] = Field(default_factory=list)
    key_points: list[str] = Field(default_factory=list)
    options: list["QuestionOptionDTO"] = Field(default_factory=list)
    correct_option: str | None = None
    source: Literal["ai", "user"] = "ai"
    prompt_version: str = ""


class RubricDimensionDTO(CamelModel):
    key: str
    label: str
    hint: str = ""
    #: 权重只用于前端展示占比提示，不给 LLM。
    weight: float = 0.0
    must_hit: bool = False


class QuestionOptionDTO(CamelModel):
    key: str
    text: str


class QuestionListResponse(CamelModel):
    node_ref: str
    items: list[QuestionDTO]
    total: int


class GenerateQuestionsRequest(CamelModel):
    question_types: list[str] | None = Field(
        default=None,
        description="要生成的题型；不传则按节点领域挑三种",
    )
    per_type: int = Field(default=1, ge=1, le=3)
    regenerate: bool = False
    difficulty: int | None = Field(default=None, ge=1, le=5)

    @field_validator("question_types")
    @classmethod
    def _check_types(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        unknown = [t for t in value if t not in QUESTION_TYPES]
        if unknown:
            raise ValueError(f"unknown question types: {unknown}")
        # 去重且保序，避免同类型重复生成同 seq 撞唯一约束。
        seen: set[str] = set()
        ordered: list[str] = []
        for item in value:
            if item not in seen:
                seen.add(item)
                ordered.append(item)
        return ordered


class GenerateQuestionsResponse(CamelModel):
    node_ref: str
    items: list[QuestionDTO]
    generated: int
    ai_participated: bool
    fallback_reason: str = ""


# ---------------------------------------------------------------- 答题


class SubmitAttemptRequest(CamelModel):
    #: 幂等键。同一个 `attemptId` 重复提交返回首次结果，不重复写库、不重复改掌握度。
    attempt_id: str = Field(min_length=4, max_length=128)
    node_ref: str = Field(min_length=1, max_length=128)
    question_id: str = Field(min_length=1, max_length=64)
    answer: str = Field(default="", max_length=20000)
    #: 前端计时器的读数，仅作观测统计。
    duration_ms: int = Field(default=0, ge=0)
    #: 用户自评置信度 0–1；不传则不更新 `confidence_level`。
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class DimensionResultDTO(CamelModel):
    key: str
    label: str
    verdict: Literal["met", "partial", "missed"]
    evidence: str = ""
    weight: float = 0.0
    must_hit: bool = False


class AttemptResultDTO(CamelModel):
    attempt_slug: str
    attempt_id: str
    node_ref: str
    question_id: str
    grading_status: Literal["graded", "failed", "pending"]
    score: float
    passed: bool
    verdicts: list[DimensionResultDTO] = Field(default_factory=list)
    must_hit_missed: list[str] = Field(default_factory=list)
    capped: bool
    feedback: str = ""
    follow_up: list[str] = Field(default_factory=list)
    #: 参考答在交卷后才展示。
    reference_answer: str = ""
    explanation: str = ""
    mastery_before: float
    mastery_after: float
    status_before: LearningStatus | str
    status_after: LearningStatus | str
    progress: ProgressDTO
    review: "ReviewPlanDTO"
    #: true = 命中幂等，返回的是首次结果（`progress` 为当前快照）。
    replayed: bool = False


class ReviewPlanDTO(CamelModel):
    interval_days: int
    next_review_at: str
    ease: float
    priority: float
    risk: str
    reasons: list[str] = Field(default_factory=list)
    scheduler_version: str = ""


class AttemptListResponse(CamelModel):
    items: list["AttemptSummaryDTO"]
    total: int


class AttemptSummaryDTO(CamelModel):
    attempt_slug: str
    attempt_id: str
    node_ref: str
    question_id: str
    grading_status: str
    score: float
    mastery_before: float
    mastery_after: float
    duration_ms: int
    created_at: str


# ---------------------------------------------------------------- 复习队列


class ReviewQueueItemDTO(CamelModel):
    node_ref: str
    priority: float
    risk: str
    days_until: int
    next_review_at: str | None
    mastery_score: float
    importance: float
    learning_status: LearningStatus
    reasons: list[str] = Field(default_factory=list)


class ReviewQueueResponse(CamelModel):
    items: list[ReviewQueueItemDTO]
    total: int
    generated_at: str


ProgressDTO.model_rebuild()
SpaceMapResponse.model_rebuild()


__all__ = [
    "SpaceUnitType",
    "SpaceUnit",
    "SpaceMapResponse",
    "ProgressDTO",
    "ProgressListResponse",
    "LearningStatsDTO",
    "DashboardResponse",
    "CueDTO",
    "GenerateCueRequest",
    "GenerateCueResponse",
    "UpdateCueRequest",
    "QuestionDTO",
    "RubricDimensionDTO",
    "QuestionOptionDTO",
    "QuestionListResponse",
    "GenerateQuestionsRequest",
    "GenerateQuestionsResponse",
    "SubmitAttemptRequest",
    "DimensionResultDTO",
    "AttemptResultDTO",
    "ReviewPlanDTO",
    "AttemptListResponse",
    "AttemptSummaryDTO",
    "ReviewQueueItemDTO",
    "ReviewQueueResponse",
]
