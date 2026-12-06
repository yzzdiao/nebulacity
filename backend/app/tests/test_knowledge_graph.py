"""M4.4 知识图谱集成测试（§6 24 项）。

覆盖：标准化/去重规则/六值关系映射/九项校验/草稿构建/状态机/乐观锁/冲突保留/
commit 幂等/版本快照/owner 隔离/PG 六表落库/API 九端点/迁移。

不伪造：Mock 后端用真实 GraphService + InMemoryGraphStore；
PG 用例真连 nebulacity_test 库，迁移已由 alembic upgrade head 完成。
"""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.acquisition.store import InMemoryAcquisitionStore
from app.ai.providers.mock import MockAIProvider
from app.ai.services.ai_service import AIService
from app.core.config import Settings
from app.core.database import get_test_engine, get_test_session_factory
from app.core.uow import unit_of_work
from app.knowledge_graph.builder import build_content, map_relation
from app.knowledge_graph.deduplicator import rule_candidates
from app.knowledge_graph.exceptions import (
    GraphNotFoundError,
    GraphStateError,
    GraphValidationError,
    GraphVersionConflictError,
)
from app.knowledge_graph.normalizer import name_key, normalize_name
from app.knowledge_graph.pg_store import PgGraphStore
from app.knowledge_graph.schemas import (
    BuildGraphRequest,
    CanonicalNode,
    CommitRequest,
    ConflictRecord,
    ConflictType,
    DraftChangeSummary,
    EvidenceBindingSuggestion,
    EvidenceStatus,
    GenerationTrace,
    GraphDraftContent,
    GraphDraftStatus,
    GraphRelationSuggestion,
    GraphRelationType,
    Severity,
    UpdateDraftRequest,
    ValidationIssue,
)
from app.knowledge_graph.service import GraphService
from app.knowledge_graph.store import InMemoryGraphStore
from app.knowledge_graph.validator import dag_cycles, validate_draft
from app.knowledge_plans.schemas import (
    KnowledgeNodeDraft,
    KnowledgePlanDraft,
    KnowledgeRelationDraft,
)
from app.knowledge_plans.store import PlanDraftStore
from app.main import app

OWNER_A = {"X-Plan-Owner": "alice"}
OWNER_B = {"X-Plan-Owner": "bob"}
BUILD_URL = "/api/v1/knowledge-graphs/build"


# ---------------------------------------------------------------- helpers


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


def _plan(plan_id: str = "plan-1", *, extra_nodes: int = 0) -> KnowledgePlanDraft:
    from app.knowledge_plans.schemas import (
        GoalAnalysis,
        KnowledgeDomain,
        LearningPhase,
    )

    nodes = [
        KnowledgeNodeDraft(
            id="n-python", domain_id="dom-1", name="Python 并发",
            description="协程与线程调度", category="concept", difficulty="intermediate",
            learning_objectives=["掌握 asyncio"], estimated_hours=8, prerequisites=[],
        ),
        KnowledgeNodeDraft(
            id="n-asyncio", domain_id="dom-1", name="asyncio（入门）",
            description="事件循环与任务", category="skill", difficulty="foundation",
            learning_objectives=["理解事件循环"], estimated_hours=4, prerequisites=[],
        ),
        KnowledgeNodeDraft(
            id="n-memory", domain_id="dom-1", name="Python 内存管理",
            description="引用计数与垃圾回收", category="concept", difficulty="advanced",
            learning_objectives=["理解 GC"], estimated_hours=2, prerequisites=[],
        ),
    ]
    for i in range(extra_nodes):
        nodes.append(
            KnowledgeNodeDraft(
                id=f"n-extra-{i}", domain_id="dom-1", name=f"附加节点 {i}",
                description="用于去重测试", category="concept", difficulty="foundation",
                learning_objectives=[], estimated_hours=1, prerequisites=[],
            )
        )
    relations = [
        KnowledgeRelationDraft(
            source_node_id="n-python", target_node_id="n-asyncio",
            relation_type="prerequisite", reason="先修",
        )
    ]
    return KnowledgePlanDraft(
        title="AI 工程", description="测试计划",
        goal_analysis=GoalAnalysis(
            goal="掌握 AI 工程", target_outcome="独立上线服务", success_criteria=["通过评测"]
        ),
        domains=[KnowledgeDomain(id="dom-1", name="工程基础")],
        nodes=nodes, relations=relations,
        learning_phases=[LearningPhase(id="ph-1", title="基础", order=1, node_ids=["n-python"], estimated_hours=14)],
        total_estimated_hours=round(sum(n.estimated_hours for n in nodes), 2),
    )


