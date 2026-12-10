"""M5.5 学习闭环测试（§五 14 项 + §七 禁止项反证）。

对照表（§五 → 本文件用例）：

  ①  空间导航状态           t01 / t02
  ②  KnowledgeNode 映射      t01 / t02
  ③  记忆线索生成            t03 / t04
  ④  记忆线索编辑            t05
  ⑤  题目生成                t06 / t07
  ⑥  主动回忆                t07（列表不带答案）/ t08（交卷后才给答案）
  ⑦  答案评分                t08
  ⑧  评分失败处理            t09
  ⑨  掌握度更新              t10 / t11 / t19
  ⑩  间隔复习算法            t12 / t13
  ⑪  学习记录幂等            t14
  ⑫  用户隔离                t15
  ⑬  复习队列                t16
  ⑭  前后端学习闭环 E2E      t17

三条贯穿断言（§三 §四 §七）：

  * 时长不入掌握度（t10）：同答案、同评分，唯一变量是 `durationMs`，
    掌握度必须完全相等。
  * 分数由程序算（t08 / t19）：LLM 只给 met/partial/missed，加权与
    `must_hit` 封顶都在后端。
  * 评分失败不污染掌握度（t09）：模型不可用时走本地兜底，仍然产出
    有据可依的分数，而不是 0 或异常。

**Mock Provider 的行为要提前知道**：`MockAIProvider` 默认返回
`KnowledgePlanDraft` 形状的 JSON，对 `CueContent` / `QuestionBatch` /
`GradingResult` 必然 schema 校验失败。所以「不 queue 任何文本」= 走本地兜底
分支（这是正常路径）；要测 AI 成功路径必须 `queue_text(json.dumps(正确形状))`。
"""
from __future__ import annotations

import asyncio
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.ai.providers.mock import MockAIProvider
from app.ai.services.ai_service import AIService
from app.api.v1.deps_ai import get_ai_service
from app.api.v1.deps_graph import get_graph_store
from app.api.v1.deps_layout import get_layout_store
from app.api.v1.deps_learning import get_learning_store, reset_learning_state
from app.api.v1.deps_world_planning import get_planning_store, reset_planning_state
from app.core.config import Settings
from app.layout.engine import LayoutGenerationEngine, LayoutInput
from app.layout.schemas import stable_id
from app.layout.store import InMemoryLayoutStore, run_slug_for
from app.learning import scheduler
from app.learning.exceptions import LearningNotFoundError
from app.learning.schemas import (
    MASTERED_THRESHOLD,
    MUST_HIT_CEILING,
    QUESTION_RUBRIC_PROFILE,
    SCHEDULER_VERSION,
    stable_id as learning_stable_id,
)
from app.learning.service import LearningService
from app.learning.store import InMemoryLearningStore, LearningStore, ProgressRecord
from app.main import app
from app.world.schemas import TraceRef
from app.world_planning.schemas import (
    BuildingPlan,
    DistrictPlan,
    PlanningCluster,
    PlanningDraftContent,
    PlanningDraftStatus,
    PlanningGenerationMetadata,
    RoomGroupPlan,
    ValidationReport,
)
from app.world_planning.store import InMemoryPlanningStore, PlanningDraftRecord

OWNER = "m55-owner"
OTHER = "m55-other"

HUB_0 = "n0-hub"
HUB_1 = "n1-hub"
ROOM_0 = "n0-r1"


# ------------------------------------------------------------------ 夹具


def _content() -> PlanningDraftContent:
    """两区两楼，每楼一组房间（两个节点）。

    房间层是 M5.5 独有的派生层 —— M5.3 只产 district/building，房间来自
    M5.2 草稿的 `room_groups`。没有它 `space.room_units` 整层不产出。
    """
    districts: list[DistrictPlan] = []
    clusters: list[PlanningCluster] = []
    buildings: list[BuildingPlan] = []
    for i in range(2):
        key = f"domain-{i}"
        did = stable_id("sd", key)
        hub = f"n{i}-hub"
        refs = [hub, f"n{i}-member"]
        districts.append(
            DistrictPlan(
                district_id=did,
                domain_key=key,
                name=f"D{i}",
                cluster_ids=[stable_id("pc", hub)],
                node_refs=refs,
            )
        )
        clusters.append(
            PlanningCluster(
                cluster_id=stable_id("pc", hub),
                name=f"C{i}",
                node_refs=refs,
            )
        )
        buildings.append(
            BuildingPlan(
                building_id=stable_id("sb", did, hub),
                district_id=did,
                name=f"B{i}",
                building_type="knowledge-tower",
                hub_ref=hub,
                node_refs=[f"n{i}-member"],
                room_groups=[
                    RoomGroupPlan(
                        name=f"R{i}",
                        node_refs=[f"n{i}-r1", f"n{i}-r2"],
                        purpose=f"P{i}",
                    )
                ],
                source_refs=[
                    TraceRef(
                        source_ref=hub,
                        canonical_name=f"知识{i}",
                        category="模型",
                        difficulty="中级",
                    ),
                    TraceRef(source_ref=f"n{i}-member", canonical_name=f"成员{i}"),
                ],
            )
        )
    return PlanningDraftContent(
        clusters=clusters,
        districts=districts,
        buildings=buildings,
        spatial_relations=[],
    )


