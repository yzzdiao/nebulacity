"""`learning_*` 四表的 SQLAlchemy 仓储。只 flush 不 commit（事务归 UoW）。

对外只暴露业务键（`node_ref` / `question_id` / `attempt_id`），UUID 主键不越过
这一层 —— 与 `layout/repository.py` 同一纪律。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.learning import (
    LearningProgressModel,
    MemoryCueModel,
    RecallAttemptModel,
    RecallQuestionModel,
)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class LearningRepository:
    """一表一组方法。没有任何跨表 join —— 聚合放在 Service。"""

    def __init__(self, session: Session) -> None:
        self.session = session

    # -------------------------------------------------- progress

    def get_progress(
        self, node_ref: str, *, owner: str
    ) -> LearningProgressModel | None:
        stmt = select(LearningProgressModel).where(
            LearningProgressModel.owner == owner,
            LearningProgressModel.node_ref == node_ref,
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def list_progress(
        self, *, owner: str, limit: int = 200, offset: int = 0
    ) -> list[LearningProgressModel]:
        stmt = (
            select(LearningProgressModel)
            .where(LearningProgressModel.owner == owner)
            .order_by(
                LearningProgressModel.mastery_score.asc(),
                LearningProgressModel.node_ref.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.execute(stmt).scalars())

    def upsert_progress(self, row: LearningProgressModel) -> LearningProgressModel:
        """按 (owner, node_ref) 找已有行就更新，否则新增。

        不用 `ON CONFLICT`：本项目其它模块一律走「查-改-写」，保持一致便于在
        内存后端上复现同一逻辑。
        """
        existing = self.get_progress(row.node_ref, owner=row.owner)
        if existing is None:
            self.session.add(row)
            self.session.flush()
            return row
        for attr in (
            "learning_status",
            "mastery_score",
            "mastery_level",
            "confidence_level",
            "attempt_count",
            "correct_count",
            "incorrect_count",
            "correct_streak",
            "review_count",
            "on_time_reviews",
            "learning_duration_ms",
            "importance",
            "interval_days",
            "ease",
            "last_reviewed_at",
            "next_review_at",
            "mastery_reasons",
            "review_reasons",
            "mastery_algorithm",
            "scheduler_version",
        ):
            setattr(existing, attr, getattr(row, attr))
        self.session.flush()
        return existing

    # -------------------------------------------------- cue

    def get_cue(self, node_ref: str, *, owner: str) -> MemoryCueModel | None:
        stmt = select(MemoryCueModel).where(
            MemoryCueModel.owner == owner,
            MemoryCueModel.node_ref == node_ref,
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def upsert_cue(self, row: MemoryCueModel) -> MemoryCueModel:
        existing = self.get_cue(row.node_ref, owner=row.owner)
        if existing is None:
            self.session.add(row)
            self.session.flush()
            return row
        existing.cue_id = row.cue_id
        existing.spatial_anchor = row.spatial_anchor
        existing.visual_metaphor = row.visual_metaphor
        existing.story = row.story
        existing.mnemonic = row.mnemonic
        existing.items = row.items
        # revision 单调递增，且必须由调用方决定「是否算新版本」。
        existing.revision = max(existing.revision + 1, row.revision)
        existing.source = row.source
        existing.confirmed = row.confirmed
        existing.provider = row.provider
        existing.model = row.model
        self.session.flush()
        return existing

    # -------------------------------------------------- questions

    def get_question(
        self, question_id: str, *, owner: str
    ) -> RecallQuestionModel | None:
        stmt = select(RecallQuestionModel).where(
            RecallQuestionModel.question_id == question_id,
            RecallQuestionModel.owner == owner,
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def list_questions(
        self, node_ref: str, *, owner: str
    ) -> list[RecallQuestionModel]:
        stmt = (
            select(RecallQuestionModel)
            .where(
                RecallQuestionModel.owner == owner,
                RecallQuestionModel.node_ref == node_ref,
            )
            .order_by(
                RecallQuestionModel.question_type.asc(),
                RecallQuestionModel.seq.asc(),
            )
        )
        return list(self.session.execute(stmt).scalars())

    def add_question(self, row: RecallQuestionModel) -> RecallQuestionModel:
        self.session.add(row)
        self.session.flush()
        return row

    def delete_questions(self, node_ref: str, *, owner: str) -> int:
        stmt = delete(RecallQuestionModel).where(
            RecallQuestionModel.owner == owner,
            RecallQuestionModel.node_ref == node_ref,
        )
        result = self.session.execute(stmt)
        self.session.flush()
        return int(result.rowcount or 0)

    # -------------------------------------------------- attempts

    def find_attempt(
        self, attempt_id: str, *, owner: str
    ) -> RecallAttemptModel | None:
        stmt = select(RecallAttemptModel).where(
            RecallAttemptModel.attempt_id == attempt_id,
            RecallAttemptModel.owner == owner,
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def add_attempt(self, row: RecallAttemptModel) -> RecallAttemptModel:
        self.session.add(row)
        self.session.flush()
        return row

    def update_attempt(
        self, row: RecallAttemptModel, **fields: Any
    ) -> RecallAttemptModel:
        for key, value in fields.items():
            setattr(row, key, value)
        self.session.flush()
        return row

    def list_attempts(
        self, *, owner: str, node_ref: str | None = None, limit: int = 50
    ) -> list[RecallAttemptModel]:
        stmt = select(RecallAttemptModel).where(RecallAttemptModel.owner == owner)
        if node_ref is not None:
            stmt = stmt.where(RecallAttemptModel.node_ref == node_ref)
        stmt = stmt.order_by(
            RecallAttemptModel.created_at.desc(), RecallAttemptModel.slug.asc()
        ).limit(limit)
        return list(self.session.execute(stmt).scalars())

    # -------------------------------------------------- stats

    def count_by_status(self, *, owner: str) -> dict[str, int]:
        stmt = (
            select(
                LearningProgressModel.learning_status,
                func.count(LearningProgressModel.id),
            )
            .where(LearningProgressModel.owner == owner)
            .group_by(LearningProgressModel.learning_status)
        )
        return {status: int(count) for status, count in self.session.execute(stmt)}

    def clear(self) -> None:
        """测试用。按 FK 依赖逆序删（attempt 引用 question 业务键，无 FK）。"""
        self.session.execute(delete(RecallAttemptModel))
        self.session.execute(delete(RecallQuestionModel))
        self.session.execute(delete(MemoryCueModel))
        self.session.execute(delete(LearningProgressModel))
        self.session.flush()


__all__ = ["LearningRepository", "_iso", "_parse"]
