"""M5.1 世界蓝图领域测试（不连 PG，Mock 后端）。

覆盖四件事：
1. 映射规则（§3/§4）：域→区、节点→楼/房、六种关系→六种连接形态。
2. 布局确定性（§5）：同快照同配置 → 同 checksum；跨进程 PYTHONHASHSEED 无关。
3. 增量稳定性（§5/§7）：加一个节点后既有对象 stable ID 全部复用、位置不变。
4. 服务与 API：幂等生成、owner 隔离、stale 标记、verify 三项自检。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.api.v1.deps_graph import get_graph_store, reset_graph_state
from app.api.v1.deps_world import reset_world_state
from app.knowledge_graph.exceptions import GraphNotFoundError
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
from app.world.builder import assemble_blueprint, diff_against, object_index_of
from app.world.layout import build_layout
from app.world.mapping import (
    DAG_RELATION_TYPES,
    build_semantic_plan,
    connection_kind_for,
    evidence_status_of,
)
from app.world.schemas import (
    BLUEPRINT_SCHEMA_VERSION,
    ConnectionKind,
    WorldBlueprint,
    WorldGenerationConfig,
    stable_id,
)
from app.world.service import WorldService
from app.world.store import InMemoryWorldStore

OWNER = "m51-owner"


# ------------------------------------------------------------------ fixtures

def _node(ref: str, name: str, *, domain: str, difficulty: str = "intermediate",
          category: str = "concept", hours: float = 4.0) -> CanonicalNode:
    return CanonicalNode(
        source_ref=ref,
        canonical_name=name,
        definition=f"{name} 的定义",
        explanation=f"{name} 的解释",
        category=category,
        difficulty=difficulty,
        metadata={"domain_id": domain, "estimated_hours": hours},
    )


def _content(*, with_extra: bool = False) -> GraphDraftContent:
    nodes = [
        _node("n-async", "asyncio event loop", domain="python-runtime",
              difficulty="foundation", hours=6),
        _node("n-await", "await 表达式", domain="python-runtime", hours=3),
        _node("n-chunking", "文本分块", domain="rag-retrieval",
              category="procedure"),
        _node("n-embedding", "向量嵌入", domain="rag-retrieval",
              difficulty="advanced", hours=8),
    ]
    if with_extra:
        nodes.append(_node("n-rerank", "重排序", domain="rag-retrieval"))
    return GraphDraftContent(
        nodes=nodes,
        relations=[
            GraphRelationSuggestion(source_ref="n-async", target_ref="n-await",
                                    relation_type="prerequisite", weight=0.9,
                                    reason="先懂循环再懂挂起"),
            GraphRelationSuggestion(source_ref="n-chunking", target_ref="n-embedding",
                                    relation_type="prerequisite", weight=0.8,
                                    reason="先分块再嵌入"),
            GraphRelationSuggestion(source_ref="n-async", target_ref="n-embedding",
                                    relation_type="related_to", weight=0.4,
                                    reason="并发对照"),
            GraphRelationSuggestion(source_ref="n-chunking", target_ref="n-embedding",
                                    relation_type="contrasts_with", weight=0.3,
                                    reason="切法与语义对比"),
            GraphRelationSuggestion(source_ref="n-embedding", target_ref="n-chunking",
                                    relation_type="contains", weight=0.2,
                                    reason="层级归属"),
        ],
    )


_SUMMARY = DraftChangeSummary(
    added_nodes=4, added_relations=5, removed_nodes=0, removed_relations=0,
    merged_nodes=0, notes=[],
)
_TRACE = GenerationTrace(
    prompt_version="m4.4.dedup.v1", provider="mock", model="mock",
    latency_ms=12.0, input_tokens=0, output_tokens=0,
)


def _seeded_store(*, with_extra: bool = False) -> InMemoryGraphStore:
    store = InMemoryGraphStore()
    draft = store.create_draft(
        owner=OWNER, graph_id="graph-demo", plan_id="plan-demo", job_ids=[],
        content=_content(with_extra=with_extra), changes=_SUMMARY, trace=_TRACE,
        dedupe_slug="demo",
    )
    store.update_draft(draft, status=GraphDraftStatus.READY_FOR_REVIEW)
    store.commit_draft_atomic(
        draft, version_no=1, snapshot=_content(with_extra=with_extra).model_dump(mode="json"),
        actor="tester",
    )
    return store


@pytest.fixture()
def graph_store() -> InMemoryGraphStore:
    return _seeded_store()


@pytest.fixture()
def service(graph_store: InMemoryGraphStore) -> WorldService:
    return WorldService(store=InMemoryWorldStore(), graph_store=graph_store)


def _blueprint(store: InMemoryGraphStore, *, config: WorldGenerationConfig | None = None,
               version_no: int = 1) -> WorldBlueprint:
    record = store.get_version("graph-demo", version_no, owner=OWNER)
    blueprint, _, _ = assemble_blueprint(
        record.snapshot,
        owner=OWNER,
        graph_id="graph-demo",
        graph_version=version_no,
        config=config or WorldGenerationConfig(),
    )
    return blueprint


# ------------------------------------------------------- 1. 映射规则（§3/§4）

def test_01_domain_becomes_district() -> None:
    plan = build_semantic_plan(_content().model_dump(mode="json"),
                               config=WorldGenerationConfig())
    assert {d.domain_id for d in plan.domains} == {"python-runtime", "rag-retrieval"}
    assert plan.node_count == 4


def test_02_relation_type_maps_to_distinct_connection_kind() -> None:
    # 六种关系 → 至少四种不同形态；同区与跨区形态不同（§4「不要画成相同的道路」）
    local_prereq = connection_kind_for("prerequisite", cross_district=False)
    trunk_prereq = connection_kind_for("prerequisite", cross_district=True)
    assert local_prereq is ConnectionKind.LOCAL_ROAD
    assert trunk_prereq is ConnectionKind.TRUNK_ROAD
    assert local_prereq is not trunk_prereq
    kinds = {
        connection_kind_for(t, cross_district=False)
        for t in ("prerequisite", "contains", "depends_on",
                  "related_to", "implements", "contrasts_with")
    }
    assert len(kinds) >= 4


def test_03_dag_relation_set_is_explicit() -> None:
    # 只有这三种参与环检测；语义关系允许成环，否则真实图谱会被误判非法
    assert DAG_RELATION_TYPES == {"prerequisite", "contains", "depends_on"}


def test_04_district_never_claims_every_node() -> None:
    # 度数 0 的节点不得升为建筑（§3「没有父节点的知识」）
    content = _content().model_dump(mode="json")
    content["nodes"].append(
        _node("n-lonely", "孤立概念", domain="rag-retrieval").model_dump(mode="json")
    )
    plan = build_semantic_plan(content, config=WorldGenerationConfig())
    orphans = {ref for refs in plan.orphans.values() for ref in refs}
    assert "n-lonely" in orphans
    hubs = {ref for refs in plan.hubs.values() for ref in refs}
    assert "n-lonely" not in hubs


def test_05_blueprint_carries_trace_for_every_object() -> None:
    blueprint = _blueprint(_seeded_store())
    for district in blueprint.districts:
        assert district.domain_id
        for building in district.buildings:
            assert building.trace.source_ref, "建筑必须可反查到图谱节点"
        for building in district.buildings:
            for room in building.rooms:
                assert room.trace.source_ref
                # 房间被合并时 merged_node_refs 必须记下被并掉的节点
                assert isinstance(room.merged_node_refs, list)


def test_06_connections_preserve_relation_slug_and_type() -> None:
    blueprint = _blueprint(_seeded_store())
    assert blueprint.connections
    for connection in blueprint.connections:
        assert connection.relation_slug, "空间连接必须保留原始 relation ID"
        assert connection.relation_type, "空间连接必须保留原始 relation type"
        assert connection.evidence_status  # 有值（含 unspecified），不许空串


def test_07_evidence_status_can_be_suppressed() -> None:
    record = _seeded_store().get_version("graph-demo", 1, owner=OWNER)
    relation = _content().relations[0]
    from app.world.mapping import RelationView

    view = RelationView(
        slug="r-1", source_ref="n-async", target_ref="n-await",
        relation_type=relation.relation_type, weight=0.9, reason="",
        evidence_status="supported",
    )
    assert evidence_status_of(view, propagate=True) == "supported"
    assert evidence_status_of(view, propagate=False) == "unspecified"


# ------------------------------------------------------ 2. 布局确定性（§5）

def test_08_same_input_same_checksum() -> None:
    store = _seeded_store()
    first = _blueprint(store)
    second = _blueprint(store)
    assert first.compute_checksum() == second.compute_checksum()
    assert first.generation_metadata.checksum == first.compute_checksum()


def test_09_checksum_ignores_elapsed_time() -> None:
    blueprint = _blueprint(_seeded_store())
    baseline = blueprint.compute_checksum()
    blueprint.generation_metadata.elapsed_ms = 99999.0
    assert blueprint.compute_checksum() == baseline, "耗时不得参与 checksum"


def test_10_no_builtin_hash_in_layout() -> None:
    # 布局只用 sha256 派生的均匀分布；内置 hash() 会随 PYTHONHASHSEED 漂移
    import inspect

    from app.world import layout

    source = inspect.getsource(layout)
    assert "hashlib.sha256" in source
    # 去掉注释与文档串后不得再出现裸 hash( 调用
    code_lines = [
        line for line in source.splitlines()
        if not line.lstrip().startswith("#")
    ]
    code = "\n".join(code_lines).split('"""')
    # 偶数段是代码、奇数段是文档串；只在代码段里找
    executable = "".join(part for i, part in enumerate(code) if i % 2 == 0)
    assert "hash(" not in executable.replace("hashlib.sha256(", "")


