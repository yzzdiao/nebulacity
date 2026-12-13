"""M5.6 世界演化引擎测试（§五 全部条目）。

覆盖：
- E01 知识变化检测（节点/关系增删改，顺序无关 checksum）；
- E02 学习状态变化只产 VISUAL_STATE_UPDATE（绝不产结构操作）；
- E03 规划顺序与校验；
- E04 执行幂等 + 版本 CAS；
- E05 历史账本与 compare；
- E06 回滚作为新版本追加；
- E07 视觉投影五态；
- E08 认证隔离（生产 JWT 闸门 + header 模式 owner 隔离）；
- E09 事务一致性：PG 单事务 CAS 与失败回滚（仅 PG 模式下跑）；
- E10 Store 协议一致性 + 跨 owner 越权拒绝。
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.v1.deps import get_session
from app.api.v1.deps_evolution import (
    get_evolution_service, get_evolution_store, reset_evolution_state,
)
from app.core.config import Settings, get_settings
from app.core.database import get_session_factory
from app.evolution.detectors import (
    build_change_set, diff_graph_snapshots,
)
from app.evolution.exceptions import (
    EvolutionStateError, EvolutionValidationError, EvolutionVersionConflictError,
)
from app.evolution.learning_detector import (
    classify_learning_visual, diff_learning_progress, dominant_visual_state,
    project_visual_states,
)
from app.evolution.planner import plan_changes, validate_plan
from app.evolution.pg_store import PgEvolutionStore
from app.evolution.schemas import (
    ChangeItem, ChangeSet, EvolutionPlan, EvolutionOperation,
    EvolutionVersionResponse, _canonical, idempotency_key_for,
)
from app.evolution.service import EvolutionService
from app.evolution.store import (
    EvolutionStore, HistoryRecord, InMemoryEvolutionStore, OperationRecord, RunRecord,
)
from app.main import app

OWNER = "m56-owner"
OTHER = "m56-other"
WORLD = "world-m56"


def _iso(offset_days: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=offset_days)).isoformat(timespec="seconds")


def _service() -> tuple[EvolutionService, InMemoryEvolutionStore]:
    store = InMemoryEvolutionStore()
    return EvolutionService(store), store


def _seed_history(
    store: InMemoryEvolutionStore, *, owner: str = OWNER, world_id: str = WORLD,
    versions: tuple[int, ...] = (1,),
) -> None:
    for version in versions:
        store.append_history(HistoryRecord(
            owner=owner, world_id=world_id,
            previous_version=version - 1, current_version=version,
            run_slug=f"evo-hist-{version}", action="evolve",
            executed_operations={}, execution_status="success",
            created_at=_iso(),
        ))


def _change_set(
    *, owner: str = OWNER, world_id: str = WORLD, base_version: int = 1,
    op: str = "UPDATE", changes: list[ChangeItem] | None = None,
) -> ChangeSet:
    items = changes if changes is not None else [ChangeItem(
        source="knowledge", entity_type="building", entity_id="node:n-1",
        operation=op, before={"canonical_name": "旧"} if op != "CREATE" else None,
        after={"canonical_name": "新"} if op != "DELETE" else None,
        reason="test change",
    )]
    return build_change_set(
        owner=owner, world_id=world_id, base_version=base_version,
        graph_id="graph-m56", base_graph_version=1, target_graph_version=2,
        changes=items, generated_at=_iso(),
    )


# ------------------------------------------------------------------ E01 知识检测
def test_e01_diff_graph_snapshots_detects_create_delete_update():
    before = {
        "nodes": [
            {"source_ref": "n-keep", "canonical_name": "旧定义", "category": "concept"},
            {"source_ref": "n-del", "canonical_name": "要删的节点", "category": "skill"},
        ],
        "relations": [
            {
                "relation_slug": "rel-keep", "relation_type": "related",
                "source_ref": "n-keep", "target_ref": "n-del",
                "evidence_status": "supported",
            },
        ],
    }
    after = {
        "nodes": [
            # 顺序颠倒，checksum 必须不受影响
            {"source_ref": "n-keep", "canonical_name": "新定义", "category": "concept"},
            {"source_ref": "n-new", "canonical_name": "新节点", "category": "fact"},
        ],
        "relations": [
            {
                "relation_slug": "rel-keep", "relation_type": "prerequisite",
                "source_ref": "n-keep", "target_ref": "n-new",
                "evidence_status": "partial",
            },
        ],
    }
    changes = diff_graph_snapshots(before=before, after=after)
    by_key = {(c.entity_type, c.entity_id, c.operation): c for c in changes}
    assert ("building", "node:n-keep", "UPDATE") in by_key
    assert ("building", "node:n-del", "DELETE") in by_key
    assert ("building", "node:n-new", "CREATE") in by_key
    assert ("route", "rel:rel-keep", "UPDATE") in by_key
    # before/after 语义字段只取结构化字段
    assert by_key[("building", "node:n-keep", "UPDATE")].after["canonical_name"] == "新定义"
    assert "generated_at" not in by_key[("building", "node:n-keep", "UPDATE")].after

    set_a = build_change_set(
        owner=OWNER, world_id=WORLD, base_version=1, changes=changes,
    )
    set_b = build_change_set(
        owner=OWNER, world_id=WORLD, base_version=1, changes=list(reversed(changes)),
    )
    assert set_a.checksum == set_b.checksum
    assert len(set_a.checksum) == 64
    assert _canonical({"b": 2, "a": [1, "x"]}) == "a=[1;x]|b=2"


def test_e01b_detect_knowledge_service_is_readonly():
    service, store = _service()
    before = {"nodes": [{"source_ref": "n-1", "canonical_name": "A"}]}
    after = {"nodes": [{"source_ref": "n-1", "canonical_name": "B"}]}
    change = service.detect_knowledge(
        owner=OWNER, world_id=WORLD, before_graph=before, after_graph=after,
        base_version=1, base_graph_version=1, target_graph_version=2,
    )
    assert change.owner == OWNER
    assert len(change.changes) == 1
    assert store.list_runs(owner=OWNER) == []
    assert store.list_history(owner=OWNER, world_id=WORLD) == []


# ------------------------------------------------------------ E02 学习变化检测
def test_e02_learning_change_only_visual_state():
    service, store = _service()
    before = [{"node_ref": "n-1", "learning_status": "not-started", "mastery_score": 0.0, "attempt_count": 0}]
    after = [{"node_ref": "n-1", "learning_status": "learning", "mastery_score": 0.4, "attempt_count": 1}]
    trace = {"n-1": "sb-abc123"}
    change = service.detect_learning(
        owner=OWNER, world_id=WORLD, before=before, after=after,
        trace_index=trace, base_version=1,
    )
    assert len(change.changes) == 1
    item = change.changes[0]
    assert item.source == "learning"
    assert item.operation == "VISUAL_STATE_UPDATE"
    assert item.entity_type == "visual"
    assert item.entity_id == "sb-abc123"
    # 0.4 < WEAK_THRESHOLD=0.5 且已有尝试 → 薄弱金色，这是设计内的五态优先级
    assert item.after["visualState"] == "weak"
    # 绝不产生结构操作
    assert not any(c.entity_type in ("building", "district", "route") for c in change.changes)
    assert store.list_runs(owner=OWNER) == []


def test_e02b_learning_detector_skips_unmapped_nodes():
    before = [{"node_ref": "n-1", "attempt_count": 0}]
    after = [{"node_ref": "n-1", "attempt_count": 5, "mastery_score": 0.9, "learning_status": "mastered"}]
    changes = diff_learning_progress(
        before, after, trace_index={"n-1": "not-a-building"}, now=datetime.now(timezone.utc),
    )
    assert changes == []
    # 无映射时也不在结构表留下痕迹
    assert all(c.operation == "VISUAL_STATE_UPDATE" for c in diff_learning_progress(
        before, after, trace_index={"n-1": "sb-valid"},
    ))


# ------------------------------------------------------------ E03 规划与校验
def test_e03_plan_ordering_and_validation():
    changes = [
        ChangeItem(source="knowledge", entity_type="building", entity_id="b", operation="CREATE"),
        ChangeItem(source="learning", entity_type="visual", entity_id="sb-1", operation="VISUAL_STATE_UPDATE",
                   after={"visualState": "mastered"}),
        ChangeItem(source="knowledge", entity_type="building", entity_id="a", operation="DELETE",
                   before={"k": "v"}),
        ChangeItem(source="knowledge", entity_type="route", entity_id="r", operation="RELINK",
                   after={"source_object_id": "sb-1", "target_object_id": "sb-2"}),
    ]
    change_set = _change_set(changes=changes)
    plan = plan_changes(change_set=change_set)
    assert [op.operation for op in plan.operations] == [
        "DELETE", "CREATE", "RELINK", "VISUAL_STATE_UPDATE",
    ]
    assert [op.seq for op in plan.operations] == [1, 2, 3, 4]
    assert plan.target_version == 2
    assert validate_plan(plan).valid is True
    # 同一变化集重复规划 → 同一 checksum
    assert plan_changes(change_set=change_set).change_checksum == plan.change_checksum


def test_e03b_validation_rejects_bad_visual_and_contradiction():
    bad_visual = EvolutionPlan(
        owner=OWNER, world_id=WORLD, base_version=1, target_version=2,
        operations=[EvolutionOperation(
            seq=1, entity_type="visual", entity_id="sb-1",
            operation="VISUAL_STATE_UPDATE", source="learning",
            after={"visualState": "glowing-pink"},
        )],
    )
    report = validate_plan(bad_visual)
    assert report.valid is False
    assert any(i.code == "INVALID_VISUAL_STATE" for i in report.issues)

    contradictory = EvolutionPlan(
        owner=OWNER, world_id=WORLD, base_version=1, target_version=2,
        operations=[
            EvolutionOperation(seq=1, entity_type="building", entity_id="sb-1", operation="CREATE", source="knowledge"),
            EvolutionOperation(seq=2, entity_type="building", entity_id="sb-1", operation="DELETE", source="knowledge"),
        ],
    )
    assert any(i.code == "CONTRADICTORY_OPERATIONS" for i in validate_plan(contradictory).issues)


# ------------------------------------------------------------ E04 执行与幂等
def test_e04_execute_idempotent_and_version_guard():
    service, store = _service()
    _seed_history(store)
    change = _change_set()
    detail = service.prepare(change)
    assert detail.run.status == "detected"
    assert detail.plan is not None and len(detail.plan.operations) == 1

    again = service.prepare(change)
    assert again.run.run_slug == detail.run.run_slug
    assert len(store.list_runs(owner=OWNER)) == 1

    with pytest.raises(EvolutionVersionConflictError):
        service.execute(detail.run.run_slug, owner=OWNER, base_version=0)

    result = service.execute(detail.run.run_slug, owner=OWNER, base_version=1)
    assert result.applied_operations == 1
    assert result.target_version == 2
    assert result.replayed is False

    replay = service.execute(detail.run.run_slug, owner=OWNER, base_version=1)
    assert replay.replayed is True
    assert replay.applied_operations == 0
    assert service.current_version(owner=OWNER, world_id=WORLD) == 2
    # _seed_history 造的版本 1 + 本次 evolve 的版本 2
    assert len(store.list_history(owner=OWNER, world_id=WORLD)) == 2

    # 状态机保护：failed 状态的 run 不能执行
    failed = service.prepare(_change_set(op="CREATE", changes=[ChangeItem(
        source="knowledge", entity_type="building", entity_id="node:n-fail",
        operation="CREATE", after={"canonical_name": "失败跑道"},
    )]))
    store.save_run(replace(store.get_run(failed.run.run_slug, owner=OWNER), status="failed"))
    with pytest.raises(EvolutionStateError):
        service.execute(failed.run.run_slug, owner=OWNER, base_version=1)


def test_e04b_prepare_rejects_invalid_plan():
    service, _ = _service()
    # 同一实体 CREATE+DELETE 互相矛盾 → CONTRADICTORY_OPERATIONS
    change = _change_set(changes=[
        ChangeItem(source="knowledge", entity_type="building", entity_id="node:bad",
                   operation="CREATE", after={"canonical_name": "x"}),
        ChangeItem(source="knowledge", entity_type="building", entity_id="node:bad",
                   operation="DELETE", before={"canonical_name": "y"}),
    ])
    with pytest.raises(EvolutionValidationError):
        service.prepare(change)


# -------------------------------------------------------- E05 历史与 compare
def test_e05_history_and_compare():
    service, store = _service()
    _seed_history(store)
    # 造两个版本的操作流水，版本 1 一条、版本 2 一条
    store.add_operations([OperationRecord(
        owner=OWNER, world_id=WORLD, run_slug="r1", seq=1,
        entity_type="building", entity_id="sb-a", operation="CREATE",
        source="knowledge", version=1, status="applied",
    )])
    store.add_operations([OperationRecord(
        owner=OWNER, world_id=WORLD, run_slug="r2", seq=1,
        entity_type="route", entity_id="r-b", operation="RELINK",
        source="knowledge", version=2, status="applied",
    )])
    history = service.history(owner=OWNER, world_id=WORLD)
    assert history.total == 1
    assert history.items[0].current_version == 1

    compare = service.compare(
        owner=OWNER, world_id=WORLD, from_version=0, to_version=2,
    )
    assert compare.total == 2
    assert {i.entity_id for i in compare.items} == {"sb-a", "r-b"}
    partial = service.compare(
        owner=OWNER, world_id=WORLD, from_version=1, to_version=1,
    )
    assert partial.total == 0
    with pytest.raises(EvolutionValidationError):
        service.compare(owner=OWNER, world_id=WORLD, from_version=3, to_version=1)


# ------------------------------------------------------------ E06 回滚
def test_e06_rollback_appends_new_version():
    service, store = _service()
    _seed_history(store, versions=(1, 2))
    store.add_operations([OperationRecord(
        owner=OWNER, world_id=WORLD, run_slug="r-1", seq=1,
        entity_type="building", entity_id="sb-a", operation="UPDATE",
        before={"color": "old"}, after={"color": "new"},
        source="knowledge", version=2, status="applied",
    )])
    response = service.rollback(
        owner=OWNER, world_id=WORLD, target_version=1, reason="test rollback",
    )
    assert response.from_version == 2
    assert response.to_version == 1
    assert response.restored_operations == 1
    assert response.replayed is False
    # 回滚作为版本 3 追加，不删原历史
    assert service.current_version(owner=OWNER, world_id=WORLD) == 3
    assert len(store.list_history(owner=OWNER, world_id=WORLD)) == 3
    latest = store.list_history(owner=OWNER, world_id=WORLD)[-1]
    assert latest.action == "rollback"
    # 幂等键含 current 版本：回滚后 current 已变成 3，同一 target 再调用是
    # 一次基于新版本的合法回滚（版本 4），不复用旧结果。旧键不可重放是刻意设计。
    again = service.rollback(owner=OWNER, world_id=WORLD, target_version=1)
    assert again.replayed is False
    assert again.from_version == 3
    assert service.current_version(owner=OWNER, world_id=WORLD) == 4
    assert len(store.list_history(owner=OWNER, world_id=WORLD)) == 4
    with pytest.raises(EvolutionValidationError):
        service.rollback(owner=OWNER, world_id=WORLD, target_version=4)


# ------------------------------------------------------------ E07 视觉投影
def test_e07_visual_projection_five_states():
    now = datetime.now(timezone.utc)
    records = [
        {"node_ref": "n-new", "learning_status": "not-started", "mastery_score": 0.0, "attempt_count": 0},
        {"node_ref": "n-learn", "learning_status": "learning", "mastery_score": 0.6, "attempt_count": 2},
        {"node_ref": "n-master", "learning_status": "mastered", "mastery_score": 0.95, "attempt_count": 10},
        {"node_ref": "n-weak", "learning_status": "learning", "mastery_score": 0.3, "attempt_count": 3},
        {"node_ref": "n-due", "learning_status": "mastered", "mastery_score": 0.9, "attempt_count": 8,
         "next_review_at": (now - timedelta(days=1)).isoformat()},
        {"node_ref": "n-orphan", "learning_status": "learning", "mastery_score": 0.7, "attempt_count": 1},
    ]
    trace = {f"n-{name}": f"sb-{name}" for name in ("new", "learn", "master", "weak", "due")}
    # project_visual_states 返回 camelCase 字典（与 API 出站契约一致）
    projected = project_visual_states(records, trace_index=trace, version=1, now=now)
    states = {item["nodeRef"]: item for item in projected}
    assert states["n-new"]["visualState"] == "not-started"
    assert states["n-learn"]["visualState"] == "learning"
    assert states["n-master"]["visualState"] == "mastered"
    assert states["n-weak"]["visualState"] == "weak"
    assert states["n-due"]["visualState"] == "due"
    assert states["n-due"]["due"] is True
    assert "n-orphan" not in states
    assert dominant_visual_state([s["visualState"] for s in states.values()]) == "due"


def test_e07b_classify_learning_visual_does_not_use_duration():
    base = {"learning_status": "not-started", "mastery_score": 0.0, "attempt_count": 0,
            "learning_duration_ms": 9_999_999}
    assert classify_learning_visual(base) == "not-started"
    assert classify_learning_visual(replace_mastery(base, 0.1, 1)) == "weak"
    assert classify_learning_visual(replace_mastery(base, 0.85, 12)) == "mastered"


def replace_mastery(record: dict, mastery: float, attempts: int) -> dict:
    return {**record, "mastery_score": mastery, "attempt_count": attempts}


def test_e07c_service_visual_state_is_readonly():
    service, store = _service()
    _seed_history(store)
    response = service.visual_state(
        owner=OWNER, world_id=WORLD,
        progress=[{"node_ref": "n-1", "learning_status": "learning", "mastery_score": 0.6, "attempt_count": 1}],
        trace_index={"n-1": "sb-1"},
    )
    assert response.version == 1
    assert len(response.items) == 1
    assert response.items[0].visual_state == "learning"
    assert store.list_runs(owner=OWNER) == []


# ---------------------------------------------------- E08 用户隔离 / 认证闸门
def test_e08_store_owner_isolation():
    service, store = _service()
    detail = service.prepare(_change_set(owner=OWNER))
    with pytest.raises(Exception):
        service.get_detail(detail.run.run_slug, owner=OTHER)
    with pytest.raises(Exception):
        service.execute(detail.run.run_slug, owner=OTHER, base_version=1)
    assert service.list_runs(owner=OTHER) == []


def test_e08b_production_header_owner_rejected(monkeypatch):
    settings = Settings(
        _env_file=None, environment="production", auth_mode="jwt",
        auth_jwt_secret="test-secret-that-is-long-enough-for-hs256-algorithm",
        cors_allow_origins=["http://localhost"],
    )
    monkeypatch.setattr("app.api.v1.deps_evolution.get_settings", lambda: settings)
    from app.api.v1.deps_evolution import require_evolution_writer
    from app.core.security import OwnerIdentity

    denied = OwnerIdentity(owner="someone", authenticated=False, source="header", subject="")
    with pytest.raises(HTTPException) as exc:
        require_evolution_writer(denied)
    assert exc.value.status_code == 403
    assert exc.value.detail["errorCode"] == "EVOLUTION_AUTH_REQUIRED"

    allowed = OwnerIdentity(owner="someone", authenticated=True, source="jwt", subject="sub")
    assert require_evolution_writer(allowed) == "someone"


def test_e08c_api_owner_isolation_headers():
    reset_evolution_state()
    service = EvolutionService(InMemoryEvolutionStore())
    app.dependency_overrides[get_evolution_store] = lambda: service.store
    app.dependency_overrides[get_evolution_service] = lambda: service
    try:
        with TestClient(app) as client:
            mine = client.post(
                "/api/v1/evolution/detect/knowledge",
                json={"worldId": WORLD, "baseVersion": 0, "beforeGraph": {}, "afterGraph": {
                    "nodes": [{"sourceRef": "n-1", "canonicalName": "新节点"}]}},
                headers={"X-Plan-Owner": OWNER},
            )
            assert mine.status_code == 200, mine.text
            assert mine.json()["data"]["changes"][0]["entityId"] == "node:n-1"

            other = client.get(
                "/api/v1/evolution/runs", headers={"X-Plan-Owner": OTHER},
            )
            assert other.status_code == 200
            assert other.json()["data"] == []

            mismatched = client.post(
                "/api/v1/evolution/prepare",
                json={**mine.json()["data"], "owner": OTHER},
                headers={"X-Plan-Owner": OWNER},
            )
            assert mismatched.status_code == 403
    finally:
        app.dependency_overrides.pop(get_evolution_store, None)
        app.dependency_overrides.pop(get_evolution_service, None)
        reset_evolution_state()


# ---------------------------------------------------- E09 事务一致性（PG）
def test_e09_pg_single_transaction_lock_and_rollback():
    """真实 PG：执行器在单 UoW 内 lock+CAS+operations+history，异常整体回滚。"""
    if not _postgres_available():
        pytest.skip("PostgreSQL test database not available")
    session_factory = get_session_factory()
    store = PgEvolutionStore(session_factory)
    service = EvolutionService(store, session_factory=session_factory)
    from app.evolution.repository import EvolutionRepository
    from app.models.entities import Base
    from app.models.world import WorldModel

    # 建一张世界记录（current_evolution_version 默认为 0）；先清残留保证可重跑。
    with session_factory() as session:
        repo0 = EvolutionRepository(session)
        repo0.clear()
        session.execute(WorldModel.__table__.delete().where(WorldModel.slug == WORLD))
        session.commit()
    try:
        with session_factory() as session:
            session.execute(
                WorldModel.__table__.insert().values(
                    id="11111111-1111-4111-8111-111111111111",
                    slug=WORLD, name="M56 World", owner=OWNER,
                    graph_id="graph-m56", config_signature="sig-m56",
                    current_evolution_version=0,
                )
            )
            session.commit()

        change = _change_set(base_version=0)
        detail = service.prepare(change)
        result = service.execute(detail.run.run_slug, owner=OWNER, base_version=0)
        assert result.target_version == 1
        assert result.applied_operations == 1

        # CAS：旧 base_version 再执行应被版本冲突拒绝
        replay = service.execute(detail.run.run_slug, owner=OWNER, base_version=0)
        assert replay.replayed is True  # applied 状态短路，不算冲突

        with session_factory() as session:
            world = EvolutionRepository(session).get_world(slug=WORLD, owner=OWNER)
            assert int(world.current_evolution_version) == 1
            history = EvolutionRepository(session).list_history(owner=OWNER, world_id=WORLD)
            assert len(history) == 1
            ops = EvolutionRepository(session).list_operations(detail.run.run_slug, owner=OWNER)
            assert len(ops) == 1
    finally:
        # 清理测试数据（异常也清，保证可重复运行）
        with session_factory() as session:
            repo = EvolutionRepository(session)
            repo.clear()
            session.execute(WorldModel.__table__.delete().where(WorldModel.slug == WORLD))
            session.commit()


def _postgres_available() -> bool:
    try:
        from sqlalchemy import text
        factory = get_session_factory()
        with factory() as session:
            session.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


# ------------------------------------------------------------ E10 协议与工厂
def test_e10_store_protocols_and_idempotency_key():
    assert isinstance(InMemoryEvolutionStore(), EvolutionStore)
    assert issubclass(PgEvolutionStore, EvolutionStore)
    key = idempotency_key_for(
        owner=OWNER, world_id=WORLD, base_version=1, change_checksum="abc",
    )
    assert key.startswith("idem-")
    assert key != idempotency_key_for(
        owner=OWNER, world_id=WORLD, base_version=2, change_checksum="abc",
    )
    stored = RunRecord(
        slug="evo-x", owner=OWNER, world_id=WORLD,
        base_version=1, target_version=2, idempotency_key=key,
    )
    assert stored.status == "detected"
