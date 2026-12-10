"""M5.5 学习闭环四张表。

**为什么新建 `learning_progress` 而不是复用 `learning_records`**：
`learning_records`（`entities.py:295`）的 `user_id` 是 `users.id` 的外键 UUID，
而本项目 owner 体系（`deps_owner.py`）在 header 模式下是自由字符串、生产模式是
JWT `sub`，两者都不保证能落到 `users` 表里。强行插会因 FK 违反失败，放宽成
无外键又会破坏 M3 已有的约束语义。因此新建一张 owner 为 `String(64)` 的进度表，
`learning_records` 保持原样（它至今仍是只读派生，没有写入端点，见
`repositories/relations.py:116`）。代价是同一语义存在两张表，此差异已记入
`MODULE_DEPENDENCIES.md`。

四张表：
- `learning_progress`：每 (owner, node_ref) 一行的进度快照，含九项学习指标；
- `memory_cues`：记忆线索，每 (owner, node_ref) 一行，带 revision 支持重新生成；
- `recall_questions`：题库，每题的 rubric 与参考答落 JSONB；
- `recall_attempts`：答题流水，`attempt_id` 全局唯一提供提交幂等。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.entities import Base

TIMESTAMP_NOW = func.now()

#: 七种题型。数据库层与 `learning.schemas.QUESTION_TYPES` 必须一致。
_QUESTION_TYPES_SQL = (
    "'multiple-choice','short-answer','explain-principle','recount-flow',"
    "'compare-tech','apply-scenario','design-architecture'"
)


def _new_uuid() -> uuid.UUID:
    return uuid.uuid4()


class LearningProgressModel(Base):
    """学习进度：每 (owner, knowledge_node_ref) 唯一一行。

    `knowledge_node_ref` 存图内 `source_ref` / slug 而不是 UUID 外键，理由与
    `plan_drafts.owner` 相同：M5.5 的学习对象来自 M5.1/M5.2/M5.3 的空间图层，
    这些层的节点身份是语义 slug（`sb-...` / `node-...`），不是 `knowledge_nodes`
    表的主键。用 slug 同时保证「空间对象可追溯回真实节点」这一条不靠 UUID 桥接。
    """

    __tablename__ = "learning_progress"
    __table_args__ = (
        UniqueConstraint("owner", "node_ref", name="uq_learning_progress_owner_node"),
        CheckConstraint(
            "mastery_score >= 0 AND mastery_score <= 1",
            name="ck_learning_progress_mastery",
        ),
        CheckConstraint(
            "confidence_level >= 0 AND confidence_level <= 1",
            name="ck_learning_progress_confidence",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND correct_count >= 0 AND incorrect_count >= 0",
            name="ck_learning_progress_counts",
        ),
        CheckConstraint(
            "correct_count + incorrect_count <= attempt_count",
            name="ck_learning_progress_count_sum",
        ),
        CheckConstraint(
            "learning_status IN ('not-started','learning','mastered')",
            name="ck_learning_progress_status",
        ),
        Index("ix_learning_progress_owner_status", "owner", "learning_status"),
        Index("ix_learning_progress_next_review", "owner", "next_review_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    node_ref: Mapped[str] = mapped_column(String(128), nullable=False)

    learning_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="not-started"
    )
    mastery_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    mastery_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confidence_level: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    correct_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    incorrect_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    correct_streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    review_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    on_time_reviews: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    #: 观测值，**不参与掌握度计算**（M5.5 §七 第 1 条）。只用于学习时长展示。
    learning_duration_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    importance: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)

    interval_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ease: Mapped[float] = mapped_column(Float, nullable=False, default=2.5)

    last_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_review_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    mastery_reasons: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    review_reasons: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    mastery_algorithm: Mapped[str] = mapped_column(
        String(32), nullable=False, default=""
    )
    scheduler_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default=""
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=TIMESTAMP_NOW,
        onupdate=TIMESTAMP_NOW,
    )


class MemoryCueModel(Base):
    """记忆线索：每 (owner, node_ref) 一行，`revision` 递增支持重新生成。

    `source` 区分 AI 生成与用户编辑 —— 用户改过之后 AI 再生成不得静默覆盖
    （M5.5 §三 Module C「生成失败时保留原有内容」的加强版）。
    """

    __tablename__ = "memory_cues"
    __table_args__ = (
        UniqueConstraint("owner", "node_ref", name="uq_memory_cue_owner_node"),
        CheckConstraint("revision >= 1", name="ck_memory_cue_revision"),
        CheckConstraint("source IN ('ai','user')", name="ck_memory_cue_source"),
        Index("ix_memory_cue_owner_confirmed", "owner", "confirmed"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    cue_id: Mapped[str] = mapped_column(String(64), nullable=False)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    node_ref: Mapped[str] = mapped_column(String(128), nullable=False)

    spatial_anchor: Mapped[str] = mapped_column(Text, nullable=False, default="")
    visual_metaphor: Mapped[str] = mapped_column(Text, nullable=False, default="")
    story: Mapped[str] = mapped_column(Text, nullable=False, default="")
    mnemonic: Mapped[str] = mapped_column(Text, nullable=False, default="")
    items: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="ai")
    confirmed: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default="false"
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    model: Mapped[str] = mapped_column(String(64), nullable=False, default="")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=TIMESTAMP_NOW,
        onupdate=TIMESTAMP_NOW,
    )


class RecallQuestionModel(Base):
    """题库。`rubric` 存维度模板（含权重），`key_points` 存必须命中的知识点。"""

    __tablename__ = "recall_questions"
    __table_args__ = (
        UniqueConstraint("question_id", name="uq_recall_question_id"),
        UniqueConstraint(
            "owner", "node_ref", "question_type", "seq", name="uq_recall_question_scope"
        ),
        CheckConstraint(
            f"question_type IN ({_QUESTION_TYPES_SQL})",
            name="ck_recall_question_type",
        ),
        CheckConstraint(
            "difficulty >= 1 AND difficulty <= 5", name="ck_recall_question_difficulty"
        ),
        Index("ix_recall_question_owner_node", "owner", "node_ref"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    question_id: Mapped[str] = mapped_column(String(64), nullable=False)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    node_ref: Mapped[str] = mapped_column(String(128), nullable=False)

    question_type: Mapped[str] = mapped_column(String(32), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    difficulty: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    reference_answer: Mapped[str] = mapped_column(Text, nullable=False, default="")
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rubric: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    key_points: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    options: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    correct_option: Mapped[str | None] = mapped_column(String(8), nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="ai")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


class RecallAttemptModel(Base):
    """答题流水。`(owner, attempt_id)` 唯一 —— 这是提交幂等的唯一依据。

    `attempt_id` 由客户端生成，只保证「同一用户不重复提交」。**不能做全局唯一**：
    两个用户各自生成同一个字符串是完全合法的，全局唯一会让先提交的人把后来者
    的合法提交打成 500（唯一键冲突），而 `find_attempt` 又按 owner 查不到它。

    `evaluation` 存程序算出的分数与维度判定；`mastery_before/after` 让「这次答题
    把掌握度改了多少」可回溯，而不需要重放整条历史。
    """

    __tablename__ = "recall_attempts"
    __table_args__ = (
        UniqueConstraint(
            "owner", "attempt_id", name="uq_recall_attempt_owner_attempt"
        ),
        CheckConstraint(
            "score >= 0 AND score <= 1", name="ck_recall_attempt_score"
        ),
        CheckConstraint(
            "mastery_before >= 0 AND mastery_before <= 1",
            name="ck_recall_attempt_mastery_before",
        ),
        CheckConstraint(
            "mastery_after >= 0 AND mastery_after <= 1",
            name="ck_recall_attempt_mastery_after",
        ),
        CheckConstraint(
            "grading_status IN ('graded','failed','pending')",
            name="ck_recall_attempt_grading_status",
        ),
        Index("ix_recall_attempt_owner_node", "owner", "node_ref", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    node_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    question_id: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    answer: Mapped[str] = mapped_column(Text, nullable=False, default="")
    grading_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    evaluation: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    mastery_before: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    mastery_after: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status_before: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    status_after: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    review_snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


__all__ = [
    "LearningProgressModel",
    "MemoryCueModel",
    "RecallQuestionModel",
    "RecallAttemptModel",
]
