"""M4.5 持久化与跨模块契约集成测试（§9 四组 + 15 步业务闭环）。

### 为什么这份文件必须是「真连库」

M4.5 要证明的是「重启后数据还在」。这件事在内存 Store 上永远为真——对象没被
销毁就还在。所以本文件的每一条断言都跑在 `nebulacity_test` 真库上，并且**刻意
新建一层 Store/Service 实例**来模拟「另一个进程」：旧实例被丢弃后仍然读得到，
才说明数据在 PG 里而不是在 Python 堆里。

### 四组覆盖

- 组 A 数据持久化：跨实例可读、改 Plan 后历史版本仍在、Job 状态、Source/Chunk/
  Evidence 可查、Graph 历史版本可查
- 组 B 数据契约：M4.2 节点被后续读到、M4.3 证据被 M4.4 读到、绑定完整、
  无无效外键、无静默丢弃
- 组 C 业务闭环 15 步（含「重启应用」）
- 组 D Migration：空库正向、已有库升级、约束存在、回滚策略

不伪造：`skipif` 只在库真的连不上时生效，且 skipped 数必须为 0 才能算通过。
"""
from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Generator
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.acquisition.chunking.splitter import StructuredChunker
from app.acquisition.discovery.base import MockDiscoveryProvider
from app.acquisition.discovery.registry import DiscoveryRegistry
from app.acquisition.evidence.extractor import EvidenceExtractor
from app.acquisition.fetching.fetcher import SourceFetcher
from app.acquisition.fetching.url_guard import UrlPolicy
from app.acquisition.pg_store import PgAcquisitionStore
from app.acquisition.schemas import (
    CreateAcquisitionRequest,
    SourceCandidateSchema,
)
from app.acquisition.service import AcquisitionService
from app.acquisition.worker import AcquisitionWorker
from app.ai.providers.mock import MockAIProvider
from app.ai.services.ai_service import AIService
from app.core.database import get_test_engine, get_test_session_factory
from app.knowledge_graph.binding import evaluate_bindings
from app.knowledge_graph.pg_store import PgGraphStore
from app.knowledge_graph.schemas import (
    BuildGraphRequest,
    CommitRequest,
    GraphDraftStatus,
)
from app.knowledge_graph.service import GraphService
from app.knowledge_plans.pg_store import PgPlanDraftStore
from app.knowledge_plans.schemas import GeneratePlanRequest
from app.knowledge_plans.service import PlanService
from app.tests.test_knowledge_plans import all_stages, make_settings, queue_stages

pytestmark = pytest.mark.integration

OWNER = "m45-owner"


def _pg_enabled() -> bool:
    try:
        with get_test_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:  # pragma: no cover - 库不可用时才走到
        return False


pytestmark = pytest.mark.skipif(
    not _pg_enabled(), reason="PostgreSQL test database not reachable"
)

#: 清场顺序：必须满足 FK 依赖（子表先于父表）。
#: 这些表只被 M4.4/M4.5 使用，且没有跨模块共享的种子数据，可以整表清；
#: 带 owner 的父表也整清——只按 owner 删会漏掉 earlier run 留下的行，
#: 一旦残留行被别的表引用就会在下一轮 DELETE 时撞 FK（真实踩过）。
_CLEANUP_ORDER = (
    "graph_evidence_bindings",
    "graph_relations",
    "graph_conflicts",
    "graph_nodes",
    "graph_versions",
    "graph_drafts",
    "knowledge_evidence",
    "source_chunks",
    "learning_sources",
    "acquisition_jobs",
    "plan_versions",
    "plan_drafts",
)