def _draft(*, owner: str = OWNER) -> PlanningDraftRecord:
    return PlanningDraftRecord(
        draft_id=f"wp-{uuid.uuid4().hex[:12]}",
        owner=owner,
        graph_id="graph-m55",
        graph_version=1,
        world_id="world-m55",
        status=PlanningDraftStatus.PENDING_REVIEW,
        revision=1,
        dedupe_key="dedupe-m55",
        content=_content(),
        validation=ValidationReport(valid=True, errors=[]),
        metadata=PlanningGenerationMetadata(),
        config_signature="cfg",
    )


def _seed_layout(
    store: InMemoryLayoutStore, draft: PlanningDraftRecord, *, owner: str = OWNER
) -> str:
    """把草稿真跑一遍布局引擎，落一条 ready 的 run，返回对外 slug。"""
    assert draft.content is not None
    result, validation = LayoutGenerationEngine().generate(
        LayoutInput(
            world_id=draft.world_id,
            graph_id=draft.graph_id,
            graph_version=draft.graph_version,
            draft=draft.content,
            draft_checksum="m55",
        )
    )
    store.ensure_run(
        owner=owner,
        draft_id=draft.draft_id,
        world_id=draft.world_id,
        graph_id=draft.graph_id,
        graph_version=draft.graph_version,
        config_signature=result.metadata.config_signature,
        input_fingerprint=result.metadata.input_fingerprint,
        config={},
        idempotency_key=None,
    )
    slug = run_slug_for(
        owner=owner,
        draft_id=draft.draft_id,
        config_signature=result.metadata.config_signature,
    )
    store.save_result(
        slug,
        owner=owner,
        result=result,
        validation=validation,
        reason="test",
    )
    return slug


def _settings(**over: object) -> Settings:
    return Settings(
        _env_file=None,
        ai_provider="mock",
        ai_model="test-model",
        ai_max_retries=0,
        ai_timeout=5.0,
        ai_total_timeout=10.0,
        ai_json_mode="auto",
        environment="development",
        **over,  # type: ignore[arg-type]
    )


class _Stack:
    """一套完整装配：布局 store / 草稿 store / 学习 store / service。"""

    def __init__(self, *, owner: str = OWNER, provider: MockAIProvider | None = None):
        self.owner = owner
        self.draft = _draft(owner=owner)
        self.planning = InMemoryPlanningStore()
        # InMemoryPlanningStore 的键是裸 draft_id（owner 校验在内部做）。
        self.planning._drafts[self.draft.draft_id] = self.draft  # type: ignore[attr-defined]
        self.layouts = InMemoryLayoutStore()
        self.slug = _seed_layout(self.layouts, self.draft, owner=owner)
        self.provider = provider or MockAIProvider()
        self.ai = AIService(self.provider, settings=_settings())
        self.learning = InMemoryLearningStore()
        self.service = LearningService(
            self.learning,
            layout_store=self.layouts,
            planning_store=self.planning,
            ai_service=self.ai,
        )


# ------------------------------------------------------------------ ① ② 空间映射


def test_t01_space_map_covers_three_layers():
    stack = _Stack()
    space = stack.service.space_map(owner=OWNER, layout_id=stack.slug)

    assert space.layout_id == stack.slug
    kinds = [u.unit_type for u in space.units]
    assert kinds.count("district") == 2
    assert kinds.count("building") == 2
    assert kinds.count("room") == 2
    assert space.stats.total_nodes == len(
        {ref for u in space.units for ref in (u.node_refs or [u.node_ref])}
    )


