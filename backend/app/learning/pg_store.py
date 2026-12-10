"""`PgLearningStore`：`LearningStore` 协议的 PostgreSQL 实现。

每次调用一个 `unit_of_work` 短事务 —— 学习面板的单次操作只改一行/一批行，没有必要
把事务开得比一次请求更长。需要多步原子（答题：写 attempt + 改 progress）时由
Service 显式传入同一个 session（`session_factory` 为 None 的用法），或在端点里
用 `unit_of_work` 包住整个服务调用。本项目采用后者（见 `endpoints/learning.py`）。
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy.orm import Session

from app.core.uow import unit_of_work
from app.learning.exceptions import LearningNotFoundError
from app.learning.repository import LearningRepository, _iso, _parse
from app.learning.store import (
    AttemptRecord,
    CueRecord,
    ProgressRecord,
    QuestionRecord,
)
from app.models.learning import (
    LearningProgressModel,
    MemoryCueModel,
    RecallAttemptModel,
    RecallQuestionModel,
)

SessionFactory = Callable[[], Session]


class PgLearningStore:
    """与 `InMemoryLearningStore` 语义等价。差异只有「落盘」与「DB 约束兜底」。"""

    def __init__(self, session_factory: SessionFactory | None = None) -> None:
        self._session_factory = session_factory

    @contextmanager
    def _tx(self) -> Iterator[LearningRepository]:
        session = self._session_factory() if self._session_factory else None
        with unit_of_work(session) as uow:
            yield LearningRepository(uow.session)

    # -------------------------------------------------- 行 ↔ 记录

    @staticmethod
    def _progress_row(record: ProgressRecord) -> LearningProgressModel:
        return LearningProgressModel(
            owner=record.owner,
            node_ref=record.node_ref,
            learning_status=record.learning_status,
            mastery_score=record.mastery_score,
            mastery_level=record.mastery_level,
            confidence_level=record.confidence_level,
            attempt_count=record.attempt_count,
            correct_count=record.correct_count,
            incorrect_count=record.incorrect_count,
            correct_streak=record.correct_streak,
            review_count=record.review_count,
            on_time_reviews=record.on_time_reviews,
            learning_duration_ms=record.learning_duration_ms,
            importance=record.importance,
            interval_days=record.interval_days,
            ease=record.ease,
            last_reviewed_at=_parse(record.last_reviewed_at),
            next_review_at=_parse(record.next_review_at),
            mastery_reasons=list(record.mastery_reasons),
            review_reasons=list(record.review_reasons),
            mastery_algorithm=record.mastery_algorithm,
            scheduler_version=record.scheduler_version,
        )

    @staticmethod
    def _progress_record(row: LearningProgressModel) -> ProgressRecord:
        return ProgressRecord(
            owner=row.owner,
            node_ref=row.node_ref,
            learning_status=row.learning_status,
            mastery_score=row.mastery_score,
            mastery_level=row.mastery_level,
            confidence_level=row.confidence_level,
            attempt_count=row.attempt_count,
            correct_count=row.correct_count,
            incorrect_count=row.incorrect_count,
            correct_streak=row.correct_streak,
            review_count=row.review_count,
            on_time_reviews=row.on_time_reviews,
            learning_duration_ms=row.learning_duration_ms,
            importance=row.importance,
            interval_days=row.interval_days,
            ease=row.ease,
            last_reviewed_at=_iso(row.last_reviewed_at),
            next_review_at=_iso(row.next_review_at),
            mastery_reasons=list(row.mastery_reasons or []),
            review_reasons=list(row.review_reasons or []),
            mastery_algorithm=row.mastery_algorithm,
            scheduler_version=row.scheduler_version,
            created_at=_iso(row.created_at) or "",
            updated_at=_iso(row.updated_at) or "",
        )

    @staticmethod
    def _cue_row(record: CueRecord) -> MemoryCueModel:
        return MemoryCueModel(
            cue_id=record.cue_id,
            owner=record.owner,
            node_ref=record.node_ref,
            spatial_anchor=record.spatial_anchor,
            visual_metaphor=record.visual_metaphor,
            story=record.story,
            mnemonic=record.mnemonic,
            items=list(record.items),
            revision=record.revision,
            source=record.source,
            confirmed=record.confirmed,
            provider=record.provider,
            model=record.model,
        )

    @staticmethod
    def _cue_record(row: MemoryCueModel) -> CueRecord:
        return CueRecord(
            owner=row.owner,
            node_ref=row.node_ref,
            cue_id=row.cue_id,
            spatial_anchor=row.spatial_anchor,
            visual_metaphor=row.visual_metaphor,
            story=row.story,
            mnemonic=row.mnemonic,
            items=list(row.items or []),
            revision=row.revision,
            source=row.source,
            confirmed=row.confirmed,
            provider=row.provider,
            model=row.model,
            created_at=_iso(row.created_at) or "",
            updated_at=_iso(row.updated_at) or "",
        )

    @staticmethod
    def _question_row(record: QuestionRecord) -> RecallQuestionModel:
        return RecallQuestionModel(
            question_id=record.question_id,
            owner=record.owner,
            node_ref=record.node_ref,
            question_type=record.question_type,
            seq=record.seq,
            difficulty=record.difficulty,
            prompt=record.prompt,
            reference_answer=record.reference_answer,
            explanation=record.explanation,
            rubric=list(record.rubric),
            key_points=list(record.key_points),
            options=list(record.options),
            correct_option=record.correct_option,
            source=record.source,
            prompt_version=record.prompt_version,
        )

    @staticmethod
    def _question_record(row: RecallQuestionModel) -> QuestionRecord:
        return QuestionRecord(
            question_id=row.question_id,
            owner=row.owner,
            node_ref=row.node_ref,
            question_type=row.question_type,
            seq=row.seq,
            difficulty=row.difficulty,
            prompt=row.prompt,
            reference_answer=row.reference_answer,
            explanation=row.explanation,
            rubric=list(row.rubric or []),
            key_points=list(row.key_points or []),
            options=list(row.options or []),
            correct_option=row.correct_option,
            source=row.source,
            prompt_version=row.prompt_version,
            created_at=_iso(row.created_at) or "",
        )

    @staticmethod
    def _attempt_record(row: RecallAttemptModel) -> AttemptRecord:
        return AttemptRecord(
            slug=row.slug,
            attempt_id=row.attempt_id,
            owner=row.owner,
            node_ref=row.node_ref,
            question_id=row.question_id,
            answer=row.answer,
            grading_status=row.grading_status,
            score=row.score,
            evaluation=dict(row.evaluation or {}),
            error_code=row.error_code,
            error_message=row.error_message,
            mastery_before=row.mastery_before,
            mastery_after=row.mastery_after,
            status_before=row.status_before,
            status_after=row.status_after,
            review_snapshot=dict(row.review_snapshot or {}) or None,
            duration_ms=row.duration_ms,
            created_at=_iso(row.created_at) or "",
        )

    # -------------------------------------------------- progress

    def get_progress(self, node_ref: str, *, owner: str) -> ProgressRecord | None:
        with self._tx() as repo:
            row = repo.get_progress(node_ref, owner=owner)
            return self._progress_record(row) if row is not None else None

    def list_progress(
        self, *, owner: str, limit: int = 200, offset: int = 0
    ) -> list[ProgressRecord]:
        with self._tx() as repo:
            rows = repo.list_progress(owner=owner, limit=limit, offset=offset)
            return [self._progress_record(r) for r in rows]

    def save_progress(self, record: ProgressRecord) -> ProgressRecord:
        with self._tx() as repo:
            row = repo.upsert_progress(self._progress_row(record))
            return self._progress_record(row)

    # -------------------------------------------------- cue

    def get_cue(self, node_ref: str, *, owner: str) -> CueRecord | None:
        with self._tx() as repo:
            row = repo.get_cue(node_ref, owner=owner)
            return self._cue_record(row) if row is not None else None

    def save_cue(self, record: CueRecord) -> CueRecord:
        with self._tx() as repo:
            row = repo.upsert_cue(self._cue_row(record))
            return self._cue_record(row)

    # -------------------------------------------------- questions

    def get_question(self, question_id: str, *, owner: str) -> QuestionRecord:
        with self._tx() as repo:
            row = repo.get_question(question_id, owner=owner)
            if row is None:
                raise LearningNotFoundError(
                    f"question {question_id} not found",
                    details={"questionId": question_id},
                )
            return self._question_record(row)

    def list_questions(self, node_ref: str, *, owner: str) -> list[QuestionRecord]:
        with self._tx() as repo:
            rows = repo.list_questions(node_ref, owner=owner)
            return [self._question_record(r) for r in rows]

    def save_questions(self, records: list[QuestionRecord]) -> list[QuestionRecord]:
        with self._tx() as repo:
            saved: list[QuestionRecord] = []
            for record in records:
                existing = repo.get_question(record.question_id, owner=record.owner)
                if existing is None:
                    row = repo.add_question(self._question_row(record))
                else:
                    existing.prompt = record.prompt
                    existing.reference_answer = record.reference_answer
                    existing.explanation = record.explanation
                    existing.difficulty = record.difficulty
                    existing.rubric = list(record.rubric)
                    existing.key_points = list(record.key_points)
                    existing.options = list(record.options)
                    existing.correct_option = record.correct_option
                    existing.prompt_version = record.prompt_version
                    repo.session.flush()
                    row = existing
                saved.append(self._question_record(row))
            return saved

    # -------------------------------------------------- attempts

    def create_attempt(self, record: AttemptRecord) -> AttemptRecord:
        with self._tx() as repo:
            existing = repo.find_attempt(record.attempt_id, owner=record.owner)
            if existing is not None:
                # 幂等命中：返回首次记录。
                return self._attempt_record(existing)
            row = repo.add_attempt(
                RecallAttemptModel(
                    slug=record.slug,
                    attempt_id=record.attempt_id,
                    owner=record.owner,
                    node_ref=record.node_ref,
                    question_id=record.question_id,
                    answer=record.answer,
                    grading_status=record.grading_status,
                    score=record.score,
                    evaluation=dict(record.evaluation or {}),
                    error_code=record.error_code,
                    error_message=record.error_message,
                    mastery_before=record.mastery_before,
                    mastery_after=record.mastery_after,
                    status_before=record.status_before,
                    status_after=record.status_after,
                    review_snapshot=dict(record.review_snapshot or {}),
                    duration_ms=record.duration_ms,
                )
            )
            return self._attempt_record(row)

    def find_attempt(
        self, attempt_id: str, *, owner: str
    ) -> AttemptRecord | None:
        with self._tx() as repo:
            row = repo.find_attempt(attempt_id, owner=owner)
            return self._attempt_record(row) if row is not None else None

    def list_attempts(
        self, *, owner: str, node_ref: str | None = None, limit: int = 50
    ) -> list[AttemptRecord]:
        with self._tx() as repo:
            rows = repo.list_attempts(owner=owner, node_ref=node_ref, limit=limit)
            return [self._attempt_record(r) for r in rows]

    # -------------------------------------------------- misc

    def update_attempt(
        self, attempt_id: str, *, owner: str, **fields: Any
    ) -> AttemptRecord:
        """补写评分结果用（`grading_status` 从 pending 转 graded）。"""
        with self._tx() as repo:
            row = repo.find_attempt(attempt_id, owner=owner)
            if row is None:
                raise LearningNotFoundError(
                    f"attempt {attempt_id} not found",
                    details={"attemptId": attempt_id},
                )
            if "evaluation" in fields and fields["evaluation"] is not None:
                fields["evaluation"] = dict(fields["evaluation"])
            if "review_snapshot" in fields and fields["review_snapshot"] is not None:
                fields["review_snapshot"] = dict(fields["review_snapshot"])
            repo.update_attempt(row, **fields)
            return self._attempt_record(row)

    def count_by_status(self, *, owner: str) -> dict[str, int]:
        with self._tx() as repo:
            return repo.count_by_status(owner=owner)

    def clear(self) -> None:
        with self._tx() as repo:
            repo.clear()


__all__ = ["PgLearningStore"]