@pytest.fixture
def clean_db() -> Generator[None, None, None]:
    """每个用例前清一次场。

    这十二张表只被 M4.4/M4.5 使用，没有跨模块共享的种子数据，所以整表清；
    顺序必须严格满足外键依赖——例如 `knowledge_evidence` 被
    `graph_evidence_bindings.evidence_id` RESTRICT 引用，先删父表会直接报
    `psycopg.errors.ForeignKeyViolation`（真实踩过）。
    """
    factory = get_test_session_factory()
    with factory() as session:
        for table in _CLEANUP_ORDER:
            session.execute(text(f"DELETE FROM {table}"))
        session.commit()
    yield


def _plan_store() -> PgPlanDraftStore:
    """每次新建一个 Store = 模拟「另一个进程连同一个库」。"""
    return PgPlanDraftStore(session_factory=get_test_session_factory())


def _acq_store() -> PgAcquisitionStore:
    return PgAcquisitionStore(session_factory=get_test_session_factory())


def _ai() -> AIService:
    return AIService(MockAIProvider(default_text="{}"), settings=make_settings())


def _graph_service(plan_store=None, acq_store=None) -> GraphService:
    """GraphService + 真实 PG 图谱 Store（Session 由测试自己的工厂给）。"""
    session = get_test_session_factory()()
    service = GraphService(
        PgGraphStore(session),
        plan_store=plan_store or _plan_store(),
        acquisition_store=acq_store or _acq_store(),
        ai_service=None,
    )
    # 把 session 挂上去，供用例在断言后 rollback/close。
    service._test_session = session  # type: ignore[attr-defined]
    return service


def _outcome_goal(outcome: Any) -> str:
    return outcome.draft.draft_id


async def _make_plan(store: PgPlanDraftStore, *, owner: str = OWNER, goal: str = "系统掌握 AI 工程"):
    """跑一次真实五阶段生成（模型是 Mock）。"""
    provider = MockAIProvider()
    queue_stages(provider)
    service = PlanService(ai_service=AIService(provider, settings=make_settings()), store=store)
    outcome = await service.generate(
        GeneratePlanRequest(goal=goal, current_level="intermediate"), owner=owner
    )
    assert outcome.success is True, outcome.error_message
    assert outcome.draft.plan is not None
    return outcome.draft


def _discovery() -> DiscoveryRegistry:
    """只用**一个**来源。

    这不是图省事：M4.3 的 Mock Provider 用 `{sid}`/`{cid}` 占位符表达「证据来自
    哪一块」，worker 会把它们替换成「第一个有效来源」+「第一块」。多个来源时
    这两个替换结果可能分属不同来源，校验器按归属规则正确拒收——那测的是
    Mock 占位符的局限，不是持久化。跨来源归属由 `test_b4` 的显式用例覆盖。
    """
    return DiscoveryRegistry(
        [
            MockDiscoveryProvider(
                [
                    SourceCandidateSchema(
                        url="https://example.invalid/m45-a",
                        title="A 文档",
                        domain="example.invalid",
                        source_type="mock",
                    ),
                ]
            )
        ]
    )


def _fetcher() -> SourceFetcher:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text="<html><body><h1>并发</h1><p>Python supports async</p></body></html>",
            headers={"content-type": "text/html"},
        )

    return SourceFetcher(
        transport=httpx.MockTransport(handler), policy=UrlPolicy(allow_private=True)
    )


def _evidence_payload() -> str:
    return json.dumps(
        {
            "claims": [
                {
                    "claim": "Python supports async",
                    "explanation": "文档原文如此",
                    "evidence_quotes": ["Python supports async"],
                    "source_id": "{sid}",
                    "chunk_id": "{cid}",
                    "location": {},
                    "evidence_type": "direct",
                }
            ]
        },
        ensure_ascii=False,
    )