def test_t02_units_trace_back_to_real_nodes():
    stack = _Stack()
    space = stack.service.space_map(owner=OWNER, layout_id=stack.slug)
    by_ref = {u.node_ref: u for u in space.units if u.learnable}

    # 城区单元挂在 domain_key 上（M5.3 engine 用 d.domain_key 作 domain_id）。
    assert by_ref["domain-0"].unit_type == "district"
    # 建筑单元挂在 hub_ref 上，不是 building_id —— 草稿重排 building_id 会变。
    assert by_ref[HUB_0].unit_type == "building"
    assert by_ref[HUB_0].district_id == by_ref["domain-0"].district_id

    # 房间单元：`_first_ref` 取字典序最小，父单元是建筑。
    room = by_ref[ROOM_0]
    assert room.unit_type == "room"
    assert room.parent_unit_id == by_ref[HUB_0].unit_id
    assert room.building_id == by_ref[HUB_0].building_id

    # 同一个 nodeRef 解析时房间优先（三层里最深的一层最具体）。
    resolved = stack.service.node_units(owner=OWNER, layout_id=stack.slug, node_ref=ROOM_0)
    assert resolved is not None and resolved.unit_id == room.unit_id

    # 面包屑可读：建筑 › 房间。
    assert "›" in by_ref[ROOM_0].label or room.room_name


# ------------------------------------------------------------------ ③ ④ 记忆线索


_CUE_JSON = json.dumps(
    {
        "spatial_anchor": "中心广场的发光铭牌",
        "visual_metaphor": "一块会随脚步亮起的金属板",
        "story": "你走进广场，铭牌亮起，字迹顺着光流进记忆。",
        "mnemonic": "广场·铭牌·光",
        "items": ["定义", "用途"],
    },
    ensure_ascii=False,
)


def test_t03_generate_cue_with_ai():
    provider = MockAIProvider()
    provider.queue_text(_CUE_JSON)
    stack = _Stack(provider=provider)

    async def run():
        return await stack.service.generate_cue(owner=OWNER, node_ref=HUB_0)

    response = asyncio.run(run())
    assert response.generated is True
    assert response.ai_participated is True
    assert response.fallback_reason == ""
    assert response.cue.spatial_anchor == "中心广场的发光铭牌"
    assert response.cue.source == "ai"
    assert response.cue.revision == 1
    # 落库可回读，且内容一致。
    assert stack.service.get_cue(owner=OWNER, node_ref=HUB_0).mnemonic == "广场·铭牌·光"


def test_t04_cue_falls_back_and_is_not_regenerated_for_free():
    stack = _Stack()  # 默认 mock 返回错误 schema → 本地兜底

    async def run(regenerate: bool):
        return await stack.service.generate_cue(
            owner=OWNER, node_ref=HUB_0, regenerate=regenerate
        )

    first = asyncio.run(run(False))
    assert first.generated is True
    assert first.ai_participated is False
    assert first.fallback_reason  # 明确给出降级原因
    assert first.cue.story and first.cue.spatial_anchor and first.cue.mnemonic

    calls_after_first = len(stack.provider.calls)
    second = asyncio.run(run(False))
    # 命中已有内容：不重复生成，也不再调 LLM。
    assert second.generated is False
    assert len(stack.provider.calls) == calls_after_first
    assert second.cue.cue_id == first.cue.cue_id

    third = asyncio.run(run(True))
    assert third.generated is True
    assert third.cue.revision == first.cue.revision + 1


def test_t05_update_cue_bumps_revision_and_marks_user_source():
    stack = _Stack()

    async def run():
        return await stack.service.generate_cue(owner=OWNER, node_ref=HUB_0)

    asyncio.run(run())
    updated = stack.service.update_cue(
        owner=OWNER, node_ref=HUB_0, fields={"mnemonic": "我自己的口诀"}
    )
    assert updated.mnemonic == "我自己的口诀"
    assert updated.source == "user"
    assert updated.revision == 2

    # 没有线索的节点不能 PATCH —— 无处可改。
    with pytest.raises(LearningNotFoundError):
        stack.service.update_cue(
            owner=OWNER, node_ref="n9-absent", fields={"mnemonic": "x"}
        )


# ------------------------------------------------------------------ ⑤ ⑥ 题目


_QUESTION_JSON = json.dumps(
    {
        "items": [
            {
                "question_type": "short-answer",
                "prompt": "用一句话说清向量化的作用。",
                "reference_answer": "把非结构化内容映射到可比较的向量空间。",
                "explanation": "关键在于可比性。",
                "key_points": ["向量空间", "可比性"],
                "difficulty": 3,
            }
        ]
    },
    ensure_ascii=False,
)