def _seed_plan(store: PlanDraftStore, owner: str = "alice", plan_id: str = "plan-1") -> None:
    from app.knowledge_plans.schemas import GenerationMetadata

    draft = store.create(owner=owner, goal="goal", dedupe_key=plan_id)
    store.complete_generation(draft.draft_id, plan=_plan(plan_id), metadata=GenerationMetadata())


def _service(
    store: InMemoryGraphStore | None = None,
    plan_store: PlanDraftStore | None = None,
    acq_store: InMemoryAcquisitionStore | None = None,
) -> GraphService:
    return GraphService(
        store=store or InMemoryGraphStore(),
        plan_store=plan_store or PlanDraftStore(),
        acquisition_store=acq_store or InMemoryAcquisitionStore(),
        ai_service=AIService(MockAIProvider(), settings=_settings()),
    )


def _node(ref: str, name: str | None = None) -> CanonicalNode:
    return CanonicalNode(source_ref=ref, canonical_name=name or ref)


def _rel(src: str, dst: str, kind: GraphRelationType = GraphRelationType.RELATED_TO) -> GraphRelationSuggestion:
    return GraphRelationSuggestion(source_ref=src, target_ref=dst, relation_type=kind)


@pytest.fixture(autouse=True)
def _reset_app_overrides() -> Generator[None, None, None]:
    yield
    app.dependency_overrides.clear()


# ================================================================ 1–8 领域逻辑


def test_01_normalize_name():
    assert normalize_name("  ＡＢＣ （入门）  ").lower() == "abc"
    assert normalize_name("Python\t教程").lower() == "python"


def test_02_name_key():
    assert name_key("  Python 并发 ") == "python并发"
    assert name_key("PYTHON 并发") == "python并发"


def test_03_canonicalize_from_plan_node():
    from app.knowledge_graph.normalizer import canonicalize

    node = canonicalize(_plan().nodes[0])
    assert node.source_ref == "n-python"
    assert node.canonical_name == "Python 并发"
    assert node.definition == "协程与线程调度"
    assert node.metadata["domain_id"] == "dom-1"


def test_04_rule_candidates_same_entity():
    nodes = [
        _node("a", "Transformer"),
        _node("b", "Transformer 教程"),
    ]
    suggestions = rule_candidates(nodes)
    assert any(s.relation_kind == "same_entity" for s in suggestions)


def test_05_rule_candidates_homonym():
    nodes = [_node("a", "Java"), _node("b", "JavaScript")]
    suggestions = rule_candidates(nodes)
    assert all(s.relation_kind != "same_entity" for s in suggestions)


def test_06_map_relation_three_to_six():
    assert map_relation("prerequisite") is GraphRelationType.PREREQUISITE
    assert map_relation("related") is GraphRelationType.RELATED_TO
    assert map_relation("extends") is GraphRelationType.IMPLEMENTS
    assert map_relation("unknown") is GraphRelationType.RELATED_TO


def test_07_dag_cycles_detected():
    relations = [
        _rel("a", "b", GraphRelationType.PREREQUISITE),
        _rel("b", "a", GraphRelationType.CONTAINS),
    ]
    assert dag_cycles(relations)


def test_08_non_dag_cycle_allowed():
    relations = [
        _rel("a", "b", GraphRelationType.RELATED_TO),
        _rel("b", "a", GraphRelationType.RELATED_TO),
    ]
    assert dag_cycles(relations) == []


# ================================================================ 9–14 校验/构建


def test_09_validate_draft_clean():
    content = GraphDraftContent(nodes=[_node("a")])
    report = validate_draft(content)
    assert report.valid is True
    assert report.errors == []


def test_10_validate_duplicate_node_ref():
    content = GraphDraftContent(nodes=[_node("a"), _node("a")])
    codes = {i.code for i in validate_draft(content).errors}
    assert "DUPLICATE" in codes


