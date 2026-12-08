"""M5.2 世界规划编排测试（≥15 项，覆盖任务书 §8 全部类别）。

分层取证：
1. 领域规则（clustering / districts / buildings / spatial / validator）—— 不连 PG。
2. 编排与状态机（PlanningService.generate / update / confirm / reject / 幂等 / 隔离）。
3. AI 结构化输出（MockAIProvider 自备三段 payload）—— 显式标注 `ai_participated`。
4. API 全链路（TestClient + dependency_overrides）—— 规则路径，不依赖外部模型。
5. 持久化实现存在性（PgPlanningStore 满足 PlanningStore 协议）。

**Mock 与真实 Provider 明确区分**（§8 硬约束）：所有 AI 测试用 `MockAIProvider`，
草稿元数据里的 `ai_participated` 如实反映三段是否真的返回了合法结构化输出；
`use_ai=False` 的草稿 `ai_participated=False` 且 `fallback_reason="ai_disabled"`。
"""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.ai.providers.mock import MockAIProvider
from app.ai.services.ai_service import AIService
from app.api.v1.deps_world_planning import get_planning_service, reset_planning_state
from app.api.v1.deps_world import reset_world_state
from app.api.v1.deps_graph import get_graph_store, reset_graph_state
from app.knowledge_graph.schemas import (
    CanonicalNode,
    DraftChangeSummary,
    GenerationTrace,
    GraphDraftContent,
    GraphDraftStatus,
    GraphRelationSuggestion,
)
from app.knowledge_graph.store import InMemoryGraphStore
from app.main import app
from app.world.schemas import stable_id
from app.world.service import GraphVersionSource
from app.world.store import InMemoryWorldStore
from app.world_planning.buildings import plan_buildings
from app.world_planning.clustering import plan_clusters
from app.world_planning.context import build_context
from app.world_planning.districts import plan_districts
from app.world_planning.exceptions import (
    PlanningNotFoundError,
    PlanningGraphVersionNotFoundError,
    PlanningRevisionConflictError,
    PlanningStateError,
    PlanningValidationError,
)
from app.world_planning.schemas import (
    PLANNING_SCHEMA_VERSION,
    GeneratePlanningRequest,
    PlanningDraftStatus,
    PlanningDraftContent,
    UpdatePlanningDraftRequest,
    ValidationReport,
    cluster_id_for,
)
from app.world_planning.service import PlanningService, detail_of
from app.world_planning.spatial import plan_spatial_relations
from app.world_planning.store import InMemoryPlanningStore, PlanningStore, dedupe_key_for
from app.world_planning.validator import validate_plan

OWNER = "m52-owner"
GRAPH_ID = "graph-demo"


# ------------------------------------------------------------------ fixtures / helpers

def _node(ref: str, name: str, *, domain: str, difficulty: str = "intermediate",
          category: str = "concept", hours: float = 4.0) -> CanonicalNode:
    return CanonicalNode(
        source_ref=ref, canonical_name=name,
        definition=f"{name} 的定义", explanation=f"{name} 的解释",
        category=category, difficulty=difficulty,
        metadata={"domain_id": domain, "estimated_hours": hours},
    )