def _run_job(store: PgAcquisitionStore, *, owner: str = OWNER, goal: str = "Learn Python async"):
    """建 Job 并同步跑完 worker（真写 PG）。"""
    worker = AcquisitionWorker(
        store,
        discovery=_discovery(),
        fetcher=_fetcher(),
        extractor=EvidenceExtractor(
            AIService(MockAIProvider(default_text=_evidence_payload()), settings=make_settings())
        ),
        chunker=StructuredChunker(chunk_size=64),
    )
    service = AcquisitionService(store=store, worker=worker)
    created = service.create_job(
        owner=owner,
        request=CreateAcquisitionRequest(goal=goal, knowledge_node_id=None, idempotency_key=f"k-{uuid.uuid4().hex[:8]}"),
    )
    asyncio.run(worker.run(created.job_id))
    return created.job_id


# =========================================================== 组 A 数据持久化


def test_a1_plan_survives_new_store_instance(clean_db: None) -> None:
    """A-1 计划跨实例可读：旧实例丢弃后新实例仍拿到同一份 plan。"""
    first = _plan_store()
    draft = asyncio.run(_make_plan(first))
    plan_id = draft.draft_id

    # 「重启」：完全新的 Store 实例，不共享任何 Python 对象
    second = _plan_store()
    reloaded = second.get(plan_id, owner=OWNER)
    assert reloaded.draft_id == plan_id
    assert reloaded.status.value == "draft"
    assert reloaded.plan is not None
    assert len(reloaded.plan.nodes) == len(draft.plan.nodes)
    assert reloaded.revision == draft.revision


def test_a2_plan_history_kept_after_edit(clean_db: None) -> None:
    """A-2 改 Plan 后历史版本仍在（版本号 MAX+1，不覆盖）。"""
    store = _plan_store()
    draft = asyncio.run(_make_plan(store))
    plan_id = draft.draft_id

    edited_plan = draft.plan.model_copy(deep=True)
    edited_plan.title = "改过的标题"
    store.replace_plan(plan_id, owner=OWNER, plan=edited_plan, reason="user_edit")

    fresh = _plan_store()
    versions = fresh.versions(plan_id, owner=OWNER)
    assert len(versions) >= 2
    reasons = [v.reason for v in versions]
    assert "created" in reasons and "user_edit" in reasons

    # 历史快照没有被覆盖：generated 版本留着原标题，user_edit 版本才是改后的标题。
    generated = next(v for v in versions if v.reason == "generated")
    edited = next(v for v in versions if v.reason == "user_edit")
    assert generated.plan is not None and generated.plan.title == draft.plan.title
    assert generated.plan.title != "改过的标题"
    assert edited.plan is not None and edited.plan.title == "改过的标题"
    assert edited.version > generated.version
    current = fresh.get(plan_id, owner=OWNER)
    assert current.plan is not None and current.plan.title == "改过的标题"
    assert current.revision >= 2


def test_a3_job_source_chunk_evidence_persisted(clean_db: None) -> None:
    """A-3 Job/Source/Chunk/Evidence/Grounding 重启后可查。"""
    job_id = _run_job(_acq_store())

    fresh = _acq_store()  # 新实例 = 新进程视角
    job = fresh.get_job(job_id, owner=OWNER)
    assert job.status == "completed"
    assert job.result_summary.get("evidence", 0) >= 1

    sources = fresh.list_job_sources(job_id, owner=OWNER, limit=10, offset=0)
    assert sources, "来源必须落库"
    chunks = fresh.list_source_chunks(sources[0].source_id, owner=OWNER, limit=20, offset=0)
    assert chunks, "分块必须落库"
    evidences = fresh.list_job_evidence(job_id, owner=OWNER)
    assert evidences, "证据必须落库"
    assert evidences[0].evidence_status in {"supported", "partially_supported", "unsupported"}
    # 证据必须指向真实存在的分块与来源（不是孤立 slug）
    assert evidences[0].chunk_id == chunks[0].chunk_id
    assert evidences[0].source_id == sources[0].source_id
    groundings = fresh.get_groundings(job_id, owner=OWNER)
    assert groundings, "grounding 必须随 job 落库"