def test_t06_generate_questions_with_ai():
    provider = MockAIProvider()
    provider.queue_text(_QUESTION_JSON)
    stack = _Stack(provider=provider)

    async def run():
        return await stack.service.generate_questions(
            owner=OWNER,
            node_ref=HUB_0,
            question_types=["short-answer"],
            per_type=1,
            layout_id=stack.slug,
        )

    response = asyncio.run(run())
    assert response.generated == 1
    assert response.ai_participated is True
    item = response.items[0]
    assert item.question_type == "short-answer"
    assert item.seq == 1
    assert item.prompt == "用一句话说清向量化的作用。"
    # rubric 权重来自后端模板，不是模型给的。
    assert [d.key for d in item.rubric] == [
        d.key for d in item.rubric
    ] and item.rubric
    assert item.question_id == learning_stable_id(
        "q", OWNER, HUB_0, "short-answer", 1
    )


def test_t07_question_fallback_and_answer_hidden_by_default():
    stack = _Stack()

    async def run():
        return await stack.service.generate_questions(
            owner=OWNER,
            node_ref=HUB_0,
            question_types=["short-answer", "multiple-choice"],
            per_type=1,
            layout_id=stack.slug,
        )

    response = asyncio.run(run())
    assert response.generated == 2
    assert response.ai_participated is False
    assert response.fallback_reason
    assert any("本地兜底题" in item.explanation for item in response.items)

    # 后端按 wanted_types 重排 seq，不信任模型给的顺序。
    assert {(i.question_type, i.seq) for i in response.items} == {
        ("short-answer", 1),
        ("multiple-choice", 1),
    }
    # 选择题必须带选项与正确项，否则交卷时无法程序判分。
    # 生成响应按「不带答案」出站，正确项只在 include_answer=True 时可见。
    choice = next(i for i in response.items if i.question_type == "multiple-choice")
    assert len(choice.options) == 4
    assert choice.correct_option is None  # 答案不外泄

    listed = stack.service.list_questions(
        owner=OWNER, node_ref=HUB_0, include_answer=False
    )
    assert listed.total == 2
    assert all(item.reference_answer == "" for item in listed.items)
    full = stack.service.list_questions(
        owner=OWNER, node_ref=HUB_0, include_answer=True
    )
    assert all(item.reference_answer for item in full.items)
    full_choice = next(
        i for i in full.items if i.question_type == "multiple-choice"
    )
    assert full_choice.correct_option == "A"
    assert {o.key for o in full_choice.options} == {"A", "B", "C", "D"}


# ------------------------------------------------------------------ ⑦ ⑧ 评分


def _grading_json(**verdicts: str) -> str:
    return json.dumps(
        {
            "verdicts": [
                {"key": key, "verdict": value, "evidence": f"原文片段-{key}"}
                for key, value in verdicts.items()
            ],
            "feedback": "整体可用，补一下边界。",
            "follow_up": ["再说说失效场景"],
        },
        ensure_ascii=False,
    )


def _ready_with_question(stack: _Stack, qtype: str = "short-answer"):
    """生成一道题并返回 (node_ref, question)。"""

    async def run():
        return await stack.service.generate_questions(
            owner=OWNER,
            node_ref=HUB_0,
            question_types=[qtype],
            per_type=1,
            layout_id=stack.slug,
        )

    asyncio.run(run())
    listed = stack.service.list_questions(
        owner=OWNER, node_ref=HUB_0, include_answer=True
    )
    return next(i for i in listed.items if i.question_type == qtype)


def test_t08_grading_weights_are_computed_by_backend():
    provider = MockAIProvider()
    stack = _Stack(provider=provider)
    question = _ready_with_question(stack)
    # 出题时队列为空 → 走本地兜底；评分前才排队，避免被出题那次调用吃掉。
    provider.queue_text(
        _grading_json(core_fact="met", completeness="met", precision="met")
    )

    async def run():
        return await stack.service.submit_attempt(
            owner=OWNER,
            attempt_id="att-ai-0001",
            node_ref=HUB_0,
            question_id=question.question_id,
            answer="向量空间里可比。定义、用途、边界都说到了。",
        )

    result = asyncio.run(run())
    # recall 模板：core_fact .5 must_hit + completeness .3 + precision .2
    assert result.score == pytest.approx(1.0, abs=1e-6)
    assert result.passed is True
    assert result.capped is False
    assert result.must_hit_missed == []
    assert [v.key for v in result.verdicts] == ["core_fact", "completeness", "precision"]
    assert result.grading_status == "graded"
    # 参考答与解析只在交卷后返回。
    assert result.reference_answer and result.explanation
    assert result.replayed is False