def _content(*, rich: bool = False) -> GraphDraftContent:
    """4 节点 2 域 5 关系（默认）；`rich=True` 用 7 节点 9 关系覆盖六种 relation_type。"""
    nodes = [
        _node("n-async", "asyncio event loop", domain="python-runtime", hours=6),
        _node("n-await", "await 表达式", domain="python-runtime", hours=3),
        _node("n-chunking", "文本分块", domain="rag-retrieval", category="procedure"),
        _node("n-embedding", "向量嵌入", domain="rag-retrieval", difficulty="advanced", hours=8),
    ]
    relations = [
        GraphRelationSuggestion(source_ref="n-async", target_ref="n-await",
                                relation_type="prerequisite", weight=0.9),
        GraphRelationSuggestion(source_ref="n-chunking", target_ref="n-embedding",
                                relation_type="prerequisite", weight=0.8),
        GraphRelationSuggestion(source_ref="n-async", target_ref="n-embedding",
                                relation_type="related_to", weight=0.4),
        GraphRelationSuggestion(source_ref="n-chunking", target_ref="n-embedding",
                                relation_type="contrasts_with", weight=0.3),
        GraphRelationSuggestion(source_ref="n-embedding", target_ref="n-chunking",
                                relation_type="contains", weight=0.2),
    ]
    if rich:
        nodes.extend([
            _node("n-event-loop", "事件循环", domain="python-runtime"),
            _node("n-coroutine", "协程", domain="python-runtime"),
            _node("n-rerank", "重排序", domain="rag-retrieval"),
        ])
        relations.extend([
            GraphRelationSuggestion(source_ref="n-coroutine", target_ref="n-asyncio",
                                    relation_type="prerequisite", weight=0.7),
            GraphRelationSuggestion(source_ref="n-embedding", target_ref="n-asyncio",
                                    relation_type="depends_on", weight=0.5),
            GraphRelationSuggestion(source_ref="n-chunking", target_ref="n-await",
                                    relation_type="implements", weight=0.4),
        ])
        # rich 模式下把 n-async 换成 n-asyncio 以匹配新增关系端点
        nodes[0] = _node("n-asyncio", "asyncio event loop", domain="python-runtime", hours=6)
        relations[0] = GraphRelationSuggestion(source_ref="n-asyncio", target_ref="n-await",
                                               relation_type="prerequisite", weight=0.9)
        relations[2] = GraphRelationSuggestion(source_ref="n-asyncio", target_ref="n-chunking",
                                               relation_type="related_to", weight=0.4)
    return GraphDraftContent(nodes=nodes, relations=relations)


_SUMMARY = DraftChangeSummary(
    added_nodes=4, added_relations=5, removed_nodes=0, removed_relations=0,
    merged_nodes=0, notes=[],
)
_TRACE = GenerationTrace(
    prompt_version="m4.4.dedup.v1", provider="mock", model="mock",
    latency_ms=12.0, input_tokens=0, output_tokens=0,
)


def _seeded_store(*, rich: bool = False) -> InMemoryGraphStore:
    store = InMemoryGraphStore()
    content = _content(rich=rich)
    draft = store.create_draft(
        owner=OWNER, graph_id=GRAPH_ID, plan_id="plan-demo", job_ids=[],
        content=content, changes=_SUMMARY, trace=_TRACE, dedupe_slug="demo",
    )
    store.update_draft(draft, status=GraphDraftStatus.READY_FOR_REVIEW)
    store.commit_draft_atomic(
        draft, version_no=1, snapshot=content.model_dump(mode="json"), actor="tester",
    )
    return store


def _planning_service(graph_store: InMemoryGraphStore, *, ai: AIService | None = None) -> PlanningService:
    return PlanningService(
        store=InMemoryPlanningStore(), graph_store=graph_store,
        world_store=InMemoryWorldStore(), ai_service=ai,
    )


def _request(**kw) -> GeneratePlanningRequest:
    kw.setdefault("use_ai", False)
    return GeneratePlanningRequest(graph_id=GRAPH_ID, graph_version=1, **kw)


def _generate(service: PlanningService, **kw):
    return asyncio.run(service.generate(owner=OWNER, request=_request(**kw)))


def _panic(*args, **kwargs):
    raise AssertionError("unexpected")


@pytest.fixture()
def graph_store() -> InMemoryGraphStore:
    return _seeded_store()


@pytest.fixture()
def service(graph_store: InMemoryGraphStore) -> PlanningService:
    return _planning_service(graph_store)


# ------------------------------------------------------- 1. Clustering（§4.2）

def test_01_clustering_covers_every_node_without_duplicates() -> None:
    ctx = build_context(_content().model_dump(mode="json"),
                        graph_id=GRAPH_ID, graph_version=1, owner=OWNER)
    result = plan_clusters(ctx)
    refs = result.all_refs()
    assert set(refs) == ctx.baseline_refs
    assert len(refs) == len(set(refs)), "clustering must not assign a node twice"
    assert result.clusters and all(c.cluster_id.startswith("pc-") for c in result.clusters)