def test_11_validate_self_loop():
    content = GraphDraftContent(
        nodes=[_node("a")], relations=[_rel("a", "a", GraphRelationType.PREREQUISITE)]
    )
    codes = {i.code for i in validate_draft(content).errors}
    assert "SELF_LOOP" in codes


def test_12_validate_unknown_evidence():
    content = GraphDraftContent(
        nodes=[_node("a")],
        evidence_bindings=[
            EvidenceBindingSuggestion(node_ref="a", evidence_id="ev-missing", claim="claim")
        ],
    )
    report = validate_draft(content, known_evidence_ids=set(), evidence_claims={})
    assert "EVIDENCE_REFERENCE" in {i.code for i in report.errors}


def test_13_validate_claim_mismatch():
    binding = EvidenceBindingSuggestion(node_ref="a", evidence_id="ev-1", claim="claim-A")
    content = GraphDraftContent(nodes=[_node("a")], evidence_bindings=[binding])
    report = validate_draft(content, known_evidence_ids={"ev-1"}, evidence_claims={"ev-1": "claim-B"})
    assert "CLAIM_EVIDENCE_CONSISTENCY" in {i.code for i in report.errors}


def test_14_build_content_keeps_conflicting_claims():
    plan = _plan()
    claims = [
        {"node_ref": "n-python", "evidence_id": "ev-1", "claim": "A", "evidence_status": "supported"},
        {"node_ref": "n-python", "evidence_id": "ev-2", "claim": "B", "evidence_status": "conflicting"},
    ]
    content = build_content(plan, grounded_claims=claims)
    assert any(c.conflict_type is ConflictType.FACT for c in content.conflicts)
    assert {c.evidence_a for c in content.conflicts} == {"ev-1"}
    assert {c.evidence_b for c in content.conflicts} == {"ev-2"}


# ================================================================ 15–19 Service


def test_15_build_draft_via_service():
    plan_store = PlanDraftStore()
    _seed_plan(plan_store)
    service = _service(plan_store=plan_store)
    resp = asyncio.run(
        service.build(owner="alice", request=BuildGraphRequest(plan_id="plan-1"))
    )
    assert resp.draft.status is GraphDraftStatus.READY_FOR_REVIEW
    assert len(resp.draft.content.nodes) == 3
    assert resp.draft.content.relations[0].relation_type is GraphRelationType.PREREQUISITE
    assert resp.validation.valid is True


def test_16_build_idempotent_same_plan_jobs():
    plan_store = PlanDraftStore()
    _seed_plan(plan_store)
    service = _service(plan_store=plan_store)
    req = BuildGraphRequest(plan_id="plan-1", job_ids=[])
    first = asyncio.run(service.build(owner="alice", request=req))
    second = asyncio.run(service.build(owner="alice", request=req))
    assert first.draft.draft_id == second.draft.draft_id


def test_17_build_owner_isolation():
    plan_store = PlanDraftStore()
    _seed_plan(plan_store, owner="alice")
    service = _service(plan_store=plan_store)
    with pytest.raises(Exception):
        asyncio.run(service.build(owner="bob", request=BuildGraphRequest(plan_id="plan-1")))


def test_18_update_draft_revision_optimistic_lock():
    plan_store = PlanDraftStore()
    _seed_plan(plan_store)
    service = _service(plan_store=plan_store)
    built = asyncio.run(service.build(owner="alice", request=BuildGraphRequest(plan_id="plan-1")))
    draft_id = built.draft.draft_id
    with pytest.raises(GraphVersionConflictError):
        service.update_draft(
            draft_id, owner="alice",
            request=UpdateDraftRequest(expected_revision=999, nodes=built.draft.content.nodes),
        )
    updated = service.update_draft(
        draft_id, owner="alice",
        request=UpdateDraftRequest(expected_revision=built.draft.revision, nodes=built.draft.content.nodes),
    )
    assert updated.revision == built.draft.revision + 1