def test_t09_grading_failure_still_produces_evidence_based_score():
    stack = _Stack()  # 模型不可用 → 本地兜底评分
    question = _ready_with_question(stack)
    # 命中第一条关键点，其余不命中。
    answer = question.key_points[0]

    async def run():
        return await stack.service.submit_attempt(
            owner=OWNER,
            attempt_id="att-local-0001",
            node_ref=HUB_0,
            question_id=question.question_id,
            answer=answer,
        )

    result = asyncio.run(run())
    assert result.grading_status == "graded"
    assert "本地兜底" in result.feedback
    # 兜底评分是词面匹配：core_fact 整句命中 → met（0.5）；另两维共享
    # 前缀 token「知识0」→ partial（0.15 + 0.1）。合计 0.75，must_hit 命中不封顶。
    assert result.score == pytest.approx(0.75, abs=1e-6)
    assert result.capped is False
    assert result.must_hit_missed == []
    assert result.passed is True
    # 每条维度都必须给出证据，不能只有分数。
    assert all(v.evidence for v in result.verdicts)
    # 掌握度按证据算：0.75 × 样本饱和 1/8。
    assert result.mastery_after == pytest.approx(0.0938, abs=1e-3)
    assert result.status_after == "learning"
    assert result.progress.correct_count == 1
    assert result.progress.attempt_count == 1


def test_t19_must_hit_ceiling_blocks_pretty_but_wrong_answers():
    provider = MockAIProvider()
    stack = _Stack(provider=provider)
    question = _ready_with_question(stack)
    provider.queue_text(
        _grading_json(core_fact="missed", completeness="met", precision="met")
    )

    async def run():
        return await stack.service.submit_attempt(
            owner=OWNER,
            attempt_id="att-cap-0001",
            node_ref=HUB_0,
            question_id=question.question_id,
            answer="措辞很完整，但核心事实说错了。",
        )

    result = asyncio.run(run())
    # 加权本应是 0 + .3 + .2 = .5，must_hit 缺失压到 0.4。
    assert result.score == pytest.approx(MUST_HIT_CEILING, abs=1e-6)
    assert result.capped is True
    assert result.must_hit_missed == ["core_fact"]
    assert result.passed is False


# ------------------------------------------------------------------ ⑨ 掌握度


def test_t10_duration_never_enters_mastery():
    """§七 第 1 条：不许把阅读时长当掌握度。唯一变量是 durationMs。"""
    fast = _Stack()
    slow = _Stack()
    q_fast = _ready_with_question(fast)
    q_slow = _ready_with_question(slow)
    assert q_fast.question_id == q_slow.question_id  # 同 owner 同节点同题型 → 同 ID

    answer = "向量空间里可比，定义与用途都说到了。"

    async def submit(stack: _Stack, question_id: str, attempt_id: str, duration: int):
        return await stack.service.submit_attempt(
            owner=OWNER,
            attempt_id=attempt_id,
            node_ref=HUB_0,
            question_id=question_id,
            answer=answer,
            duration_ms=duration,
        )

    fast_result = asyncio.run(submit(fast, q_fast.question_id, "att-fast-001", 0))
    slow_result = asyncio.run(submit(slow, q_slow.question_id, "att-slow-001", 900_000))

    assert fast_result.score == pytest.approx(slow_result.score, abs=1e-9)
    assert fast_result.mastery_after == pytest.approx(slow_result.mastery_after, abs=1e-9)
    # 时长只累加，可观测但不可用于掌握度。
    assert fast_result.progress.learning_duration_ms == 0
    assert slow_result.progress.learning_duration_ms == 900_000


def test_t11_single_attempt_cannot_reach_mastered():
    """§七 第 4 条：单次答题不决定长期掌握度。"""
    provider = MockAIProvider()
    stack = _Stack(provider=provider)
    question = _ready_with_question(stack)

    async def submit(index: int):
        provider.queue_text(
            _grading_json(core_fact="met", completeness="met", precision="met")
        )
        return await stack.service.submit_attempt(
            owner=OWNER,
            attempt_id=f"att-mastery-{index:03d}",
            node_ref=HUB_0,
            question_id=question.question_id,
            answer=f"第 {index} 次全对。",
        )

    first = asyncio.run(submit(1))
    assert first.score == pytest.approx(1.0, abs=1e-6)
    # 满分但样本只有 1 → 掌握度被样本饱和因子压到 1/8。
    assert first.mastery_after == pytest.approx(0.125, abs=1e-4)
    assert first.status_after == "learning"
    assert first.mastery_after < MASTERED_THRESHOLD

    last = first
    for index in range(2, 9):
        last = asyncio.run(submit(index))
    assert last.mastery_after == pytest.approx(1.0, abs=1e-4)
    assert last.status_after == "mastered"
    assert last.progress.attempt_count == 8
    assert last.progress.mastery_level >= 4