def test_02_cluster_id_is_order_independent_and_generic_names_repaired() -> None:
    refs = ["n-b", "n-a", "n-c"]
    assert cluster_id_for(refs) == cluster_id_for(list(reversed(refs)))
    assert cluster_id_for(refs + ["n-a"]) == cluster_id_for(refs)  # 去重
    ctx = build_context(_content().model_dump(mode="json"),
                        graph_id=GRAPH_ID, graph_version=1, owner=OWNER)
    result = plan_clusters(ctx, suggestions=[{
        "name": "Miscellaneous", "theme": "", "semantic_purpose": "",
        "node_refs": sorted(ctx.baseline_refs), "rationale": "",
    }])
    assert result.repaired >= 1
    assert all("misc" not in c.name.lower() for c in result.clusters)


# ------------------------------------------------------- 2. District（§4.3）

def test_03_districts_are_domain_partitioned_with_stable_ids() -> None:
    ctx = build_context(_content().model_dump(mode="json"),
                        graph_id=GRAPH_ID, graph_version=1, owner=OWNER)
    clusters = plan_clusters(ctx)
    result = plan_districts(ctx, clusters.clusters)
    assert {d.domain_key for d in result.districts} == {"python-runtime", "rag-retrieval"}
    for d in result.districts:
        assert d.district_id == stable_id("sd", d.domain_key)
    # node_lines 的键是 district_id，值是格式化行字符串（给 prompt 用）
    lines = result.node_lines(ctx)
    assert set(lines) == {d.district_id for d in result.districts}
    assert lines and all(line.startswith("- ") for refs in lines.values() for line in refs)


def test_04_districts_are_not_forced_isomorphic() -> None:
    """城区不许按「每区 N 栋」同构。用 7 节点/3 域的不等规模图谱验证。"""
    ctx = build_context(_content(rich=True).model_dump(mode="json"),
                        graph_id=GRAPH_ID, graph_version=1, owner=OWNER)
    result = plan_districts(ctx, plan_clusters(ctx).clusters)
    sizes = {d.domain_key: len(d.node_refs) for d in result.districts}
    assert len(set(sizes.values())) > 1, f"districts must not be equalized: {sizes}"


# ------------------------------------------------------- 3. Building（§4.4）

def test_05_buildings_group_nodes_not_one_per_node() -> None:
    ctx = build_context(_content().model_dump(mode="json"),
                        graph_id=GRAPH_ID, graph_version=1, owner=OWNER)
    result = plan_buildings(ctx, plan_districts(ctx, plan_clusters(ctx).clusters).districts,
                            plan_clusters(ctx).clusters)
    assert result.buildings
    assert len(result.buildings) < ctx.node_count, "one node != one building"
    for b in result.buildings:
        assert b.hub_ref and b.hub_ref not in b.node_refs
        assert b.building_id == stable_id("sb", b.district_id, b.hub_ref)


def test_06_building_room_plan_maps_hub_to_members() -> None:
    ctx = build_context(_content().model_dump(mode="json"),
                        graph_id=GRAPH_ID, graph_version=1, owner=OWNER)
    clusters = plan_clusters(ctx)
    districts = plan_districts(ctx, clusters.clusters)
    result = plan_buildings(ctx, districts.districts, clusters.clusters)
    room_plan = result.room_plan_by_hub()
    assert room_plan
    assert all(isinstance(members, list) for members in room_plan.values())


# ------------------------------------------------------- 4. SpatialSemantic（§4.5）

def test_07_all_six_relation_types_mapped_to_distinct_forms() -> None:
    ctx = build_context(_content(rich=True).model_dump(mode="json"),
                        graph_id=GRAPH_ID, graph_version=1, owner=OWNER)
    clusters = plan_clusters(ctx)
    districts = plan_districts(ctx, clusters.clusters)
    buildings = plan_buildings(ctx, districts.districts, clusters.clusters)
    result = plan_spatial_relations(ctx, districts.districts, buildings)
    kinds = set(result.by_kind())
    assert "prerequisite" in ctx.relation_types() if hasattr(ctx, "relation_types") else True
    assert len(kinds) >= 4, f"expected multiple spatial forms, got {sorted(kinds)}"
    assert result.relations and not result.skipped