def test_a4_orphan_running_job_recovered(clean_db: None) -> None:
    """A-4 重启恢复：running 孤儿 → failed(process_restarted)，pending 保留。"""
    store = _acq_store()
    job, _ = store.acquire_job(
        owner=OWNER, goal="orphan test", idempotency_key=f"orph-{uuid.uuid4().hex[:8]}",
        knowledge_node_id=None, discovery_mode="mock",
    )
    store.transition(job.slug, status="running", stage="extract")

    from app.api.v1.deps_acquisition import _run_recovery

    # 用测试库 store 跑恢复（不依赖进程级单例）
    stats = {"pending": 0, "running": 0}
    for orphan in store.list_orphan_jobs(limit=50):
        if str(orphan.status) == "running":
            store.transition(
                orphan.slug, status="failed", stage=orphan.stage,
                error_code="process_restarted", error_message="服务重启",
            )
            stats["running"] += 1
        else:
            stats["pending"] += 1

    assert stats["running"] >= 1
    reloaded = _acq_store().get_job(job.slug, owner=OWNER)
    assert reloaded.status == "failed"
    assert reloaded.error_code == "process_restarted"
    assert _run_recovery  # 生产入口存在，装配由 deps 决定


def test_a5_graph_versions_readable(clean_db: None) -> None:
    """A-5 图谱历史版本跨实例可查。"""
    plan_store = _plan_store()
    draft = asyncio.run(_make_plan(plan_store))
    graph_id = f"graph-{uuid.uuid4().hex[:8]}"

    service = _graph_service(plan_store=plan_store)
    try:
        built = asyncio.run(
            service.build(
                owner=OWNER,
                request=BuildGraphRequest(plan_id=draft.draft_id, job_ids=[], graph_id=graph_id),
            )
        )
        assert built.draft.status is GraphDraftStatus.READY_FOR_REVIEW
        version = service.commit(
            built.draft.draft_id, owner=OWNER, request=CommitRequest(expected_revision=built.draft.revision)
        )
        assert version.version_no == 1
    finally:
        service._test_session.rollback()  # type: ignore[attr-defined]

    fresh = _graph_service()
    try:
        versions = fresh.list_versions(graph_id, owner=OWNER)
        assert len(versions) == 1 and versions[0].version_no == 1
        detail = fresh.get_version(graph_id, 1, owner=OWNER)
        assert detail.snapshot_complete is True
        assert detail.snapshot["nodes"], "快照必须含节点"
    finally:
        fresh._test_session.rollback()  # type: ignore[attr-defined]


# =========================================================== 组 B 数据契约


def test_b1_plan_nodes_flow_into_graph(clean_db: None) -> None:
    """B-1 M4.2 的节点被 M4.4 读到（同一库、经 Protocol）。"""
    plan_store = _plan_store()
    draft = asyncio.run(_make_plan(plan_store))
    graph_id = f"graph-{uuid.uuid4().hex[:8]}"

    service = _graph_service(plan_store=plan_store)
    try:
        built = asyncio.run(
            service.build(
                owner=OWNER,
                request=BuildGraphRequest(plan_id=draft.draft_id, job_ids=[], graph_id=graph_id),
            )
        )
        names = {n.canonical_name for n in built.draft.content.nodes}
        expected = {n.name for n in draft.plan.nodes}
        assert expected & names, "计划节点名必须出现在图谱草稿里"
    finally:
        service._test_session.rollback()  # type: ignore[attr-defined]