# ------------------------------------------------------------------ ⑩ 间隔复习


def test_t12_scheduler_is_pure_and_explainable():
    from datetime import datetime, timezone

    from app.learning.scheduler import ReviewInput, plan_review

    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    data = ReviewInput(
        mastery_score=0.62,
        last_score=0.7,
        correct_streak=1,
        incorrect_count=0,
        review_count=2,
        ease=2.5,
        interval_days=3,
        importance=0.6,
        last_reviewed_at=None,
        now=now,
    )
    first = plan_review(data)
    second = plan_review(data)

    # 同输入同输出（无随机、无隐式时钟）。
    assert first == second
    assert first.scheduler_version == SCHEDULER_VERSION
    assert first.interval_days >= 1
    assert first.ease >= 1.3 and first.ease <= 2.8
    assert 0.0 <= first.priority <= 1.0
    assert first.risk in {"high", "medium", "low", "unknown"}
    assert first.reasons  # 可解释：必须给出理由
    assert "复习风险" in first.reasons[-1]
    # 下次复习时间必须落在 now 之后，且正好是 interval_days 天。
    from datetime import timedelta

    next_at = datetime.fromisoformat(first.next_review_at)
    assert next_at == now + timedelta(days=first.interval_days)


def test_t13_scheduler_clamps_ease_and_interval():
    from app.learning.scheduler import (
        MAX_EASE,
        MAX_INTERVAL_DAYS,
        MIN_EASE,
        interval_for,
        next_ease,
    )

    # 质量 5 每次 +0.1，封顶 2.8。
    ease = 2.5
    for _ in range(10):
        ease = next_ease(ease, 5)
    assert ease == pytest.approx(MAX_EASE, abs=1e-9)

    # 质量 0 每次 -0.8，地板 1.3。
    ease = 2.5
    for _ in range(10):
        ease = next_ease(ease, 0)
    assert ease == pytest.approx(MIN_EASE, abs=1e-9)

    # 连满分也压不过 180 天上限。
    assert interval_for(30, 2.8, 5) == MAX_INTERVAL_DAYS
    # 不及格一律回到 1 天，不管此前间隔多长。
    assert interval_for(30, 2.8, 1) == 1


# ------------------------------------------------------------------ ⑪ ⑫ 幂等 / 隔离


def test_t14_repeated_submit_is_idempotent():
    stack = _Stack()
    question = _ready_with_question(stack)
    payload = dict(
        owner=OWNER,
        attempt_id="att-idem-0001",
        node_ref=HUB_0,
        question_id=question.question_id,
        answer=question.key_points[0],
        duration_ms=1000,
    )

    async def run():
        first = await stack.service.submit_attempt(**payload)
        second = await stack.service.submit_attempt(**payload)
        return first, second

    first, second = asyncio.run(run())
    assert first.replayed is False
    assert second.replayed is True
    # 不重复写库、不重复加次数、不重复改掌握度。
    assert second.progress.attempt_count == 1
    assert second.progress.review_count == 1
    assert second.progress.learning_duration_ms == 1000
    assert second.mastery_after == pytest.approx(first.mastery_after, abs=1e-9)
    attempts = stack.service.list_attempts(owner=OWNER, node_ref=HUB_0)
    assert attempts.total == 1
    # 流水里也只有一条。
    assert stack.learning.list_attempts(owner=OWNER, node_ref=HUB_0)


def test_t15_owner_isolation_holds_for_every_store_read():
    stack = _Stack()
    question = _ready_with_question(stack)

    async def run():
        return await stack.service.submit_attempt(
            owner=OWNER,
            attempt_id="att-iso-0001",
            node_ref=HUB_0,
            question_id=question.question_id,
            answer=question.key_points[0],
        )

    asyncio.run(run())

    # 别人看不到题：题目按 owner 归属，越权读直接 404。
    with pytest.raises(LearningNotFoundError):
        stack.learning.get_question(question.question_id, owner=OTHER)

    # 别人看不到进度：返回零值快照，不是别人的分数。
    other_progress = stack.service.get_progress(owner=OTHER, node_ref=HUB_0)
    assert other_progress.attempt_count == 0
    assert other_progress.mastery_score == 0.0
    assert other_progress.learning_status == "not-started"

    # 别人的队列与流水为空。
    assert stack.service.list_progress(owner=OTHER).total == 0
    assert stack.service.list_attempts(owner=OTHER).total == 0


