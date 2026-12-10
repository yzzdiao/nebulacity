"""M5.5 PostgreSQL 侧往返测试：`PgLearningStore` 必须与内存后端语义等价。

与 `test_learning.py` 的分工：那边证业务规则（评分、掌握度、幂等），这边证
**落盘后仍然成立** —— 约束真的在 DB 层拦得住、事务真的回滚、幂等真的靠唯一键。

没有可达的测试库时整体跳过（`pytest.mark.integration` + skipif），跳过原因
会写进交付报告的「未验证项」，不冒充通过。
"""
from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import text

from app.ai.providers.mock import MockAIProvider
from app.ai.services.ai_service import AIService
from app.core.config import Settings
from app.core.database import get_test_engine, get_test_session_factory
from app.learning.dto import ProgressDTO
from app.learning.exceptions import LearningNotFoundError
from app.learning.pg_store import PgLearningStore
from app.learning.scheduler import SCHEDULER_VERSION
from app.learning.schemas import MASTERY_ALGORITHM_VERSION
from app.learning.store import (
    AttemptRecord,
    CueRecord,
    LearningStore,
    ProgressRecord,
    QuestionRecord,
)

pytestmark = pytest.mark.integration


def _pg_enabled() -> bool:
    try:
        with get_test_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _pg_enabled(), reason="PostgreSQL test database not reachable"
)

OWNER = "m55-pg-owner"
OTHER = "m55-pg-other"

_TABLES = (
    "recall_attempts",
    "recall_questions",
    "memory_cues",
    "learning_progress",
)


@pytest.fixture()
def store() -> PgLearningStore:
    factory = get_test_session_factory()
    with factory() as session:
        for table in _TABLES:
            session.execute(text(f"DELETE FROM {table}"))
        session.commit()
    return PgLearningStore(factory)


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        ai_provider="mock",
        ai_model="test-model",
        ai_max_retries=0,
        ai_timeout=5.0,
        ai_total_timeout=10.0,
        ai_json_mode="auto",
        environment="development",
    )


def _progress(**over: object) -> ProgressRecord:
    base = dict(
        owner=OWNER,
        node_ref="n0-hub",
        learning_status="learning",
        mastery_score=0.42,
        mastery_level=2,
        confidence_level=0.5,
        attempt_count=3,
        correct_count=2,
        incorrect_count=1,
        correct_streak=1,
        review_count=3,
        on_time_reviews=2,
        learning_duration_ms=12_000,
        importance=0.6,
        interval_days=4,
        ease=2.36,
        last_reviewed_at="2026-01-01T00:00:00+00:00",
        next_review_at="2026-01-05T00:00:00+00:00",
        mastery_reasons=["近期加权正确率 0.67（3 次样本，样本饱和 0.38）"],
        review_reasons=["复习风险 medium，优先级 0.29"],
        mastery_algorithm=MASTERY_ALGORITHM_VERSION,
        scheduler_version=SCHEDULER_VERSION,
    )
    base.update(over)
    return ProgressRecord(**base)  # type: ignore[arg-type]


def test_pg01_progress_round_trip_preserves_every_field(store: PgLearningStore):
    saved = store.save_progress(_progress())
    assert saved.owner == OWNER
    assert saved.mastery_algorithm == MASTERY_ALGORITHM_VERSION
    assert saved.scheduler_version == SCHEDULER_VERSION

    # 换一个全新会话读回：不靠身份映射缓存，证明真的落盘了。
    fresh = PgLearningStore(get_test_session_factory())
    read = fresh.get_progress("n0-hub", owner=OWNER)
    assert read is not None
    assert read.mastery_score == pytest.approx(0.42, abs=1e-6)
    assert read.mastery_level == 2
    assert read.attempt_count == 3
    assert read.learning_duration_ms == 12_000
    assert read.ease == pytest.approx(2.36, abs=1e-6)
    assert read.next_review_at == "2026-01-05T00:00:00+00:00"
    assert read.mastery_reasons == ["近期加权正确率 0.67（3 次样本，样本饱和 0.38）"]


def test_pg02_progress_upsert_is_one_row_per_owner_node(store: PgLearningStore):
    store.save_progress(_progress(mastery_score=0.2))
    store.save_progress(_progress(mastery_score=0.7, attempt_count=4, correct_count=3))

    rows = store.list_progress(owner=OWNER, limit=50)
    assert len(rows) == 1
    assert rows[0].mastery_score == pytest.approx(0.7, abs=1e-6)
    assert rows[0].attempt_count == 4