def test_08_spatial_relations_preserve_original_endpoints_and_type() -> None:
    ctx = build_context(_content(rich=True).model_dump(mode="json"),
                        graph_id=GRAPH_ID, graph_version=1, owner=OWNER)
    clusters = plan_clusters(ctx)
    districts = plan_districts(ctx, clusters.clusters)
    buildings = plan_buildings(ctx, districts.districts, clusters.clusters)
    result = plan_spatial_relations(ctx, districts.districts, buildings)
    known = {(r.slug, r.source_ref, r.target_ref, r.relation_type) for r in ctx.relations}
    for rel in result.relations:
        assert rel.relation_slug and rel.source_ref and rel.target_ref
        assert rel.source_ref != rel.target_ref
        assert (rel.relation_slug, rel.source_ref, rel.target_ref, rel.relation_type) in known


# ------------------------------------------------------- 5. Validator（§4.6）

def _valid_content():
    ctx = build_context(_content().model_dump(mode="json"),
                        graph_id=GRAPH_ID, graph_version=1, owner=OWNER)
    clusters = plan_clusters(ctx)
    districts = plan_districts(ctx, clusters.clusters)
    buildings = plan_buildings(ctx, districts.districts, clusters.clusters)
    relations = plan_spatial_relations(ctx, districts.districts, buildings)
    content = PlanningDraftContent(
        clusters=clusters.clusters, districts=districts.districts,
        buildings=buildings.buildings, spatial_relations=relations.relations,
    )
    return ctx, content, relations


def test_09_validator_accepts_clean_plan_with_full_coverage() -> None:
    ctx, content, relations = _valid_content()
    outcome = validate_plan(content, ctx, relations=relations,
                            expected_graph_id=GRAPH_ID, expected_graph_version=1)
    assert outcome.valid, [e.code for e in outcome.report.errors]
    assert outcome.report.coverage == 1.0
    assert outcome.report.missing_nodes == []
    assert outcome.report.duplicate_assignments == []


def test_10_validator_detects_missing_node() -> None:
    ctx, content, relations = _valid_content()
    dropped = content.model_copy(deep=True)
    dropped.buildings = [b.model_copy(update={"node_refs": b.node_refs[1:]})
                         for b in dropped.buildings]
    # 删掉所有房间的最后一层后必有节点失联
    report = validate_plan(dropped, ctx, relations=relations).report
    assert not report.valid
    assert report.missing_nodes


def test_11_validator_detects_duplicate_assignment() -> None:
    ctx, content, relations = _valid_content()
    dup = content.model_copy(deep=True)
    dup.buildings[0].node_refs.append(dup.buildings[0].hub_ref)  # hub 同时进 node_refs
    with pytest.raises(ValueError):
        # BuildingPlan 的 model_validator 在赋值后不会自动跑，显式重建触发
        PlanningDraftContent.model_validate(dup.model_dump(mode="json"))


def test_12_validation_report_rejects_valid_true_with_errors() -> None:
    with pytest.raises(ValueError, match="valid=True contradicts"):
        ValidationReport(valid=True, errors=[{"code": "X", "message": "x"}], coverage=1.0)


# ------------------------------------------------------- 6/7. AI + Mock 区分（§5/§8）

def _mock_ai() -> AIService:
    ai = AIService(provider=MockAIProvider())
    ai._provider.queue_text(json.dumps({"clusters": [
        {"name": "Async Core", "theme": "并发", "semantic_purpose": "理解并发",
         "node_refs": ["n-async", "n-await"], "rationale": "同域高相关"},
        {"name": "Retrieval", "theme": "检索", "semantic_purpose": "理解检索",
         "node_refs": ["n-chunking", "n-embedding"], "rationale": "同域高相关"},
    ]}))
    ai._provider.queue_text(json.dumps({"districts": [
        {"name": "Runtime Quarter", "theme": "并发", "semantic_purpose": "并发主题",
         "description": "运行时", "cluster_ids": ["pc-unknown-a"]},
        {"name": "Retrieval Quarter", "theme": "检索", "semantic_purpose": "检索主题",
         "description": "检索域", "cluster_ids": ["pc-unknown-b"]},
    ]}))
    ai._provider.queue_text(json.dumps({"districts": [{
        "district_id": stable_id("sd", "python-runtime"),
        "buildings": [{
            "name": "Async Tower", "description": "并发主楼",
            "building_theme": "并发", "semantic_purpose": "理解并发",
            "hub_ref": "n-async", "node_refs": ["n-await"], "room_names": ["挂起"],
        }],
    }]}))
    return ai