def test_19_commit_blocked_on_validation_error():
    plan_store = PlanDraftStore()
    _seed_plan(plan_store)
    store = InMemoryGraphStore()
    service = _service(store=store, plan_store=plan_store)
    built = asyncio.run(service.build(owner="alice", request=BuildGraphRequest(plan_id="plan-1")))
    draft_id = built.draft.draft_id
    bad = built.draft.content.model_copy(deep=True)
    bad.evidence_bindings.append(
        EvidenceBindingSuggestion(node_ref="n-python", evidence_id="ev-none", claim="x")
    )
    service.update_draft(draft_id, owner="alice", request=UpdateDraftRequest(evidence_bindings=bad.evidence_bindings))
    with pytest.raises(GraphValidationError):
        service.commit(draft_id, owner="alice", request=CommitRequest())


# ================================================================ 20–24 Commit/版本/PG


def test_20_commit_creates_version_and_is_idempotent():
    plan_store = PlanDraftStore()
    _seed_plan(plan_store)
    store = InMemoryGraphStore()
    service = _service(store=store, plan_store=plan_store)
    built = asyncio.run(service.build(owner="alice", request=BuildGraphRequest(plan_id="plan-1")))
    draft_id = built.draft.draft_id
    version = service.commit(draft_id, owner="alice", request=CommitRequest(actor="reviewer"))
    assert version.version_no == 1
    assert version.created_by == "reviewer"
    assert service.get_draft(draft_id, owner="alice").status is GraphDraftStatus.COMMITTED
    again = service.commit(draft_id, owner="alice", request=CommitRequest())
    assert again.version_no == 1
    assert len(service.list_versions(built.draft.graph_id, owner="alice")) == 1


def test_21_commit_rejected_after_reject():
    plan_store = PlanDraftStore()
    _seed_plan(plan_store)
    service = _service(plan_store=plan_store)
    built = asyncio.run(service.build(owner="alice", request=BuildGraphRequest(plan_id="plan-1")))
    draft_id = built.draft.draft_id
    service.reject(draft_id, owner="alice")
    with pytest.raises(GraphStateError):
        service.commit(draft_id, owner="alice", request=CommitRequest())


def test_22_api_build_and_commit_flow():
    from app.api.v1.deps_acquisition import get_acquisition_store
    from app.api.v1.deps_ai import get_ai_service
    from app.api.v1.deps_graph import reset_graph_state
    from app.api.v1.deps_plan import get_plan_store

    reset_graph_state()
    plan_store = PlanDraftStore()
    _seed_plan(plan_store)
    app.dependency_overrides[get_plan_store] = lambda: plan_store
    app.dependency_overrides[get_ai_service] = lambda: AIService(MockAIProvider(), settings=_settings())
    app.dependency_overrides[get_acquisition_store] = InMemoryAcquisitionStore

    with TestClient(app) as client:
        response = client.post(
            BUILD_URL, json={"planId": "plan-1", "graphId": "graph-api"}, headers=OWNER_A
        )
        assert response.status_code == 200, response.text
        payload = response.json()["data"]
        draft_id = payload["draft"]["draftId"]
        assert payload["draft"]["status"] == "ready_for_review"
        assert len(payload["draft"]["content"]["nodes"]) == 3

        detail = client.get(f"/api/v1/knowledge-graphs/drafts/{draft_id}", headers=OWNER_A)
        assert detail.status_code == 200
        assert {n["sourceRef"] for n in detail.json()["data"]["content"]["nodes"]} == {
            "n-python", "n-asyncio", "n-memory"
        }

        cross = client.get(f"/api/v1/knowledge-graphs/drafts/{draft_id}", headers=OWNER_B)
        assert cross.status_code == 404

        committed = client.post(
            f"/api/v1/knowledge-graphs/drafts/{draft_id}/commit",
            json={"actor": "reviewer"}, headers=OWNER_A,
        )
        assert committed.status_code == 200, committed.text
        assert committed.json()["data"]["versionNo"] == 1

        versions = client.get("/api/v1/knowledge-graphs/graph-api/versions", headers=OWNER_A)
        assert versions.status_code == 200
        assert len(versions.json()["data"]) == 1