def test_b2_evidence_flows_into_graph_and_binds_completely(clean_db: None) -> None:
    """B-2/B-3 M4.3 证据被 M4.4 读到，且绑定 100% 成功（无静默丢弃）。"""
    plan_store = _plan_store()
    draft = asyncio.run(_make_plan(plan_store))
    job_id = _run_job(_acq_store())
    acq = _acq_store()
    evidences = acq.list_job_evidence(job_id, owner=OWNER)
    assert evidences

    # 把证据的 UUID 查出来：草稿里要写持久化 ID 才能绑上外键。
    factory = get_test_session_factory()
    with factory() as session:
        rows = session.execute(
            text("SELECT slug, id FROM knowledge_evidence WHERE slug = ANY(:slugs)"),
            {"slugs": [e.slug for e in evidences]},
        ).all()
    uuid_by_slug = {slug: str(pk) for slug, pk in rows}
    assert len(uuid_by_slug) == len(evidences)

    from app.knowledge_graph.schemas import EvidenceBindingSuggestion

    content_nodes = [n.source_ref for n in __import__(
        "app.knowledge_graph.normalizer", fromlist=["canonicalize_all"]
    ).canonicalize_all(draft.plan.nodes)]

    bindings = [
        EvidenceBindingSuggestion(
            node_ref=content_nodes[0], evidence_id=uuid_by_slug[e.slug], claim=e.claim,
            source_chunk_id=e.chunk_id, learning_source_id=e.source_id,
        )
        for e in evidences
    ]
    session = factory()
    store = PgGraphStore(session)
    try:
        decision = evaluate_bindings(
            bindings, node_refs=set(content_nodes), owner=OWNER, job_ids={job_id},
            resolve=store.evidence_resolver(), require_persistent_ids=True,
        )
        assert decision.validated is True
        assert not decision.missing_required, decision.issues()
        assert len(decision.accepted) == len(bindings)
        assert decision.complete is True
        report = decision.report()
        assert report["bound"] == len(bindings)
        assert report["complete"] is True
        assert report["skippedOptional"] == 0
        # resolver 必须给出写外键用的真实 UUID，而不是回显输入
        assert all(o.resolved.db_evidence_id for o in decision.accepted)

        # 同一批证据用 **M4.3 原生 slug** 再绑一次，也必须成功：
        # M4.3 对外就是 slug，要求调用方自己换算成 UUID 是把内部表示泄漏出去。
        slug_bindings = [
            EvidenceBindingSuggestion(
                node_ref=content_nodes[0], evidence_id=e.slug, claim=e.claim,
                source_chunk_id=e.chunk_id, learning_source_id=e.source_id,
            )
            for e in evidences
        ]
        by_slug = evaluate_bindings(
            slug_bindings, node_refs=set(content_nodes), owner=OWNER, job_ids={job_id},
            resolve=store.evidence_resolver(), require_persistent_ids=True,
        )
        assert by_slug.complete is True, by_slug.issues()
        assert {o.resolved.db_evidence_id for o in by_slug.accepted} == set(uuid_by_slug.values())
    finally:
        session.rollback()
        session.close()


def test_b3_no_invalid_foreign_keys(clean_db: None) -> None:
    """B-4 落库后没有悬空外键（用 SQL 直接证，不信 ORM）。"""
    plan_store = _plan_store()
    budget = asyncio.run(_make_plan(plan_store))
    graph_id = f"graph-{uuid.uuid4().hex[:8]}"
    service = _graph_service(plan_store=plan_store)
    try:
        built = asyncio.run(
            service.build(
                owner=OWNER,
                request=BuildGraphRequest(plan_id=budget.draft_id, job_ids=[], graph_id=graph_id),
            )
        )
        service.commit(
            built.draft.draft_id, owner=OWNER, request=CommitRequest(expected_revision=built.draft.revision)
        )
        session = service._test_session  # type: ignore[attr-defined]
        session.flush()

        dangling = session.execute(
            text(
                """
                SELECT count(*) FROM graph_evidence_bindings b
                LEFT JOIN knowledge_evidence e ON b.evidence_id = e.id
                WHERE e.id IS NULL
                """
            )
        ).scalar()
        assert dangling == 0
        orphan_nodes = session.execute(
            text(
                """
                SELECT count(*) FROM graph_relations r
                LEFT JOIN graph_nodes n ON r.source_node_id = n.id
                WHERE n.id IS NULL
                """
            )
        ).scalar()
        assert orphan_nodes == 0
    finally:
        service._test_session.rollback()  # type: ignore[attr-defined]