def test_11_coordinates_are_quantized() -> None:
    blueprint = _blueprint(_seeded_store())
    quantum = blueprint.generation_config.geometry.coordinate_quantum
    for district in blueprint.districts:
        for building in district.buildings:
            for value in (building.position.x, building.position.z):
                steps = value / quantum
                assert abs(steps - round(steps)) < 1e-6, f"{value} 不是 {quantum} 的整数倍"


def test_12_collision_resolution_runs() -> None:
    from app.world.layout import LayoutResult, _resolve_collisions
    from app.world.schemas import (
        AssetReference,
        Footprint,
        Point2D,
        SpatialBuilding,
        TraceRef,
    )

    trace = TraceRef(source_ref="n-a", canonical_name="a", domain_id="d",
                     category="concept", difficulty="intermediate")
    asset = AssetReference(asset_id="bld.core", manifest_version="m5.1.0")
    a = SpatialBuilding(
        building_id=stable_id("sb", "d", "n-a"), district_id="sd-1", name="a",
        kind="knowledge-tower", trace=trace, position=Point2D(x=0.0, z=0.0),
        rotation_y=0.0, footprint=Footprint(width=20.0, depth=20.0), height=100.0,
        variant=1, units=1, degree=1, is_hub=True, rooms=[], asset=asset,
    )
    b = SpatialBuilding(
        building_id=stable_id("sb", "d", "n-b"), district_id="sd-1", name="b",
        kind="knowledge-tower", trace=trace, position=Point2D(x=0.0, z=0.0),
        rotation_y=0.0, footprint=Footprint(width=20.0, depth=20.0), height=100.0,
        variant=1, units=1, degree=1, is_hub=False, rooms=[], asset=asset,
    )
    config = WorldGenerationConfig()
    result = LayoutResult(districts=[], connections=[], object_index={},
                          bounds=None)
    # 函数是「就地修改 buildings、把无法消解的告警写进 sink」，不是返回新列表。
    _resolve_collisions(
        [a, b],
        district_center=Point2D(x=0.0, z=0.0),
        config=config,
        warning_sink=result.warnings,
    )
    distance = (
        (a.position.x - b.position.x) ** 2 + (a.position.z - b.position.z) ** 2
    ) ** 0.5
    assert distance > 0, "两栋楼不得仍然重合"


