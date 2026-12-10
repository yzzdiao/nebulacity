"""add learning loop 4 tables  (M5.5)

Revision ID: d9f2a71c3e60
Revises: c4a91e2f7b08
Create Date: 2026-12-10 20:44:00.000000

M5.5 新增四张表，承载「空间 → 记忆线索 → 提问 → 评分 → 掌握度 → 复习」闭环：

1. **`learning_progress`** —— 每 (owner, node_ref) 一行的进度快照。九项指标
   （掌握度/掌握等级/置信度/答题数/正确数/错误数/连续正确/复习次数/时长）全部
   物化在此，面板一次查询拿到，不做跨表聚合。

2. **`memory_cues`** —— 记忆线索。`revision` 单调递增，`source` 区分 ai/user：
   用户改过之后 AI 再生成不得静默覆盖。

3. **`recall_questions`** —— 题库。`rubric` 存维度模板（含权重与 must_hit），
   `key_points` 存必须命中的知识点，两者都是 JSONB。
   `uq_recall_question_scope(owner,node_ref,question_type,seq)` 保证同题型的序号
   不重复 —— 这是「LLM 多给/少给题」时不撞库的结构保证。

4. **`recall_attempts`** —— 答题流水。`attempt_id` 全局唯一是提交幂等的唯一依据；
   `mastery_before/after` 让「这次答题把掌握度改了多少」可回溯，不需重放历史。

**为什么新建 `learning_progress` 而不复用 `learning_records`**：后者的 `user_id`
是 `users.id` 的外键 UUID，而本项目的 owner 体系（`deps_owner.py`）在 header 模式
下是自由字符串、生产模式是 JWT `sub`，两者都不保证能落到 `users` 表。强行插会因
FK 违反失败，放宽成无外键又会破坏 M3 既有约束语义。因此新建 owner 为
`String(64)` 无 FK 的进度表，`learning_records` 保持原样（它至今仍是只读派生）。
代价是同一语义存在两张表，已记入 `MODULE_DEPENDENCIES.md`。

**为什么 `learning_duration_ms` 在表里但不在掌握度公式里**：§七 第 1 条禁止把学习
时长当掌握度依据。它是观测值，只用于展示与统计。

回滚策略：四张表都是 M5.5 新增，`downgrade()` 逆序 drop（attempts → questions →
cues → progress），无外部 FK 依赖（`recall_attempts.question_id` 存业务键而非 FK，
故意不加约束：题库重新生成时旧答题记录必须保留）。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d9f2a71c3e60"
down_revision = "c4a91e2f7b08"
branch_labels = None
depends_on = None

_QUESTION_TYPES = (
    "'multiple-choice','short-answer','explain-principle','recount-flow',"
    "'compare-tech','apply-scenario','design-architecture'"
)


def upgrade() -> None:
    # ------------------------------------------------------ learning_progress
    op.create_table(
        "learning_progress",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("node_ref", sa.String(length=128), nullable=False),
        sa.Column(
            "learning_status",
            sa.String(length=16),
            nullable=False,
            server_default="not-started",
        ),
        sa.Column(
            "mastery_score", sa.Float(), nullable=False, server_default="0"
        ),
        sa.Column("mastery_level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "confidence_level", sa.Float(), nullable=False, server_default="0"
        ),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("correct_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("incorrect_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("correct_streak", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("review_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("on_time_reviews", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "learning_duration_ms", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("importance", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("interval_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ease", sa.Float(), nullable=False, server_default="2.5"),
        sa.Column(
            "last_reviewed_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column("next_review_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "mastery_reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "review_reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "mastery_algorithm",
            sa.String(length=32),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "scheduler_version",
            sa.String(length=32),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_learning_progress")),
        sa.UniqueConstraint(
            "owner", "node_ref", name="uq_learning_progress_owner_node"
        ),
        sa.CheckConstraint(
            "mastery_score >= 0 AND mastery_score <= 1",
            name="ck_learning_progress_mastery",
        ),
        sa.CheckConstraint(
            "confidence_level >= 0 AND confidence_level <= 1",
            name="ck_learning_progress_confidence",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND correct_count >= 0 AND incorrect_count >= 0",
            name="ck_learning_progress_counts",
        ),
        sa.CheckConstraint(
            "correct_count + incorrect_count <= attempt_count",
            name="ck_learning_progress_count_sum",
        ),
        sa.CheckConstraint(
            "learning_status IN ('not-started','learning','mastered')",
            name="ck_learning_progress_status",
        ),
    )
    op.create_index(
        "ix_learning_progress_owner_status",
        "learning_progress",
        ["owner", "learning_status"],
        unique=False,
    )
    op.create_index(
        "ix_learning_progress_next_review",
        "learning_progress",
        ["owner", "next_review_at"],
        unique=False,
    )

    # ------------------------------------------------------------ memory_cues
    op.create_table(
        "memory_cues",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cue_id", sa.String(length=64), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("node_ref", sa.String(length=128), nullable=False),
        sa.Column("spatial_anchor", sa.Text(), nullable=False, server_default=""),
        sa.Column("visual_metaphor", sa.Text(), nullable=False, server_default=""),
        sa.Column("story", sa.Text(), nullable=False, server_default=""),
        sa.Column("mnemonic", sa.Text(), nullable=False, server_default=""),
        sa.Column("items", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="ai"),
        sa.Column(
            "confirmed", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("provider", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("model", sa.String(length=64), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memory_cues")),
        sa.UniqueConstraint("owner", "node_ref", name="uq_memory_cue_owner_node"),
        sa.CheckConstraint("revision >= 1", name="ck_memory_cue_revision"),
        sa.CheckConstraint("source IN ('ai','user')", name="ck_memory_cue_source"),
    )
    op.create_index(
        "ix_memory_cue_owner_confirmed",
        "memory_cues",
        ["owner", "confirmed"],
        unique=False,
    )

    # ------------------------------------------------------- recall_questions
    op.create_table(
        "recall_questions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.String(length=64), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("node_ref", sa.String(length=128), nullable=False),
        sa.Column("question_type", sa.String(length=32), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("difficulty", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("reference_answer", sa.Text(), nullable=False, server_default=""),
        sa.Column("explanation", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "rubric", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "key_points", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("correct_option", sa.String(length=8), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="ai"),
        sa.Column(
            "prompt_version", sa.String(length=32), nullable=False, server_default=""
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recall_questions")),
        sa.UniqueConstraint("question_id", name="uq_recall_question_id"),
        sa.UniqueConstraint(
            "owner", "node_ref", "question_type", "seq",
            name="uq_recall_question_scope",
        ),
        sa.CheckConstraint(
            f"question_type IN ({_QUESTION_TYPES})", name="ck_recall_question_type"
        ),
        sa.CheckConstraint(
            "difficulty >= 1 AND difficulty <= 5",
            name="ck_recall_question_difficulty",
        ),
    )
    op.create_index(
        "ix_recall_question_owner_node",
        "recall_questions",
        ["owner", "node_ref"],
        unique=False,
    )

    # -------------------------------------------------------- recall_attempts
    op.create_table(
        "recall_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("attempt_id", sa.String(length=128), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("node_ref", sa.String(length=128), nullable=False),
        sa.Column("question_id", sa.String(length=64), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "grading_status",
            sa.String(length=16),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("score", sa.Float(), nullable=False, server_default="0"),
        sa.Column(
            "evaluation", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "mastery_before", sa.Float(), nullable=False, server_default="0"
        ),
        sa.Column("mastery_after", sa.Float(), nullable=False, server_default="0"),
        sa.Column("status_before", sa.String(length=16), nullable=False,
                  server_default=""),
        sa.Column("status_after", sa.String(length=16), nullable=False,
                  server_default=""),
        sa.Column(
            "review_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recall_attempts")),
        sa.UniqueConstraint(
            "owner", "attempt_id", name="uq_recall_attempt_owner_attempt"
        ),
        sa.CheckConstraint("score >= 0 AND score <= 1", name="ck_recall_attempt_score"),
        sa.CheckConstraint(
            "mastery_before >= 0 AND mastery_before <= 1",
            name="ck_recall_attempt_mastery_before",
        ),
        sa.CheckConstraint(
            "mastery_after >= 0 AND mastery_after <= 1",
            name="ck_recall_attempt_mastery_after",
        ),
        sa.CheckConstraint(
            "grading_status IN ('graded','failed','pending')",
            name="ck_recall_attempt_grading_status",
        ),
    )
    op.create_index(
        "ix_recall_attempt_owner_node",
        "recall_attempts",
        ["owner", "node_ref", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_recall_attempt_owner_node", table_name="recall_attempts")
    op.drop_table("recall_attempts")
    op.drop_index("ix_recall_question_owner_node", table_name="recall_questions")
    op.drop_table("recall_questions")
    op.drop_index("ix_memory_cue_owner_confirmed", table_name="memory_cues")
    op.drop_table("memory_cues")
    op.drop_index("ix_learning_progress_next_review", table_name="learning_progress")
    op.drop_index("ix_learning_progress_owner_status", table_name="learning_progress")
    op.drop_table("learning_progress")