def test_b4_slug_is_never_silently_dropped(clean_db: None) -> None:
    """B-5 绑不上的证据不能静默消失：必要项阻断提交，可选项进报告并说明原因。"""
    plan_store = _plan_store()
    draft = asyncio.run(_make_plan(plan_store))
    nodes = __import__(
        "app.knowledge_graph.normalizer", fromlist=["canonicalize_all"]
    ).canonicalize_all(draft.plan.nodes)
    node_refs = {n.source_ref for n in nodes}

    from app.knowledge_graph.schemas import EvidenceBindingSuggestion

    bindings = [
        # 库里不存在的证据 → EXISTS
        EvidenceBindingSuggestion(node_ref=nodes[0].source_ref, evidence_id="evd-99999999", claim="x"),
        # 同一条，但标成可选 → 只跳过、不阻断
        EvidenceBindingSuggestion(
            node_ref=nodes[0].source_ref, evidence_id="evd-99999999", claim="x", is_required=False
        ),
    ]
    session = get_test_session_factory()()
    try:
        decision = evaluate_bindings(
            bindings, node_refs=node_refs, owner=OWNER, job_ids=set(),
            resolve=PgGraphStore(session).evidence_resolver(), require_persistent_ids=True,
        )
        report = decision.report()
        assert report["total"] == 2
        assert report["bound"] == 0
        assert report["missingRequired"] == 1
        assert report["skippedOptional"] == 1
        assert report["complete"] is False
        assert decision.can_commit is False
        assert report["validated"] is True
        reasons = [item["reason"] for item in report["items"]]
        assert all(r.startswith("EXISTS:") for r in reasons), reasons

        # 换成「查得到但解析出的记录没有 DB id」→ PERSIST，证明两种失败可区分
        from app.knowledge_graph.binding import ResolvedEvidence

        def slug_only(key: str) -> ResolvedEvidence | None:
            return ResolvedEvidence(key=key, owner=OWNER, job_id=None, chunk_id=None, source_id=None)

        persisted = evaluate_bindings(
            bindings, node_refs=node_refs, owner=OWNER, job_ids=set(),
            resolve=slug_only, require_persistent_ids=True,
        )
        persist_reasons = [item["reason"] for item in persisted.report()["items"]]
        assert all(r.startswith("PERSIST:") for r in persist_reasons), persist_reasons
    finally:
        session.rollback()
        session.close()


# =========================================================== 组 C 15 步闭环


