"""M5.5 学习闭环契约层：枚举、常量、核心数据类型。

三个不变量（贯穿全模块，任何模块不得绕过）：

1. **掌握度只由答题证据算**。`learning_duration_ms` 是观测值，不进入
   `compute_mastery` 的任何分支（M5.5 §七 第 1 条禁止项）。
2. **分数由程序算**。LLM 只对 rubric 每个维度给 `met/partial/missed` 判定，
   加权求和在后端 `rubric.py` 里做（§三 Module D：不能只让 LLM 返回一个分数）。
3. **复习时间是纯函数输出**。`scheduler.plan_review` 无 IO、无随机、无当前时间
   以外的输入，同输入同输出（§三 Module F：可解释、可测试、可配置）。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Literal

LEARNING_SCHEMA_VERSION = "m5.5.0"
MASTERY_ALGORITHM_VERSION = "m5.5.mastery.v1"
SCHEDULER_VERSION = "m5.5.sm2.v1"
RUBRIC_VERSION = "m5.5.rubric.v1"
PROMPT_VERSION = "m5.5.v1"

LearningStatus = Literal["not-started", "learning", "mastered"]

#: 七种题型（§三 Module D）。`multiple-choice` 是唯一可程序判分的题型，
#: 其余六种必须走 rubric 评分。
QuestionType = Literal[
    "multiple-choice",
    "short-answer",
    "explain-principle",
    "recount-flow",
    "compare-tech",
    "apply-scenario",
    "design-architecture",
]

QUESTION_TYPES: tuple[str, ...] = (
    "multiple-choice",
    "short-answer",
    "explain-principle",
    "recount-flow",
    "compare-tech",
    "apply-scenario",
    "design-architecture",
)

#: 题型 → rubric 维度模板的键（`rubric.py` 里查表）。
QUESTION_RUBRIC_PROFILE: dict[str, str] = {
    "multiple-choice": "objective",
    "short-answer": "recall",
    "explain-principle": "principle",
    "recount-flow": "procedure",
    "compare-tech": "comparison",
    "apply-scenario": "application",
    "design-architecture": "architecture",
}

CueSource = Literal["ai", "user"]
RubricVerdict = Literal["met", "partial", "missed"]

#: 判定 → 数值。程序据此加权，LLM 无权给出数值。
VERDICT_VALUE: dict[str, float] = {"met": 1.0, "partial": 0.5, "missed": 0.0}

#: `must_hit` 维度 missed 时总分上限。防止「核心概念答错但表述漂亮」拿高分。
MUST_HIT_CEILING = 0.4

#: 掌握度阈值：达到即 `mastered`。
MASTERED_THRESHOLD = 0.8
#: 掌握度阈值：低于此值视为薄弱，进入复习队列高优先级。
WEAK_THRESHOLD = 0.5
#: 样本量饱和数：达到此次数后置信度不再收缩。
VOLUME_FULL = 8
#: 近 N 次加权的衰减底数。
RECENCY_DECAY = 0.7


def stable_id(prefix: str, *parts: object) -> str:
    """语义派生稳定 ID。与 M5.1/M5.2/M5.3 同一算法，跨模块一致。"""
    digest = hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode("utf-8")
    ).hexdigest()
    return f"{prefix}-{digest[:12]}"


def cue_id_for(owner: str, node_ref: str) -> str:
    return stable_id("cue", owner, node_ref)


def question_id_for(owner: str, node_ref: str, question_type: str, seq: int) -> str:
    return stable_id("q", owner, node_ref, question_type, seq)


def attempt_slug_for(attempt_id: str) -> str:
    """答题记录的对外 slug。`attempt_id` 由客户端提供（幂等键），这里只做缩短。"""
    return stable_id("att", attempt_id)


@dataclass(slots=True)
class RubricDimension:
    """评分维度。`weight` 由后端写死，不接受 LLM 指定。"""

    key: str
    label: str
    weight: float
    must_hit: bool = False
    hint: str = ""


@dataclass(slots=True)
class DimensionVerdict:
    """LLM 对单个维度的判定结果。"""

    key: str
    verdict: RubricVerdict
    evidence: str = ""


@dataclass(slots=True)
class RubricEvaluation:
    """程序算出的评分结果，落库进 `recall_attempts.evaluation`。"""

    score: float
    verdicts: list[DimensionVerdict]
    weighted_sum: float
    weight_total: float
    must_hit_missed: list[str] = field(default_factory=list)
    capped: bool = False
    feedback: str = ""
    follow_up: list[str] = field(default_factory=list)
    rubric_version: str = RUBRIC_VERSION
    algorithm_version: str = RUBRIC_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "verdicts": [
                {"key": v.key, "verdict": v.verdict, "evidence": v.evidence}
                for v in self.verdicts
            ],
            "weightedSum": self.weighted_sum,
            "weightTotal": self.weight_total,
            "mustHitMissed": list(self.must_hit_missed),
            "capped": self.capped,
            "feedback": self.feedback,
            "followUp": list(self.follow_up),
            "rubricVersion": self.rubric_version,
            "algorithmVersion": self.algorithm_version,
        }


@dataclass(slots=True)
class MasteryResult:
    """掌握度计算结果。`reasons` 面向用户展示，保证可解释。"""

    score: float
    status: LearningStatus
    confidence: float
    recent_accuracy: float
    reasons: list[str] = field(default_factory=list)
    algorithm_version: str = MASTERY_ALGORITHM_VERSION


@dataclass(slots=True)
class ReviewPlan:
    """复习调度结果。`reasons` 必填，前端直接展示（§三 Module F 可解释）。"""

    interval_days: int
    next_review_at: str
    ease: float
    priority: float
    risk: str
    reasons: list[str] = field(default_factory=list)
    scheduler_version: str = SCHEDULER_VERSION


@dataclass(slots=True)
class ProgressSnapshot:
    """单节点的学习进度快照。九项指标全在此。"""

    owner: str
    node_ref: str
    learning_status: LearningStatus
    mastery_score: float
    mastery_level: int
    attempt_count: int
    correct_count: int
    incorrect_count: int
    correct_streak: int
    learning_duration_ms: int
    confidence_level: float
    last_reviewed_at: str | None
    next_review_at: str | None
    interval_days: int
    ease: float
    review_count: int
    importance: float
    updated_at: str = ""

    @property
    def accuracy(self) -> float:
        if self.attempt_count <= 0:
            return 0.0
        return self.correct_count / self.attempt_count


__all__ = [
    "LEARNING_SCHEMA_VERSION",
    "MASTERY_ALGORITHM_VERSION",
    "SCHEDULER_VERSION",
    "RUBRIC_VERSION",
    "PROMPT_VERSION",
    "LearningStatus",
    "QuestionType",
    "QUESTION_TYPES",
    "QUESTION_RUBRIC_PROFILE",
    "CueSource",
    "RubricVerdict",
    "VERDICT_VALUE",
    "MUST_HIT_CEILING",
    "MASTERED_THRESHOLD",
    "WEAK_THRESHOLD",
    "VOLUME_FULL",
    "RECENCY_DECAY",
    "stable_id",
    "cue_id_for",
    "question_id_for",
    "attempt_slug_for",
    "RubricDimension",
    "DimensionVerdict",
    "RubricEvaluation",
    "MasteryResult",
    "ReviewPlan",
    "ProgressSnapshot",
]