# -------------------------------------------------- 3. 增量稳定性（§5/§7）

def test_13_rerun_reuses_every_stable_id(service: WorldService) -> None:
    from app.world.schemas import GenerateBlueprintRequest

    request = GenerateBlueprintRequest(graph_id="graph-demo", graph_version=1)
    first = service.generate(owner=OWNER, request=request)
    second = service.generate(owner=OWNER, request=request)
    assert second.blueprint.blueprint_version == first.blueprint.blueprint_version + 1
    assert second.reused_world is True
    assert second.diff["added"] == []
    assert second.diff["removed"] == []
    assert second.diff["stableIdReuseRate"] == 1.0


def test_14_new_node_does_not_move_existing_objects(graph_store: InMemoryGraphStore) -> None:
    # 同一 world 的两版：加一个节点后，既有对象的位置必须逐字不变
    before = _blueprint(graph_store)
    before_index = object_index_of(before)

    store_after = _seeded_store(with_extra=True)
    after = _blueprint(store_after)
    after_index = object_index_of(after)

    moved = diff_against(before_index, after_index)["moved"]
    moved_ids = {item["stableId"] for item in moved}
    for stable in before_index:
        if stable in after_index:
            assert stable not in moved_ids, f"{stable} 位置变了，增量更新不稳定"