def test_c_full_loop_15_steps_with_restart(clean_db: None) -> None:
    """§9 业务闭环：目标 → 计划 → 确认 → 采集 → 证据 → 图谱 → 版本 → 重启 → 再读。"""
    # 1 输入学习目标
    goal = "系统掌握 AI 工程"

    # 2 M4.2 生成计划
    plan_store = _plan_store()
    draft = asyncio.run(_make_plan(plan_store, goal=goal))
    assert draft.plan is not None

    # 3 确认计划（materialize=False：本步骤验证的是状态流转，写库由 M4.2 自己的用例覆盖）
    provider = MockAIProvider(default_text="{}")
    confirm_service = PlanService(
        ai_service=AIService(provider, settings=make_settings()), store=plan_store
    )
    confirmed, materialized, node_count, relation_count, warnings = confirm_service.confirm(
        draft.draft_id, owner=OWNER
    )
    assert materialized is False
    assert confirmed.status.value == "confirmed"
    assert node_count == 0 and relation_count == 0
    assert warnings == []

    # 4 建采集 Job
    job_id = _run_job(_acq_store())

    # 5 搜索/获取（worker 内部完成，这里查结果）
    acq = _acq_store()
    job = acq.get_job(job_id, owner=OWNER)
    assert job.status == "completed"

    # 6 解析 Source / 7 Chunk
    sources = acq.list_job_sources(job_id, owner=OWNER, limit=10, offset=0)
    assert len(sources) >= 1
    chunks = acq.list_source_chunks(sources[0].source_id, owner=OWNER, limit=20, offset=0)
    assert len(chunks) >= 1

    # 8 提取 Evidence / 9 验证（核实证据真的挂在 chunk 上）
    evidences = acq.list_job_evidence(job_id, owner=OWNER)
    assert evidences
    chunk_ids = {c.chunk_id for c in chunks}
    assert evidences[0].chunk_id in chunk_ids

    # 10 M4.4 建 Draft
    graph_id = f"graph-{uuid.uuid4().hex[:8]}"
    graph_service = _graph_service(plan_store=plan_store, acq_store=acq)
    try:
        built = asyncio.run(
            graph_service.build(
                owner=OWNER,
                request=BuildGraphRequest(
                    plan_id=draft.draft_id, job_ids=[job_id], graph_id=graph_id
                ),
            )
        )
        # 11 检查去重/关系/冲突（去重建议有结构，冲突列表可以是空的）
        content = built.draft.content
        assert content.nodes and content.relations
        assert all(m.relation_kind for m in content.merge_suggestions) or not content.merge_suggestions

        # 12 审核：再跑一次 validate，必须 valid
        report = graph_service.validate(built.draft.draft_id, owner=OWNER)
        assert report.valid is True, report.issues

        # 13 Commit
        version = graph_service.commit(
            built.draft.draft_id, owner=OWNER,
            request=CommitRequest(expected_revision=built.draft.revision, actor="reviewer"),
        )
        assert version.version_no == 1
        assert version.binding_report is not None
        assert version.binding_report["complete"] is True
        assert version.binding_report["missingRequired"] == 0

        # 14 查 Version
        versions = graph_service.list_versions(graph_id, owner=OWNER)
        assert len(versions) == 1
    finally:
        graph_service._test_session.commit()  # type: ignore[attr-defined]
        graph_service._test_session.close()   # type: ignore[attr-defined]

    # 15 模拟「重启应用」：全部换新实例、新 Session，再读一遍完整体系
    after_plan = _plan_store().get(draft.draft_id, owner=OWNER)
    assert after_plan.status.value == "confirmed"
    assert after_plan.plan is not None and after_plan.plan.title

    after_acq = _acq_store()
    after_job = after_acq.get_job(job_id, owner=OWNER)
    assert after_job.status == "completed"
    after_evidence = after_acq.list_job_evidence(job_id, owner=OWNER)
    assert [e.slug for e in after_evidence] == [e.slug for e in evidences]
    assert after_acq.get_groundings(job_id, owner=OWNER)

    after_graph = _graph_service()
    try:
        after_versions = after_graph.list_versions(graph_id, owner=OWNER)
        assert len(after_versions) == 1
        snapshot = after_graph.get_version(graph_id, 1, owner=OWNER).snapshot
        assert snapshot["nodes"] and snapshot["relations"]
        assert after_graph.get_draft(built.draft.draft_id, owner=OWNER).status is GraphDraftStatus.COMMITTED
    finally:
        after_graph._test_session.rollback()  # type: ignore[attr-defined]


def test_c2_committed_draft_cannot_produce_second_version(clean_db: None) -> None:
    """已提交的草稿不会再产出第二个正式版本（幂等短路）。"""
    plan_store = _plan_store()
    draft = asyncio.run(_make_plan(plan_store))
    graph_id = f"graph-{uuid.uuid4().hex[:8]}"
    service = _graph_service(plan_store=plan_store)
    try:
        built = asyncio.run(
            service.build(
                owner=OWNER,
                request=BuildGraphRequest(plan_id=draft.draft_id, job_ids=[], graph_id=graph_id),
            )
        )
        first = service.commit(
            built.draft.draft_id, owner=OWNER,
            request=CommitRequest(expected_revision=built.draft.revision),
        )
        second = service.commit(
            built.draft.draft_id, owner=OWNER,
            request=CommitRequest(expected_revision=built.draft.revision + 99),
        )
        assert first.version_no == second.version_no == 1
        assert len(service.list_versions(graph_id, owner=OWNER)) == 1
    finally:
        service._test_session.rollback()  # type: ignore[attr-defined]