def test_pg03_owner_scope_is_enforced_by_query(store: PgLearningStore):
    store.save_progress(_progress())
    assert store.get_progress("n0-hub", owner=OTHER) is None
    assert store.list_progress(owner=OTHER) == []

    # 同一 node_ref 换 owner 就是另一行，互不覆盖。
    store.save_progress(_progress(owner=OTHER, mastery_score=0.9))
    assert store.get_progress("n0-hub", owner=OWNER).mastery_score == pytest.approx(0.42)
    assert store.get_progress("n0-hub", owner=OTHER).mastery_score == pytest.approx(0.9)


def test_pg04_mastery_check_constraint_rejects_out_of_range(store: PgLearningStore):
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        store.save_progress(_progress(mastery_score=1.5))
    # 约束在 DB 层，不是只在 Python 层校验。
    assert store.get_progress("n0-hub", owner=OWNER) is None


def test_pg05_count_sum_constraint_rejects_impossible_counts(
    store: PgLearningStore,
):
    from sqlalchemy.exc import IntegrityError

    # correct + incorrect 超过 attempt_count 属于数据损坏，必须被拦下。
    with pytest.raises(IntegrityError):
        store.save_progress(_progress(attempt_count=1, correct_count=1, incorrect_count=1))


def test_pg06_cue_revision_is_monotonic(store: PgLearningStore):
    first = store.save_cue(
        CueRecord(
            owner=OWNER,
            node_ref="n0-hub",
            cue_id="cue-pg-1",
            spatial_anchor="广场铭牌",
            visual_metaphor="发光金属板",
            story="走过去，字亮起来。",
            mnemonic="广场·铭牌",
            items=["定义", "用途"],
            revision=1,
            source="ai",
        )
    )
    assert first.revision == 1

    second = store.save_cue(
        CueRecord(
            owner=OWNER,
            node_ref="n0-hub",
            cue_id="cue-pg-1",
            spatial_anchor="广场铭牌",
            visual_metaphor="发光金属板",
            story="改过的故事。",
            mnemonic="我的口诀",
            items=[],
            revision=1,  # 故意传旧版本号
            source="user",
        )
    )
    # 修订号只增不减 —— 否则前端无法判断「是不是新内容」。
    assert second.revision == 2
    assert second.source == "user"
    assert second.story == "改过的故事。"

    assert store.get_cue("n0-hub", owner=OWNER).mnemonic == "我的口诀"


def test_pg07_question_scope_unique_key_prevents_duplicates(store: PgLearningStore):
    def make(seq: int, prompt: str) -> QuestionRecord:
        return QuestionRecord(
            question_id=f"q-pg-{seq}",
            owner=OWNER,
            node_ref="n0-hub",
            question_type="short-answer",
            seq=seq,
            difficulty=3,
            prompt=prompt,
            reference_answer="参考答案",
            explanation="解析",
            rubric=[{"key": "core_fact", "label": "核心事实", "weight": 0.5, "must_hit": True, "hint": ""}],
            key_points=["要点一", "要点二"],
            source="ai",
            prompt_version="m5.5.v1",
        )

    store.save_questions([make(1, "第一题")])
    # 同 (owner, node_ref, question_type, seq) 再写一次 —— 只能更新，不能新增。
    saved = store.save_questions([make(1, "改过的第一题")])
    assert len(saved) == 1
    assert saved[0].prompt == "改过的第一题"

    listed = store.list_questions("n0-hub", owner=OWNER)
    assert len(listed) == 1
    assert listed[0].prompt == "改过的第一题"


def test_pg08_attempt_idempotency_returns_first_record(store: PgLearningStore):
    record = AttemptRecord(
        slug="att-pg-1",
        attempt_id="attempt-pg-1",
        owner=OWNER,
        node_ref="n0-hub",
        question_id="q-pg-1",
        answer="第一次作答",
        grading_status="graded",
        score=0.75,
        evaluation={"score": 0.75, "verdicts": [], "mustHitMissed": [], "followUp": []},
        mastery_before=0.0,
        mastery_after=0.0938,
        status_before="not-started",
        status_after="learning",
        review_snapshot={"intervalDays": 1, "nextReviewAt": "2026-01-02T00:00:00+00:00"},
        duration_ms=4200,
    )
    first = store.create_attempt(record)
    assert first.attempt_id == "attempt-pg-1"

    # 重复写同一个 attempt_id：返回首次记录，内容不被覆盖。
    again = store.create_attempt(
        AttemptRecord(
            slug="att-pg-1",
            attempt_id="attempt-pg-1",
            owner=OWNER,
            node_ref="n0-hub",
            question_id="q-pg-1",
            answer="第二次作答（应被忽略）",
            grading_status="graded",
            score=0.0,
        )
    )
    assert again.answer == "第一次作答"
    assert again.score == pytest.approx(0.75, abs=1e-6)

    assert len(store.list_attempts(owner=OWNER)) == 1
    # 幂等键按 owner 隔离：换个人用同一个 attempt_id 是新记录。
    store.create_attempt(
        AttemptRecord(
            slug="att-pg-1",
            attempt_id="attempt-pg-1",
            owner=OTHER,
            node_ref="n0-hub",
            question_id="q-pg-1",
            answer="别人的作答",
            grading_status="graded",
            score=1.0,
        )
    )
    assert len(store.list_attempts(owner=OTHER)) == 1