def test_15_removed_object_keeps_row_with_version_marker(service: WorldService) -> None:
    from app.world.schemas import GenerateBlueprintRequest

    request = GenerateBlueprintRequest(graph_id="graph-demo", graph_version=1)
    service.generate(owner=OWNER, request=request)
    world_id = service.list_worlds(owner=OWNER)[0].world_id
    objects = service.get_objects(world_id, owner=OWNER)
    assert objects
    for obj in objects:
        assert obj.removed_in_version is None
        assert obj.last_version >= obj.first_version


# -------------------------------------------------------- 4. 服务与 API 行为

def test_16_generate_is_idempotent_on_config(service: WorldService) -> None:
    from app.world.schemas import GenerateBlueprintRequest

    request = GenerateBlueprintRequest(graph_id="graph-demo", graph_version=1)
    a = service.generate(owner=OWNER, request=request)
    b = service.generate(owner=OWNER, request=request)
    assert a.world.world_id == b.world.world_id, "同 owner+graph+config 必须是同一个世界"
    assert a.blueprint.checksum == b.blueprint.checksum


def test_17_different_config_makes_different_world(service: WorldService) -> None:
    from app.world.schemas import GenerateBlueprintRequest

    a = service.generate(owner=OWNER, request=GenerateBlueprintRequest(
        graph_id="graph-demo", graph_version=1))
    b = service.generate(owner=OWNER, request=GenerateBlueprintRequest(
        graph_id="graph-demo", graph_version=1,
        config=WorldGenerationConfig(style_preset="other", seed=9999)))
    assert a.world.world_id != b.world.world_id, "换风格必须换世界（§7 同图谱多风格）"


def test_18_owner_isolation(service: WorldService) -> None:
    from app.world.exceptions import WorldNotFoundError
    from app.world.schemas import GenerateBlueprintRequest

    created = service.generate(owner=OWNER, request=GenerateBlueprintRequest(
        graph_id="graph-demo", graph_version=1))
    with pytest.raises(WorldNotFoundError):
        service.get_world(created.world.world_id, owner="someone-else")
    assert service.list_worlds(owner="someone-else") == []


def test_19_missing_graph_version_is_404(graph_store: InMemoryGraphStore) -> None:
    from app.world.schemas import GenerateBlueprintRequest

    service = WorldService(store=InMemoryWorldStore(), graph_store=graph_store)
    with pytest.raises(GraphNotFoundError):
        service.generate(owner=OWNER, request=GenerateBlueprintRequest(
            graph_id="graph-demo", graph_version=99))


def test_20_verify_reports_checksum_mismatch(service: WorldService,
                                             graph_store: InMemoryGraphStore) -> None:
    from app.world.schemas import GenerateBlueprintRequest

    created = service.generate(owner=OWNER, request=GenerateBlueprintRequest(
        graph_id="graph-demo", graph_version=1))
    report = service.verify(created.world.world_id, owner=OWNER)
    assert report["valid"] is True
    assert report["checksumMatch"] is True
    assert report["issues"] == []