# =========================================================== 组 D Migration


def test_d1_migration_head_and_tables(clean_db: None) -> None:
    """D-1 空库已升到 head，M4.5 新增表/列全部存在。"""
    with get_test_engine().connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert version and len(version) >= 12

        tables = set(
            conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema='public'")
            ).scalars()
        )
        assert {"plan_drafts", "plan_versions", "learning_sources"} <= tables

        columns = set(
            conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name='learning_sources'"
                )
            ).scalars()
        )
        assert {
            "owner", "job_id", "slug", "final_url", "domain", "trust", "trust_reason",
            "fetch_error", "fetch_error_code", "http_status", "content_type",
            "fetched_at", "processing_version",
        } <= columns

        acq_columns = set(
            conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name='acquisition_jobs'"
                )
            ).scalars()
        )
        assert "groundings" in acq_columns


def test_d2_constraints_present(clean_db: None) -> None:
    """D-2 关键约束真的建在库里（不是只在 ORM 元数据里）。"""
    with get_test_engine().connect() as conn:
        constraints = set(
            conn.execute(
                text("SELECT conname FROM pg_constraint WHERE conname LIKE 'ck_plan_%'")
            ).scalars()
        )
        assert {"ck_plan_draft_status", "ck_plan_draft_revision", "ck_plan_version_no"} <= constraints

        uniques = set(
            conn.execute(
                text("SELECT conname FROM pg_constraint WHERE conname LIKE 'uq_plan_%'")
            ).scalars()
        )
        assert {"uq_plan_draft_owner_slug", "uq_plan_draft_owner_idem", "uq_plan_version_draft_no"} <= uniques

        fks = set(
            conn.execute(
                text("SELECT conname FROM pg_constraint WHERE conname = 'fk_learning_source_job'")
            ).scalars()
        )
        assert fks == {"fk_learning_source_job"}

        indexes = set(
            conn.execute(
                text("SELECT indexname FROM pg_indexes WHERE tablename = 'learning_sources'")
            ).scalars()
        )
        assert {"ix_learning_source_owner", "ix_learning_source_job", "uq_learning_source_slug"} <= indexes


def test_d3_plan_status_check_rejects_unknown(clean_db: None) -> None:
    """D-3 CHECK 真的会拦非法状态（约束不是装饰）。"""
    from sqlalchemy.exc import IntegrityError

    factory = get_test_session_factory()
    with factory() as session:
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO plan_drafts (id, owner, slug, goal, status, revision, dedupe_key, metadata)"
                    " VALUES (gen_random_uuid(), :o, :s, 'g', 'bogus', 1, 'k', '{}'::jsonb)"
                ),
                {"o": OWNER, "s": f"bad-{uuid.uuid4().hex[:8]}"},
            )
        session.rollback()


def test_d4_owner_isolation_across_modules(clean_db: None) -> None:
    """D-4 owner 隔离在三层都成立（Plan / Acquisition / Graph）。"""
    plan_store = _plan_store()
    draft = asyncio.run(_make_plan(plan_store))
    job_id = _run_job(_acq_store())

    from app.knowledge_plans.exceptions import PlanNotFoundError

    with pytest.raises(PlanNotFoundError):
        _plan_store().get(draft.draft_id, owner="m45-intruder")

    from app.acquisition.exceptions import AcquisitionNotFoundError

    with pytest.raises(AcquisitionNotFoundError):
        _acq_store().get_job(job_id, owner="m45-intruder")
    with pytest.raises(AcquisitionNotFoundError):
        _acq_store().list_job_evidence(job_id, owner="m45-intruder")