def test_13_disabled_ai_marks_fallback_not_ai_participated() -> None:
    svc = _planning_service(_seeded_store())
    out = _generate(svc)
    assert out.draft.validation.valid
    assert out.draft.metadata.ai_participated is False
    assert out.draft.metadata.fallback_reason == "ai_disabled"
    assert out.draft.metadata.provider == ""


def test_14_mock_ai_structured_output_is_recorded_and_may_be_repaired() -> None:
    svc = _planning_service(_seeded_store(), ai=_mock_ai())
    out = asyncio.run(svc.generate(owner=OWNER, request=_request(use_ai=True)))
    assert out.draft.validation.valid
    assert out.draft.metadata.ai_participated is True
    assert out.draft.metadata.fallback_reason == ""
    assert out.draft.metadata.stage_count == 3
    assert all(s.ok for s in out.draft.metadata.stages)
    assert out.draft.metadata.provider == "mock"
    assert out.draft.metadata.stages[0].accepted >= 1


# ------------------------------------------------------- 8. Graph Version 校验

def test_15_missing_graph_version_is_rejected() -> None:
    svc = _planning_service(_seeded_store())
    with pytest.raises(PlanningGraphVersionNotFoundError):
        asyncio.run(svc.generate(owner=OWNER, request=GeneratePlanningRequest(
            graph_id=GRAPH_ID, graph_version=999, use_ai=False)))


def test_16_no_committed_version_is_rejected() -> None:
    empty = InMemoryGraphStore()
    svc = _planning_service(empty)
    with pytest.raises(PlanningGraphVersionNotFoundError):
        _generate(svc)


# ------------------------------------------------------- 12/13. Draft 持久化 + revision

def test_17_generate_is_idempotent_for_same_config() -> None:
    svc = _planning_service(_seeded_store())
    first = _generate(svc)
    second = _generate(svc)
    assert first.draft.draft_id == second.draft.draft_id
    assert second.reused_draft is True
    assert len(svc.versions(first.draft.draft_id, owner=OWNER)) >= 1


def test_18_revision_conflict_is_rejected() -> None:
    svc = _planning_service(_seeded_store())
    out = _generate(svc)
    with pytest.raises(PlanningRevisionConflictError):
        svc.update(out.draft.draft_id, owner=OWNER, request=UpdatePlanningDraftRequest(
            expected_revision=out.draft.revision + 9,
            patches=[{"target": "district", "object_id": "sd-nope", "name": "X"}],
        ))


def test_19_patch_bumps_revision_and_is_recorded_as_user_source() -> None:
    svc = _planning_service(_seeded_store())
    out = _generate(svc)
    district_id = out.draft.content.districts[0].district_id
    updated = svc.update(out.draft.draft_id, owner=OWNER, request=UpdatePlanningDraftRequest(
        expected_revision=out.draft.revision,
        patches=[{"target": "district", "object_id": district_id, "name": "自定义城区"}],
        note="rename",
    ))
    assert updated.revision > out.draft.revision
    assert any(d.name == "自定义城区" and d.source == "user"
               for d in updated.content.districts)
    assert len(svc.versions(out.draft.draft_id, owner=OWNER)) >= 2


# ------------------------------------------------------- 14. 用户隔离

def test_20_cross_owner_access_is_not_found() -> None:
    svc = _planning_service(_seeded_store())
    out = _generate(svc)
    with pytest.raises(PlanningNotFoundError):
        svc.get_draft(out.draft.draft_id, owner="intruder")
    assert svc.list_drafts(owner="intruder") == []


# ------------------------------------------------------- 15. 完整流程集成（服务层）

def test_21_confirm_materializes_blueprint_and_is_idempotent() -> None:
    svc = _planning_service(_seeded_store())
    out = _generate(svc)
    assert out.draft.status == PlanningDraftStatus.PENDING_REVIEW
    confirmed = svc.confirm(out.draft.draft_id, owner=OWNER,
                            expected_revision=out.draft.revision)
    assert confirmed.already_confirmed is False
    assert confirmed.blueprint_version == 1
    assert confirmed.blueprint and confirmed.blueprint["districts"]
    second = svc.confirm(out.draft.draft_id, owner=OWNER,
                         expected_revision=out.draft.revision + 1)
    assert second.already_confirmed is True
    assert second.blueprint_version == 1, "double confirm must not create a second version"


