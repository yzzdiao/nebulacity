"""学习 Store 契约 + 进程内实现（Mock 后端 / 单测）。

**语义必须与 `PgLearningStore` 完全一致**：幂等（`attempt_id`）、owner 隔离、
不可变性（出库即脱管浅拷贝）、`correct+incorrect <= attempt` 的计数不变量、
`revision` 单调递增。只有「不落盘」「不校验 FK」两点不同。

**Store 不跑算法**：掌握度、调度、评分都在 `mastery.py` / `scheduler.py` /
`rubric.py` 里算完，Store 只记事实。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable

from app.learning.exceptions import LearningNotFoundError

# ---------------------------------------------------------------- 记录类型


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class ProgressRecord:
    """`learning_progress` 的一行。`mastery_reasons` / `review_reasons` 保证可解释。"""

    owner: str
    node_ref: str
    learning_status: str = "not-started"
    mastery_score: float = 0.0
    mastery_level: int = 0
    confidence_level: float = 0.0
    attempt_count: int = 0
    correct_count: int = 0
    incorrect_count: int = 0
    correct_streak: int = 0
    review_count: int = 0
    on_time_reviews: int = 0
    learning_duration_ms: int = 0
    importance: float = 0.5
    interval_days: int = 0
    ease: float = 2.5
    last_reviewed_at: str | None = None
    next_review_at: str | None = None
    mastery_reasons: list[str] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)
    mastery_algorithm: str = ""
    scheduler_version: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass(slots=True)
class CueRecord:
    owner: str
    node_ref: str
    cue_id: str
    spatial_anchor: str = ""
    visual_metaphor: str = ""
    story: str = ""
    mnemonic: str = ""
    items: list[str] = field(default_factory=list)
    revision: int = 1
    source: str = "ai"
    confirmed: bool = False
    provider: str = ""
    model: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass(slots=True)
class QuestionRecord:
    question_id: str
    owner: str
    node_ref: str
    question_type: str
    seq: int = 1
    difficulty: int = 3
    prompt: str = ""
    reference_answer: str = ""
    explanation: str = ""
    rubric: list[dict[str, Any]] = field(default_factory=list)
    key_points: list[str] = field(default_factory=list)
    options: list[dict[str, Any]] = field(default_factory=list)
    correct_option: str | None = None
    source: str = "ai"
    prompt_version: str = ""
    created_at: str = ""


@dataclass(slots=True)
class AttemptRecord:
    slug: str
    attempt_id: str
    owner: str
    node_ref: str
    question_id: str
    answer: str = ""
    grading_status: str = "pending"
    score: float = 0.0
    evaluation: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    mastery_before: float = 0.0
    mastery_after: float = 0.0
    status_before: str = ""
    status_after: str = ""
    review_snapshot: dict[str, Any] | None = None
    duration_ms: int = 0
    created_at: str = ""


# ---------------------------------------------------------------- 契约


@runtime_checkable
class LearningStore(Protocol):
    """编排真正需要的全部持久化能力。刻意小：只声明 Service 会调的方法。"""

    def get_progress(self, node_ref: str, *, owner: str) -> ProgressRecord | None: ...

    def list_progress(
        self, *, owner: str, limit: int = 200, offset: int = 0
    ) -> list[ProgressRecord]: ...

    def save_progress(self, record: ProgressRecord) -> ProgressRecord:
        """整行覆盖写（调用方已算好全部指标）。"""
        ...

    def get_cue(self, node_ref: str, *, owner: str) -> CueRecord | None: ...

    def save_cue(self, record: CueRecord) -> CueRecord: ...

    def get_question(self, question_id: str, *, owner: str) -> QuestionRecord: ...

    def list_questions(self, node_ref: str, *, owner: str) -> list[QuestionRecord]: ...

    def save_questions(self, records: list[QuestionRecord]) -> list[QuestionRecord]: ...

    def create_attempt(self, record: AttemptRecord) -> AttemptRecord: ...

    def find_attempt(
        self, attempt_id: str, *, owner: str
    ) -> AttemptRecord | None: ...

    def list_attempts(
        self, *, owner: str, node_ref: str | None = None, limit: int = 50
    ) -> list[AttemptRecord]: ...

    def clear(self) -> None: ...


# ---------------------------------------------------------------- 内存实现


class InMemoryLearningStore:
    """进程内实现。与 `PgLearningStore` 同一份语义，键约定见各类 `_key`。"""

    def __init__(self) -> None:
        self._progress: dict[tuple[str, str], ProgressRecord] = {}
        self._cues: dict[tuple[str, str], CueRecord] = {}
        self._questions: dict[str, QuestionRecord] = {}
        self._attempts: dict[tuple[str, str], AttemptRecord] = {}
        self._lock = threading.RLock()

    # -------------------------------------------------- progress

    def get_progress(self, node_ref: str, *, owner: str) -> ProgressRecord | None:
        with self._lock:
            record = self._progress.get((owner, node_ref))
            return replace(record) if record is not None else None

    def list_progress(
        self, *, owner: str, limit: int = 200, offset: int = 0
    ) -> list[ProgressRecord]:
        with self._lock:
            rows = sorted(
                (r for (o, _), r in self._progress.items() if o == owner),
                key=lambda r: (-r.mastery_score, r.node_ref),
            )
            return [replace(r) for r in rows[offset : offset + limit]]

    def save_progress(self, record: ProgressRecord) -> ProgressRecord:
        now = _now()
        with self._lock:
            key = (record.owner, record.node_ref)
            existing = self._progress.get(key)
            stored = replace(record)
            if existing is None:
                stored.created_at = record.created_at or now
            else:
                stored.created_at = existing.created_at or record.created_at or now
            stored.updated_at = now
            stored.mastery_reasons = list(record.mastery_reasons)
            stored.review_reasons = list(record.review_reasons)
            # 计数不变量：正确 + 错误 不得超过总答题数（与 DB check 同义）。
            if stored.correct_count + stored.incorrect_count > stored.attempt_count:
                stored.attempt_count = stored.correct_count + stored.incorrect_count
            self._progress[key] = stored
            return replace(stored, mastery_reasons=list(stored.mastery_reasons),
                            review_reasons=list(stored.review_reasons))

    # -------------------------------------------------- cue

    def get_cue(self, node_ref: str, *, owner: str) -> CueRecord | None:
        with self._lock:
            record = self._cues.get((owner, node_ref))
            if record is None:
                return None
            return replace(record, items=list(record.items))

    def save_cue(self, record: CueRecord) -> CueRecord:
        now = _now()
        with self._lock:
            key = (record.owner, record.node_ref)
            existing = self._cues.get(key)
            stored = replace(record)
            stored.items = list(record.items)
            if existing is None:
                stored.created_at = record.created_at or now
                stored.revision = max(1, record.revision)
            else:
                stored.created_at = existing.created_at or now
                # revision 单调递增：调用方要提升版本必须显式传更大值。
                stored.revision = max(existing.revision + 1, record.revision)
            stored.updated_at = now
            self._cues[key] = stored
            return replace(stored, items=list(stored.items))

    # -------------------------------------------------- questions

    def get_question(self, question_id: str, *, owner: str) -> QuestionRecord:
        with self._lock:
            record = self._questions.get(question_id)
            if record is None or record.owner != owner:
                raise LearningNotFoundError(
                    f"question {question_id} not found", details={"questionId": question_id}
                )
            return replace(
                record,
                rubric=[dict(r) for r in record.rubric],
                key_points=list(record.key_points),
                options=[dict(o) for o in record.options],
            )

    def list_questions(self, node_ref: str, *, owner: str) -> list[QuestionRecord]:
        with self._lock:
            rows = [
                r
                for r in self._questions.values()
                if r.owner == owner and r.node_ref == node_ref
            ]
            rows.sort(key=lambda r: (r.question_type, r.seq))
            return [
                replace(
                    r,
                    rubric=[dict(x) for x in r.rubric],
                    key_points=list(r.key_points),
                    options=[dict(o) for o in r.options],
                )
                for r in rows
            ]

    def save_questions(self, records: list[QuestionRecord]) -> list[QuestionRecord]:
        now = _now()
        saved: list[QuestionRecord] = []
        with self._lock:
            for record in records:
                stored = replace(
                    record,
                    rubric=[dict(x) for x in record.rubric],
                    key_points=list(record.key_points),
                    options=[dict(o) for o in record.options],
                )
                stored.created_at = record.created_at or now
                self._questions[stored.question_id] = stored
                saved.append(
                    replace(
                        stored,
                        rubric=[dict(x) for x in stored.rubric],
                        key_points=list(stored.key_points),
                        options=[dict(o) for o in stored.options],
                    )
                )
        return saved

    # -------------------------------------------------- attempts

    def create_attempt(self, record: AttemptRecord) -> AttemptRecord:
        now = _now()
        with self._lock:
            key = (record.owner, record.attempt_id)
            existing = self._attempts.get(key)
            if existing is not None:
                # 幂等：同 owner + attempt_id 返回首次记录，不覆盖。
                return replace(existing, evaluation=dict(existing.evaluation or {}))
            stored = replace(record, evaluation=dict(record.evaluation or {}))
            stored.created_at = record.created_at or now
            self._attempts[key] = stored
            return replace(stored, evaluation=dict(stored.evaluation or {}))

    def find_attempt(self, attempt_id: str, *, owner: str) -> AttemptRecord | None:
        with self._lock:
            record = self._attempts.get((owner, attempt_id))
            if record is None:
                return None
            return replace(record, evaluation=dict(record.evaluation or {}))

    def list_attempts(
        self, *, owner: str, node_ref: str | None = None, limit: int = 50
    ) -> list[AttemptRecord]:
        with self._lock:
            rows = [
                r
                for (o, _), r in self._attempts.items()
                if o == owner and (node_ref is None or r.node_ref == node_ref)
            ]
            rows.sort(key=lambda r: r.created_at, reverse=True)
            return [
                replace(r, evaluation=dict(r.evaluation or {}))
                for r in rows[:limit]
            ]

    # -------------------------------------------------- misc

    def clear(self) -> None:
        with self._lock:
            self._progress.clear()
            self._cues.clear()
            self._questions.clear()
            self._attempts.clear()


__all__ = [
    "ProgressRecord",
    "CueRecord",
    "QuestionRecord",
    "AttemptRecord",
    "LearningStore",
    "InMemoryLearningStore",
]