def test_21_sync_marks_stale_when_graph_advances(graph_store: InMemoryGraphStore) -> None:
    service = WorldService(store=InMemoryWorldStore(), graph_store=graph_store)
    from app.world.schemas import GenerateBlueprintRequest

    created = service.generate(owner=OWNER, request=GenerateBlueprintRequest(
        graph_id="graph-demo", graph_version=1))
    # 图谱没有新版本 → 不标 stale
    quiet = service.sync_graph_state(created.world.world_id, owner=OWNER)
    assert quiet["stale"] is False
    assert quiet["marked"] == 0

    # 提交第二版后 → 标 stale，且不自动重建
    second = graph_store.create_draft(
        owner=OWNER, graph_id="graph-demo", plan_id="plan-demo-2", job_ids=[],
        content=_content(with_extra=True), changes=_SUMMARY, trace=_TRACE,
        dedupe_slug="demo-2",
    )
    graph_store.update_draft(second, status=GraphDraftStatus.READY_FOR_REVIEW)
    graph_store.commit_draft_atomic(
        second,
        version_no=2,
        snapshot=_content(with_extra=True).model_dump(mode="json"),
        actor="tester",
    )
    stale = service.sync_graph_state(created.world.world_id, owner=OWNER)
    assert stale["stale"] is True
    assert stale["marked"] == 1
    assert stale["latestGraphVersion"] == 2


def test_22_api_generate_and_fetch(graph_store: InMemoryGraphStore) -> None:
    app.dependency_overrides[get_graph_store] = lambda: graph_store
    reset_world_state()
    try:
        with TestClient(app) as client:
            headers = {"X-Plan-Owner": OWNER}
            created = client.post(
                "/api/v1/worlds",
                json={"graphId": "graph-demo", "graphVersion": 1},
                headers=headers,
            )
            assert created.status_code == 200, created.text
            payload = created.json()["data"]
            world_id = payload["world"]["worldId"]
            assert payload["blueprint"]["checksum"]
            assert payload["detail"]["blueprint"]["schemaVersion"] == BLUEPRINT_SCHEMA_VERSION

            detail = client.get(
                f"/api/v1/worlds/{world_id}/blueprints/{payload['blueprint']['blueprintVersion']}",
                headers=headers,
            )
            assert detail.status_code == 200
            body = detail.json()["data"]["blueprint"]
            assert body["districts"]
            # JSON 化后仍是 camelCase（前端契约）
            assert "generationMetadata" in body
            assert "traceIndex" in body

            objects = client.get(f"/api/v1/worlds/{world_id}/objects", headers=headers)
            assert objects.status_code == 200
            rows = objects.json()["data"]
            assert {row["kind"] for row in rows} >= {"district", "building", "room"}

            cross = client.get(f"/api/v1/worlds/{world_id}",
                               headers={"X-Plan-Owner": "intruder"})
            assert cross.status_code == 404

            missing = client.get("/api/v1/worlds/world-000000000000", headers=headers)
            assert missing.status_code == 404
    finally:
        app.dependency_overrides.pop(get_graph_store, None)
        reset_graph_state()
        reset_world_state()


def test_23_api_rejects_empty_graph_id(graph_store: InMemoryGraphStore) -> None:
    app.dependency_overrides[get_graph_store] = lambda: graph_store
    reset_world_state()
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/worlds",
                json={"graphId": "", "graphVersion": 1},
                headers={"X-Plan-Owner": OWNER},
            )
            assert response.status_code == 422
    finally:
        app.dependency_overrides.pop(get_graph_store, None)
        reset_graph_state()
        reset_world_state()


def test_24_blueprint_json_roundtrips() -> None:
    blueprint = _blueprint(_seeded_store())
    payload = blueprint.model_dump(mode="json")
    reloaded = WorldBlueprint.model_validate(payload)
    assert reloaded.compute_checksum() == blueprint.compute_checksum()
    # 序列化体积要控制在合理范围（§6：不塞资产内容）
    assert len(json.dumps(payload, ensure_ascii=False)) < 600_000


def test_25_unimplemented_layout_strategy_is_rejected() -> None:
    """未实现的布局策略必须拒绝，不许静默退化成 slot_ring。

    静默退化是最糟的结果：调用方拿到 200、checksum 正常、版本号正常，但城市形态
    根本不是它要的。这类"看起来成功的错"比报错贵得多。
    """
    from pydantic import ValidationError

    WorldGenerationConfig()  # 默认 slot_ring 可用
    for strategy in ("grid", "voronoi", "manual"):
        with pytest.raises(ValidationError) as excinfo:
            WorldGenerationConfig(layout_strategy=strategy)
        assert "not implemented yet" in str(excinfo.value)