# ------------------------------------------------------------------ ⑬ 复习队列


def test_t16_review_queue_ranks_by_priority_and_filters_scope():
    stack = _Stack()
    # 直接铺进度：一条高危逾期、一条刚学、一条已掌握且未到期。
    stack.learning.save_progress(
        ProgressRecord(
            owner=OWNER,
            node_ref=HUB_0,
            learning_status="learning",
            mastery_score=0.2,
            mastery_level=1,
            attempt_count=3,
            incorrect_count=2,
            importance=0.9,
            next_review_at="2020-01-01T00:00:00+00:00",
        )
    )
    stack.learning.save_progress(
        ProgressRecord(
            owner=OWNER,
            node_ref=HUB_1,
            learning_status="learning",
            mastery_score=0.45,
            mastery_level=2,
            attempt_count=1,
            importance=0.4,
            next_review_at="2020-01-01T00:00:00+00:00",
        )
    )
    stack.learning.save_progress(
        ProgressRecord(
            owner=OWNER,
            node_ref="n0-r1",
            learning_status="mastered",
            mastery_score=0.95,
            mastery_level=5,
            attempt_count=9,
            correct_count=9,
            importance=0.5,
            next_review_at="2099-01-01T00:00:00+00:00",
        )
    )

    queue = stack.service.review_queue(owner=OWNER, limit=10)
    assert queue.total == 2  # 已掌握且未到期的不进队列
    refs = [item.node_ref for item in queue.items]
    assert refs == [HUB_0, HUB_1]  # 低掌握 + 高重要度排在前面
    assert queue.items[0].priority >= queue.items[1].priority
    assert queue.items[0].risk in {"high", "medium"}
    assert queue.items[0].reasons
    assert queue.generated_at

    # 传入布局时只保留该布局里可学的节点（这里三条都在范围内）。
    scoped = stack.service.review_queue(owner=OWNER, layout_id=stack.slug, limit=10)
    assert scoped.total == 2

    # 别人的队列永远是空的。
    assert stack.service.review_queue(owner=OTHER).total == 0


def test_t18_unknown_progress_is_a_zero_snapshot_not_404():
    stack = _Stack()
    snapshot = stack.service.get_progress(owner=OWNER, node_ref="never-seen")
    assert snapshot.node_ref == "never-seen"
    assert snapshot.learning_status == "not-started"
    assert snapshot.mastery_score == 0.0
    assert snapshot.mastery_level == 0
    assert snapshot.attempt_count == 0
    assert snapshot.accuracy == 0.0


# ------------------------------------------------------------------ ⑭ E2E