def test_pg09_unknown_question_raises_not_found(store: PgLearningStore):
    with pytest.raises(LearningNotFoundError):
        store.get_question("q-absent", owner=OWNER)


def test_pg10_store_satisfies_protocol_and_clears(store: PgLearningStore):
    assert issubclass(PgLearningStore, LearningStore)
    store.save_progress(_progress())
    store.save_cue(
        CueRecord(owner=OWNER, node_ref="n0-hub", cue_id="cue-pg-clear", story="x")
    )
    store.clear()
    assert store.list_progress(owner=OWNER) == []
    assert store.get_cue("n0-hub", owner=OWNER) is None


def test_pg11_service_runs_against_postgres_store(store: PgLearningStore):
    """真库上的完整交卷：写进度 + 写流水在同一个 store 里闭环。"""
    from app.layout.store import InMemoryLayoutStore
    from app.learning.service import LearningService
    from app.world_planning.store import InMemoryPlanningStore

    service = LearningService(
        store,
        layout_store=InMemoryLayoutStore(),
        planning_store=InMemoryPlanningStore(),
        ai_service=AIService(MockAIProvider(), settings=_settings()),
    )
    store.save_questions(
        [
            QuestionRecord(
                question_id="q-pg-submit",
                owner=OWNER,
                node_ref="n0-hub",
                question_type="multiple-choice",
                seq=1,
                difficulty=2,
                prompt="哪一个是正确选项？",
                reference_answer="A",
                explanation="A 是对的。",
                rubric=[
                    {
                        "key": "correctness",
                        "label": "正确性",
                        "weight": 1.0,
                        "must_hit": True,
                        "hint": "",
                    }
                ],
                key_points=["A"],
                options=[
                    {"key": "A", "text": "对的"},
                    {"key": "B", "text": "错的"},
                ],
                correct_option="A",
                source="ai",
                prompt_version="m5.5.v1",
            )
        ]
    )

    result = asyncio.run(
        service.submit_attempt(
            owner=OWNER,
            attempt_id=f"attempt-pg-{uuid.uuid4().hex[:8]}",
            node_ref="n0-hub",
            question_id="q-pg-submit",
            answer="A",
            duration_ms=1500,
        )
    )
    assert result.score == pytest.approx(1.0, abs=1e-6)
    assert result.passed is True
    assert result.progress.attempt_count == 1
    assert result.progress.learning_duration_ms == 1500

    # 进度与流水都落到了库里，重新开 store 也读得到。
    fresh = PgLearningStore(get_test_session_factory())
    persisted = fresh.get_progress("n0-hub", owner=OWNER)
    assert persisted is not None and persisted.attempt_count == 1
    assert len(fresh.list_attempts(owner=OWNER)) == 1


def test_pg12_progress_dto_round_trips_through_json(store: PgLearningStore):
    """DTO 是出站契约：落盘 → 记录 → DTO → JSON，字段一个不能丢。"""
    saved = store.save_progress(_progress())
    from app.learning.service import LearningService
    from app.layout.store import InMemoryLayoutStore
    from app.world_planning.store import InMemoryPlanningStore

    service = LearningService(
        store,
        layout_store=InMemoryLayoutStore(),
        planning_store=InMemoryPlanningStore(),
        ai_service=None,
    )
    dto: ProgressDTO = service._progress_dto(saved)
    payload = dto.model_dump(mode="json", by_alias=True)
    assert payload["nodeRef"] == "n0-hub"
    assert payload["masteryAlgorithm"] == MASTERY_ALGORITHM_VERSION
    assert payload["schedulerVersion"] == SCHEDULER_VERSION
    assert payload["accuracy"] == pytest.approx(2 / 3, abs=1e-4)