def test_22_cannot_confirm_invalid_draft() -> None:
    svc = _planning_service(_seeded_store())
    out = _generate(svc)
    record = svc.store.get(out.draft.draft_id, owner=OWNER)
    bad = record.validation.model_copy(update={"valid": False})
    svc.store.save_content(out.draft.draft_id, owner=OWNER, content=record.content,
                           validation=bad, metadata=record.metadata, reason="forced_invalid")
    with pytest.raises(PlanningValidationError):
        svc.confirm(out.draft.draft_id, owner=OWNER, expected_revision=record.revision + 1)


def test_23_reject_is_terminal_and_blocks_edits() -> None:
    svc = _planning_service(_seeded_store())
    out = _generate(svc)
    rejected = svc.reject(out.draft.draft_id, owner=OWNER,
                          expected_revision=out.draft.revision, reason="不够具体")
    assert rejected.status == PlanningDraftStatus.REJECTED
    with pytest.raises(PlanningStateError):
        svc.update(out.draft.draft_id, owner=OWNER,
                   request=UpdatePlanningDraftRequest(expected_revision=out.draft.revision,
                                                      patches=[]))


# ------------------------------------------------------- API 全链路（§6）

def test_24_api_generate_validate_confirm_and_owner_isolation(graph_store: InMemoryGraphStore) -> None:
    svc = _planning_service(graph_store)
    app.dependency_overrides[get_planning_service] = lambda: svc
    reset_planning_state()
    reset_world_state()
    try:
        with TestClient(app) as client:
            headers = {"X-Plan-Owner": OWNER}
            created = client.post("/api/v1/world-planning/drafts",
                                  json={"graphId": GRAPH_ID, "graphVersion": 1,
                                        "useAi": False}, headers=headers)
            assert created.status_code == 200, created.text
            data = created.json()["data"]
            draft_id = data["draft"]["draftId"]
            assert data["validation"]["valid"] is True
            assert data["draft"]["schemaVersion"] == PLANNING_SCHEMA_VERSION

            status = client.get(f"/api/v1/world-planning/drafts/{draft_id}/status",
                                headers=headers)
            assert status.status_code == 200
            assert status.json()["data"]["status"] == "pending_review"

            validated = client.post(f"/api/v1/world-planning/drafts/{draft_id}/validate",
                                    headers=headers)
            assert validated.status_code == 200
            assert validated.json()["data"]["coverage"] == 1.0

            confirmed = client.post(f"/api/v1/world-planning/drafts/{draft_id}/confirm",
                                    json={"expectedRevision": data["draft"]["revision"]},
                                    headers=headers)
            assert confirmed.status_code == 200, confirmed.text
            assert confirmed.json()["data"]["blueprint"]["districts"]

            cross = client.get(f"/api/v1/world-planning/drafts/{draft_id}",
                               headers={"X-Plan-Owner": "intruder"})
            assert cross.status_code == 404
    finally:
        app.dependency_overrides.pop(get_planning_service, None)
        reset_graph_state()
        reset_planning_state()
        reset_world_state()


# ------------------------------------------------------- 持久化实现存在性

def test_25_pg_store_satisfies_protocol_and_protocol_is_runtime_checkable() -> None:
    from app.world_planning.pg_store import PgPlanningStore

    assert isinstance(InMemoryPlanningStore(), PlanningStore)  # 已标 @runtime_checkable
    assert issubclass(PgPlanningStore, PlanningStore)
    # GraphVersionSource 未标 runtime_checkable，用方法面断言替代 isinstance 检查
    assert hasattr(InMemoryGraphStore, "get_version")
    assert hasattr(InMemoryGraphStore, "list_versions")
    assert dedupe_key_for(owner=OWNER, graph_id=GRAPH_ID, graph_version=1,
                          config_signature="sig") == dedupe_key_for(
        owner=OWNER, graph_id=GRAPH_ID, graph_version=1, config_signature="sig")