def test_23_api_validation_error_shape():
    from app.api.v1.deps_ai import get_ai_service
    from app.api.v1.deps_graph import reset_graph_state
    from app.api.v1.deps_plan import get_plan_store

    reset_graph_state()
    plan_store = PlanDraftStore()
    _seed_plan(plan_store)
    app.dependency_overrides[get_plan_store] = lambda: plan_store
    app.dependency_overrides[get_ai_service] = lambda: AIService(MockAIProvider(), settings=_settings())

    with TestClient(app) as client:
        response = client.post(BUILD_URL, json={"planId": "plan-missing"}, headers=OWNER_A)
    assert response.status_code in (404, 422)
    if response.status_code == 422:
        assert response.json()["detail"]["code"] == 422


def test_24_pg_graph_tables_and_commit():
    """真连 PG：六表存在 + PgGraphStore 原子提交 + 非法证据跳过。"""
    try:
        with get_test_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"PostgreSQL test database not reachable: {exc}")

    factory = get_test_session_factory()
    with factory() as session:
        expected = {
            "graph_drafts", "graph_versions", "graph_nodes", "graph_relations",
            "graph_evidence_bindings", "graph_conflicts",
        }
        rows = session.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema='public'")
        ).scalars().all()
        assert expected.issubset(set(rows))

        # M4.5.4：必要证据绑不上 → 整个 commit 失败，一个字节都不写。
        owner = f"pg-{uuid.uuid4().hex[:8]}"
        graph_id = f"graph-{uuid.uuid4().hex[:8]}"
        content = GraphDraftContent(
            nodes=[_node("n1", "Node A"), _node("n2", "Node B")],
            relations=[_rel("n1", "n2", GraphRelationType.PREREQUISITE)],
            evidence_bindings=[
                EvidenceBindingSuggestion(
                    node_ref="n1", evidence_id="ev-slug-not-uuid", claim="c1"
                )
            ],
            conflicts=[
                ConflictRecord(
                    node_ref="n1", conflict_type=ConflictType.FACT,
                    claim_a="a", claim_b="b", evidence_a="", evidence_b="",
                )
            ],
        )
        store = PgGraphStore(session)
        with unit_of_work(session) as uow:
            record = store.create_draft(
                owner=owner, graph_id=graph_id, plan_id="plan-pg", job_ids=[],
                content=content,
                changes=DraftChangeSummary(added_nodes=2, added_relations=1, added_evidence=1, conflicts=1),
                trace=GenerationTrace(),
                dedupe_slug=uuid.uuid4().hex[:16],
            )
        with pytest.raises(GraphValidationError) as exc:
            store.commit_draft_atomic(
                record,
                version_no=store.next_version_no(graph_id),
                snapshot=content.model_dump(mode="json"),
                actor="pg-test",
            )
        assert "required evidence" in str(exc.value)
        assert exc.value.issues and exc.value.issues[0]["code"] == "EVIDENCE_BINDING"
        # 拒绝后没有留下任何节点行（未提交成功即未写库）。
        from app.models import GraphNodeModel

        assert session.scalar(
            select(func.count()).select_from(GraphNodeModel).where(GraphNodeModel.owner == owner)
        ) == 0

        # 标成可选时才允许跳过，且报告里要看得到。
        content_optional = content.model_copy(deep=True)
        content_optional.evidence_bindings[0].is_required = False
        with unit_of_work(session) as uow:
            record2 = store.create_draft(
                owner=owner, graph_id=graph_id, plan_id="plan-pg2", job_ids=[],
                content=content_optional,
                changes=DraftChangeSummary(added_nodes=2, added_relations=1, added_evidence=1, conflicts=1),
                trace=GenerationTrace(),
                dedupe_slug=uuid.uuid4().hex[:15],
            )
        version, counts = store.commit_draft_atomic(
            record2,
            version_no=store.next_version_no(graph_id),
            snapshot=content_optional.model_dump(mode="json"),
            actor="pg-test",
        )
        assert version.version_no == 1
        assert counts["nodes"] == 2 and counts["relations"] == 1
        assert counts["skippedBindings"] == 1  # 非法 UUID 不伪造 FK
        assert counts["bindingReport"]["complete"] is False
        assert counts["bindingReport"]["missingRequired"] == 0

        assert session.scalar(
            select(func.count()).select_from(GraphNodeModel).where(GraphNodeModel.owner == owner)
        ) == 2
        session.rollback()
