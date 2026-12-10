"""M5.3 持久化与 API 测试（§四/§六 10–12 项）。

与 `test_layout.py`（纯几何）分开：本文件只验「存得下、读得出、隔离得住、
版本不丢、API 形状对」。几何正确性由 `test_layout.py` 的 21 项负责。

夹具的 `district_id` / `building_id` 一律用 `stable_id` 派生 —— 与
`test_layout.py::_content()` 同一套规则。手写字面量 ID 会撞 `DistrictPlan`
的 `_id_matches_domain_key` 校验（M5.2 就有的硬约束）。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.v1.deps_layout import get_layout_store, reset_layout_state
from app.api.v1.deps_world_planning import get_planning_store, reset_planning_state
from app.api.v1.deps_graph import get_graph_store
from app.layout.dto import GenerateLayoutRequest
from app.layout.engine import LayoutGenerationEngine, LayoutInput
from app.layout.exceptions import LayoutNotFoundError, LayoutVersionConflictError
from app.layout.schemas import AlgorithmConfig, SpatialLayoutResult, stable_id
from app.layout.service import LayoutService
from app.layout.store import InMemoryLayoutStore, run_slug_for
from app.main import app
from app.world.mapping import connection_kind_for
from app.world_planning.schemas import (
    BuildingPlan,
    DistrictPlan,
    PlanningCluster,
    PlanningDraftContent,
    PlanningDraftStatus,
    PlanningGenerationMetadata,
    SpatialRelationPlan,
    ValidationReport,
)
from app.world_planning.store import InMemoryPlanningStore, PlanningDraftRecord

OWNER = "m53-owner"
OTHER = "m53-other"


def _content() -> PlanningDraftContent:
    """两区两楼一关系。ID 全用 stable_id 派生，避免 Schema 校验拒收。"""
    districts: list[DistrictPlan] = []
    hubs: list[str] = []
    for i in range(2):
        key = f"domain-{i}"
        did = stable_id("sd", key)
        refs = [f"n{i}-hub", f"n{i}-member"]
        hubs.append(refs[0])
        districts.append(
            DistrictPlan(
                district_id=did,
                domain_key=key,
                name=f"D{i}",
                cluster_ids=[stable_id("pc", *refs[:1])],
                node_refs=refs,
            )
        )
    clusters = [
        PlanningCluster(
            cluster_id=stable_id("pc", f"n{i}-hub"),
            name=f"C{i}",
            node_refs=[f"n{i}-hub", f"n{i}-member"],
        )
        for i in range(2)
    ]
    buildings = [
        BuildingPlan(
            building_id=stable_id("sb", d.district_id, d.node_refs[0]),
            district_id=d.district_id,
            name=f"B{i}",
            building_type="knowledge-tower",
            hub_ref=d.node_refs[0],
            node_refs=d.node_refs[1:],
        )
        for i, d in enumerate(districts)
    ]
    relations = [
        SpatialRelationPlan(
            relation_slug="r-0",
            relation_type="prerequisite",
            source_ref=hubs[0],
            target_ref=hubs[1],
            kind=connection_kind_for("prerequisite", cross_district=True),
            cross_district=True,
        )
    ]
    return PlanningDraftContent(
        clusters=clusters,
        districts=districts,
        buildings=buildings,
        spatial_relations=relations,
    )


_UNSET = object()


def _draft(content: object = _UNSET) -> PlanningDraftRecord:
    """`content` 不传 → 用标准夹具；显式传 None → 真的留空（测缺失分支）。

    不能写成 `content if content is not None else _content()`：那样「显式 None」
    与「不传」无法区分，p08 测不到「草稿没有内容」这条路径（实测 DID NOT RAISE）。
    """
    return PlanningDraftRecord(
        draft_id=f"wp-{uuid.uuid4().hex[:12]}",
        owner=OWNER,
        graph_id="graph-m53",
        graph_version=1,
        world_id="world-m53",
        status=PlanningDraftStatus.PENDING_REVIEW,
        revision=1,
        dedupe_key="dedupe-m53",
        content=_content() if content is _UNSET else content,  # type: ignore[arg-type]
        validation=ValidationReport(valid=True, errors=[]),
        metadata=PlanningGenerationMetadata(),
        config_signature="cfg",
    )


def _planning_store(draft: PlanningDraftRecord) -> InMemoryPlanningStore:
    store = InMemoryPlanningStore()
    # InMemoryPlanningStore 的键是裸 draft_id（owner 校验在 _require 里做），
    # 不是 (owner, draft_id) 二元组。写错键会让 get() 报 PlanningNotFoundError。
    store._drafts[draft.draft_id] = draft  # type: ignore[attr-defined]
    return store


def _service(
    draft: PlanningDraftRecord, store: InMemoryLayoutStore | None = None
) -> LayoutService:
    return LayoutService(
        store=store or InMemoryLayoutStore(), planning_store=_planning_store(draft)
    )


def _request(draft: PlanningDraftRecord, **kw: object) -> GenerateLayoutRequest:
    return GenerateLayoutRequest(draft_id=draft.draft_id, **kw)  # type: ignore[arg-type]


# ---------------------------------------------------------------- 持久化 / 隔离
def test_p01_generate_persists_layout_and_versions():
    draft = _draft()
    store = InMemoryLayoutStore()
    service = _service(draft, store)
    response = service.generate(owner=OWNER, request=_request(draft))
    assert response.stored is True
    assert response.layout.layout_version == 1
    record = store.get(response.layout.layout_id, owner=OWNER)
    assert record.latest_version == 1
    assert len(record.versions) == 1
    assert record.layout is not None
    assert record.status == "ready"


def test_p02_owner_isolation():
    draft = _draft()
    service = _service(draft)
    response = service.generate(owner=OWNER, request=_request(draft))
    with pytest.raises(LayoutNotFoundError):
        service.get(response.layout.layout_id, owner=OTHER)


def test_p03_idempotency_same_fingerprint_reuses():
    draft = _draft()
    service = _service(draft)
    first = service.generate(owner=OWNER, request=_request(draft))
    second = service.generate(owner=OWNER, request=_request(draft))
    assert first.layout.layout_id == second.layout.layout_id
    assert second.reused is True and second.stored is False
    assert second.layout.layout_version == 1


def test_p04_force_regenerate_bumps_version():
    draft = _draft()
    service = _service(draft)
    first = service.generate(owner=OWNER, request=_request(draft))
    second = service.generate(owner=OWNER, request=_request(draft, regenerate=True))
    assert second.layout.layout_id == first.layout.layout_id
    assert second.layout.layout_version == 2
    assert len(service.versions(second.layout.layout_id, owner=OWNER)) == 2


def test_p05_expected_version_conflict():
    draft = _draft()
    store = InMemoryLayoutStore()
    engine = LayoutGenerationEngine()
    assert draft.content is not None
    result, validation = engine.generate(
        LayoutInput(
            world_id=draft.world_id,
            graph_id=draft.graph_id,
            graph_version=draft.graph_version,
            draft=draft.content,
            draft_checksum="x",
        )
    )
    store.ensure_run(
        owner=OWNER,
        draft_id=draft.draft_id,
        world_id=draft.world_id,
        graph_id=draft.graph_id,
        graph_version=1,
        config_signature=result.metadata.config_signature,
        input_fingerprint=result.metadata.input_fingerprint,
        config={},
        idempotency_key=None,
    )
    slug = run_slug_for(
        owner=OWNER,
        draft_id=draft.draft_id,
        config_signature=result.metadata.config_signature,
    )
    store.save_result(
        slug,
        owner=OWNER,
        result=result,
        validation=validation,
        reason="generated",
        expected_version=0,
    )
    # 第一次 save 后 latest_version == 1。乐观锁的判据是
    # `expected_version and latest != expected`，所以传 1 不会冲突（相等），
    # 要造冲突必须传一个**不等于当前版本**的值（这里 2）。
    with pytest.raises(LayoutVersionConflictError):
        store.save_result(
            slug,
            owner=OWNER,
            result=result,
            validation=validation,
            reason="stale",
            expected_version=2,
        )


def test_p06_verify_ok_and_quality_shape():
    draft = _draft()
    service = _service(draft)
    response = service.generate(owner=OWNER, request=_request(draft))
    verify = service.verify(response.layout.layout_id, owner=OWNER)
    assert verify.valid is True and verify.checksum_match is True
    quality = service.get_quality(response.layout.layout_id, owner=OWNER)
    assert set(quality) >= {"collision_rate", "space_occupancy", "boundary_violations"}


def test_p07_json_roundtrip():
    draft = _draft()
    service = _service(draft)
    response = service.generate(owner=OWNER, request=_request(draft))
    detail = service.get(response.layout.layout_id, owner=OWNER)
    raw = detail.layout.model_dump_json()
    restored = SpatialLayoutResult.model_validate_json(raw)
    assert restored.compute_checksum() == response.layout.checksum


def test_p08_layout_draft_missing_content_rejected():
    draft = _draft(content=None)  # type: ignore[arg-type]
    service = _service(draft)
    with pytest.raises(Exception) as excinfo:
        service.generate(owner=OWNER, request=_request(draft))
    assert "no content" in str(excinfo.value)


def test_p09_partial_update_keeps_stable_ids():
    draft = _draft()
    service = _service(draft)
    first = service.generate(owner=OWNER, request=_request(draft))
    second = service.partial_update(
        first.layout.layout_id,
        owner=OWNER,
        config=AlgorithmConfig(seed=4242),
    )
    before = service.get(first.layout.layout_id, owner=OWNER).layout
    after = service.get(second.layout.layout_id, owner=OWNER).layout
    assert {b.building_id for b in before.buildings} == {
        b.building_id for b in after.buildings
    }


# ---------------------------------------------------------------- API
def test_p10_api_end_to_end():
    reset_layout_state()
    reset_planning_state()
    draft = _draft()
    planning = _planning_store(draft)

    class _Graph:
        def list_versions(self, graph_id: str, *, owner: str):
            return []

    app.dependency_overrides[get_graph_store] = lambda: _Graph()
    layout_store = InMemoryLayoutStore()
    app.dependency_overrides[get_layout_store] = lambda: layout_store
    app.dependency_overrides[get_planning_store] = lambda: planning

    def _headers(who: str) -> dict[str, str]:
        return {"X-Plan-Owner": who}

    try:
        with TestClient(app) as client:
            r = client.post(
                "/api/v1/layouts",
                json={"draftId": draft.draft_id, "config": {"seed": 1337}},
                headers=_headers(OWNER),
            )
            assert r.status_code == 200, r.text
            body = r.json()["data"]
            slug = body["layout"]["layoutId"]
            assert body["layout"]["status"] == "ready"

            assert client.get(f"/api/v1/layouts/{slug}", headers=_headers(OWNER)).status_code == 200
            assert client.get(f"/api/v1/layouts/{slug}/quality", headers=_headers(OWNER)).status_code == 200
            assert client.get(f"/api/v1/layouts/{slug}/verify", headers=_headers(OWNER)).status_code == 200
            assert client.get(f"/api/v1/layouts/{slug}/status", headers=_headers(OWNER)).status_code == 200
            assert client.get(f"/api/v1/layouts/{slug}/versions", headers=_headers(OWNER)).status_code == 200

            # 跨 owner 404
            assert client.get(f"/api/v1/layouts/{slug}", headers=_headers(OTHER)).status_code == 404

            # 列表只返回当前 owner
            rows = client.get("/api/v1/layouts", headers=_headers(OWNER)).json()["data"]
            assert any(row["layoutId"] == slug for row in rows)
            rows_other = client.get("/api/v1/layouts", headers=_headers(OTHER)).json()["data"]
            assert all(row["layoutId"] != slug for row in rows_other)

            # 不存在草稿 → 404
            missing = client.post(
                "/api/v1/layouts",
                json={"draftId": "wp-nonexistent000", "config": {}},
                headers=_headers(OWNER),
            )
            assert missing.status_code == 404, missing.text
    finally:
        app.dependency_overrides.pop(get_graph_store, None)
        app.dependency_overrides.pop(get_layout_store, None)
        app.dependency_overrides.pop(get_planning_store, None)
        reset_layout_state()
        reset_planning_state()


def test_p11_planning_store_satisfies_protocol():
    from app.layout.store import LayoutStore as LayoutStoreProtocol
    from app.layout.pg_store import PgLayoutStore

    assert isinstance(InMemoryLayoutStore(), LayoutStoreProtocol)
    assert issubclass(PgLayoutStore, LayoutStoreProtocol)