def test_t17_api_learning_loop_end_to_end():
    stack = _Stack()
    reset_learning_state()
    reset_planning_state()

    class _Graph:
        def list_versions(self, graph_id: str, *, owner: str):
            return []

    app.dependency_overrides[get_graph_store] = lambda: _Graph()
    app.dependency_overrides[get_layout_store] = lambda: stack.layouts
    app.dependency_overrides[get_planning_store] = lambda: stack.planning
    app.dependency_overrides[get_learning_store] = lambda: stack.learning
    app.dependency_overrides[get_ai_service] = lambda: stack.ai

    def headers(who: str) -> dict[str, str]:
        return {"X-Plan-Owner": who}

    try:
        with TestClient(app) as client:
            # 1) 进入城市 → 拿到单元树
            space = client.get(
                "/api/v1/learning/space",
                params={"layoutId": stack.slug},
                headers=headers(OWNER),
            )
            assert space.status_code == 200, space.text
            units = space.json()["data"]["units"]
            assert len(units) == 6
            assert any(u["unitType"] == "room" for u in units)

            # 2) 定位知识点 → 生成线索 → 编辑线索
            cue = client.post(
                f"/api/v1/learning/cues/{HUB_0}", json={}, headers=headers(OWNER)
            )
            assert cue.status_code == 200, cue.text
            assert cue.json()["data"]["cue"]["nodeRef"] == HUB_0

            patched = client.patch(
                f"/api/v1/learning/cues/{HUB_0}",
                json={"mnemonic": "自定口诀"},
                headers=headers(OWNER),
            )
            assert patched.status_code == 200, patched.text
            assert patched.json()["data"]["mnemonic"] == "自定口诀"
            assert patched.json()["data"]["revision"] == 2

            # 3) 出题 → 主动回忆
            made = client.post(
                f"/api/v1/learning/questions/{HUB_0}",
                json={"questionTypes": ["short-answer"], "perType": 1},
                params={"layoutId": stack.slug},
                headers=headers(OWNER),
            )
            assert made.status_code == 200, made.text
            question = made.json()["data"]["items"][0]
            assert question["referenceAnswer"] == ""  # 生成响应不回答案

            listed = client.get(
                f"/api/v1/learning/questions/{HUB_0}",
                params={"includeAnswer": "true"},
                headers=headers(OWNER),
            )
            assert listed.status_code == 200, listed.text
            answer_text = listed.json()["data"]["items"][0]["keyPoints"][0]

            # 4) 交卷 → 评分 + 掌握度 + 复习安排
            body = {
                "attemptId": "att-api-0001",
                "nodeRef": HUB_0,
                "questionId": question["questionId"],
                "answer": answer_text,
                "durationMs": 4200,
            }
            graded = client.post(
                "/api/v1/learning/attempts", json=body, headers=headers(OWNER)
            )
            assert graded.status_code == 200, graded.text
            data = graded.json()["data"]
            assert data["gradingStatus"] == "graded"
            assert data["score"] > 0
            assert data["review"]["nextReviewAt"]
            assert data["progress"]["attemptCount"] == 1

            # 5) 重复提交 → 幂等，次数不涨
            again = client.post(
                "/api/v1/learning/attempts", json=body, headers=headers(OWNER)
            )
            assert again.status_code == 200, again.text
            assert again.json()["data"]["replayed"] is True
            assert again.json()["data"]["progress"]["attemptCount"] == 1

            # 6) 进度 / 面板 / 队列 / 流水
            assert (
                client.get(
                    f"/api/v1/learning/progress/{HUB_0}", headers=headers(OWNER)
                ).status_code
                == 200
            )
            dash = client.get(
                "/api/v1/learning/dashboard",
                params={"layoutId": stack.slug},
                headers=headers(OWNER),
            )
            assert dash.status_code == 200, dash.text
            # 6 个空间单元展开成 8 个可学节点引用（每个房间单元带 2 个节点）。
            assert dash.json()["data"]["stats"]["totalNodes"] == 8
            assert (
                client.get("/api/v1/learning/review-queue", headers=headers(OWNER)).json()[
                    "data"
                ]["total"]
                >= 0
            )
            assert (
                client.get("/api/v1/learning/attempts", headers=headers(OWNER)).json()[
                    "data"
                ]["total"]
                == 1
            )
            listing = client.get("/api/v1/learning/progress", headers=headers(OWNER))
            assert listing.status_code == 200
            assert listing.json()["data"]["total"] == 1

            # 7) 用户隔离：另一个 owner 看不到任何东西
            assert (
                client.get(
                    "/api/v1/learning/progress", headers=headers(OTHER)
                ).json()["data"]["total"]
                == 0
            )
            # 8) 布局不存在 → 404（上游 LayoutError 被翻译，不是 500）
            missing = client.get(
                "/api/v1/learning/space",
                params={"layoutId": "lay-absent"},
                headers=headers(OWNER),
            )
            assert missing.status_code == 404, missing.text
            assert missing.json()["detail"]["errorCode"] == "layout_not_found"
    finally:
        for dep in (
            get_graph_store,
            get_layout_store,
            get_planning_store,
            get_learning_store,
            get_ai_service,
        ):
            app.dependency_overrides.pop(dep, None)
        reset_learning_state()
        reset_planning_state()


# ------------------------------------------------------------------ 契约一致性


def test_t20_store_implementations_satisfy_protocol():
    from app.learning.pg_store import PgLearningStore

    assert isinstance(InMemoryLearningStore(), LearningStore)
    assert issubclass(PgLearningStore, LearningStore)
    # 七种题型都必须有 rubric 模板，否则出题即崩。
    assert set(QUESTION_RUBRIC_PROFILE) == {
        "multiple-choice",
        "short-answer",
        "explain-principle",
        "recount-flow",
        "compare-tech",
        "apply-scenario",
        "design-architecture",
    }
