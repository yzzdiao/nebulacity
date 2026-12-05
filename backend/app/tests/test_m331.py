"""M3.3.1 工程审查修复验收测试（真连库，不伪造）。

覆盖：
- P0-1 条件依赖注入：Mock 模式零 Engine/Session；PG 模式共享 Session；生产禁 Mock。
- P0-2 building_knowledge 唯一真源：关联表增删改顺序 → API 立即可见；删关联不删节点；非法节点被拒。
- P1-1 两城市隔离：world 查询按 city_id 过滤建筑/知识/关系。
"""
from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text, select, func
from sqlalchemy.orm import Session

from app.api.v1 import deps as deps_module
from app.api.v1.deps import _PgContext
from app.core.config import Settings
from app.core.database import get_test_engine, get_test_session_factory
from app.core.uow import unit_of_work
from app.data.seed import seed_database
from app.main import app
from app.models import (
    BuildingKnowledgeModel,
    BuildingModel,
    CityModel,
    DistrictModel,
    KnowledgeNodeModel,
    UserModel,
)
from app.repositories import (
    PgBuildingRepository,
    PgKnowledgeRepository,
    PgRelationRepository,
)

pytestmark = pytest.mark.integration


def _pg_enabled() -> bool:
    try:
        with get_test_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _pg_enabled(), reason="PG test database not reachable")


@pytest.fixture(scope="module")
def seeded_session() -> Generator[Session, None, None]:
    factory = get_test_session_factory()
    with factory() as session:
        for table in (
            "building_knowledge", "learning_records", "learning_sources",
            "knowledge_relations", "buildings", "knowledge_nodes",
            "districts", "cities", "users",
        ):
            session.execute(text(f"TRUNCATE TABLE {table} CASCADE"))
        session.commit()
        with unit_of_work(session) as uow:
            seed_database(uow.session)
        yield session
        session.rollback()


@pytest.fixture
def pg_client(seeded_session: Session) -> Generator[TestClient, None, None]:
    """通过真实 deps 注入测试库 Session（覆盖 _conditional_session），走完整 Service/Repo 链路。"""
    def _test_session() -> Generator[Session, None, None]:
        yield seeded_session

    app.dependency_overrides[deps_module._conditional_session] = _test_session
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


# ---------- P0-1 ----------

def test_mock_mode_never_creates_session(monkeypatch):
    """Mock 模式：即使 get_session 被替换成必炸函数也不得被调用。"""
    def _boom():
        raise AssertionError("get_session called in mock mode")

    monkeypatch.setattr(deps_module, "get_session", _boom)
    client = TestClient(app)
    r = client.get("/api/v1/cities")
    assert r.status_code == 200
    assert r.json()["data"]


def test_pg_context_shares_one_session(seeded_session: Session):
    ctx = _PgContext(seeded_session)
    assert ctx.city_service._repository is ctx.repositories[0]
    assert ctx.building_service._repository is ctx.repositories[1]
    assert ctx.knowledge_service._repository is ctx.repositories[2]
    assert ctx.relation_service._relations is ctx.repositories[3]
    assert ctx.world_service._cities is ctx.repositories[0]
    assert ctx.world_service._buildings is ctx.repositories[1]
    assert ctx.world_service._relations is ctx.repositories[3]


def test_production_mock_rejected():
    with pytest.raises(RuntimeError, match="production"):
        Settings(environment="production", repository_backend="mock").validate_repository_backend()


# ---------- P0-2 ----------

def _ids(session: Session, building_slug: str) -> list[str]:
    b = session.scalar(select(BuildingModel).where(BuildingModel.slug == building_slug))
    assert b is not None
    rows = session.execute(
        select(KnowledgeNodeModel.slug)
        .join(BuildingKnowledgeModel, BuildingKnowledgeModel.knowledge_node_id == KnowledgeNodeModel.id)
        .where(BuildingKnowledgeModel.building_id == b.id)
        .order_by(BuildingKnowledgeModel.order_index)
    ).all()
    return [r[0] for r in rows]


def test_association_table_is_source_of_truth(pg_client: TestClient, seeded_session: Session):
    original = _ids(seeded_session, "core-ai-tower")
    assert original[0] == "core-kn-00"

    # 改顺序：把第二个节点提到最前（order_index 必须 >= 0，故用相对值互换）
    b = seeded_session.scalar(select(BuildingModel).where(BuildingModel.slug == "core-ai-tower"))
    first = seeded_session.scalar(select(KnowledgeNodeModel).where(KnowledgeNodeModel.slug == original[0]))
    second = seeded_session.scalar(select(KnowledgeNodeModel).where(KnowledgeNodeModel.slug == original[1]))
    with unit_of_work(seeded_session) as uow:
        uow.session.execute(
            text("UPDATE building_knowledge SET order_index = 99 WHERE building_id = :bid AND knowledge_node_id = :kid"),
            {"bid": b.id, "kid": first.id},
        )
        uow.session.execute(
            text("UPDATE building_knowledge SET order_index = 0 WHERE building_id = :bid AND knowledge_node_id = :kid"),
            {"bid": b.id, "kid": second.id},
        )
    detail = pg_client.get("/api/v1/buildings/core-ai-tower").json()["data"]
    knowledge = pg_client.get("/api/v1/buildings/core-ai-tower/knowledge").json()["data"]
    assert detail["knowledgeNodeIds"][0] == original[1]
    assert [n["id"] for n in knowledge] == detail["knowledgeNodeIds"]

    # 恢复（first -> 0, second -> 1）
    with unit_of_work(seeded_session) as uow:
        uow.session.execute(
            text("UPDATE building_knowledge SET order_index = 0 WHERE building_id = :bid AND knowledge_node_id = :kid"),
            {"bid": b.id, "kid": first.id},
        )
        uow.session.execute(
            text("UPDATE building_knowledge SET order_index = 1 WHERE building_id = :bid AND knowledge_node_id = :kid"),
            {"bid": b.id, "kid": second.id},
        )


def test_delete_link_keeps_node(pg_client: TestClient, seeded_session: Session):
    original = _ids(seeded_session, "core-ai-tower")
    removed = original[-1]
    b = seeded_session.scalar(select(BuildingModel).where(BuildingModel.slug == "core-ai-tower"))
    with unit_of_work(seeded_session) as uow:
        uow.session.execute(
            text("DELETE FROM building_knowledge WHERE building_id = :bid AND knowledge_node_id = (SELECT id FROM knowledge_nodes WHERE slug = :slug)"),
            {"bid": b.id, "slug": removed},
        )
    assert removed not in pg_client.get("/api/v1/buildings/core-ai-tower").json()["data"]["knowledgeNodeIds"]
    # 知识节点本身还在
    assert pg_client.get(f"/api/v1/knowledge/{removed}").status_code == 200

    # 恢复关联
    node = seeded_session.scalar(select(KnowledgeNodeModel).where(KnowledgeNodeModel.slug == removed))
    with unit_of_work(seeded_session) as uow:
        uow.session.add(BuildingKnowledgeModel(building_id=b.id, knowledge_node_id=node.id, order_index=len(original) - 1))


def test_invalid_link_node_rejected(seeded_session: Session):
    b = seeded_session.scalar(select(BuildingModel).where(BuildingModel.slug == "core-ai-tower"))
    with pytest.raises(Exception):
        with unit_of_work(seeded_session) as uow:
            uow.session.execute(
                text("INSERT INTO building_knowledge (building_id, knowledge_node_id, order_index) "
                     "VALUES (:bid, '00000000-0000-0000-0000-000000000000'::uuid, 99)"),
                {"bid": b.id},
            )
            uow.session.flush()


# ---------- P1-1 ----------

@pytest.fixture(scope="module")
def second_city(seeded_session: Session) -> Generator[CityModel, None, None]:
    with unit_of_work(seeded_session) as uow:
        owner = uow.session.scalar(select(UserModel).limit(1))
        assert owner is not None
        city = CityModel(
            slug="other-city", name="Other City", description="isolated fixture",
            config={"totalUnits": 1}, owner_id=owner.id,
        )
        uow.session.add(city)
        uow.session.flush()
        district = DistrictModel(
            city_id=city.id, slug="other-district", name="Other", cn_name="他城",
            center_x=0, center_y=0, radius=10, accent="#fff", signature="test", order_index=0
        )
        uow.session.add(district)
        uow.session.flush()
        building = BuildingModel(
            slug="other-building", district_id=district.id, name="Other Building",
            building_type="energy-core", x=0, y=0, z=0,
            visual_config={"kind": "energy-core", "type": "other", "height": 1, "footprint": {"width": 1, "depth": 1}}
        )
        uow.session.add(building)
        uow.session.flush()
        node = KnowledgeNodeModel(
            slug="other-kn", title="Other Knowledge", content="", node_type="concept",
            difficulty="foundation", metadata_json={"district_slug": "other-district"}
        )
        uow.session.add(node)
        uow.session.flush()
    yield city
    with unit_of_work(seeded_session) as uow:
        # 先删关联（本 fixture 没建关联，防御性清理），再删建筑/区/城
        uow.session.execute(text("DELETE FROM building_knowledge WHERE building_id IN (SELECT id FROM buildings WHERE slug = 'other-building')"))
        uow.session.execute(text("DELETE FROM buildings WHERE slug = 'other-building'"))
        uow.session.execute(text("DELETE FROM knowledge_nodes WHERE slug = 'other-kn'"))
        uow.session.execute(text("DELETE FROM districts WHERE slug = 'other-district'"))
        uow.session.execute(text("DELETE FROM cities WHERE slug = 'other-city'"))


def test_two_cities_world_isolation(seeded_session: Session, second_city: CityModel):
    """P1-1：验证 city_id 过滤确实把第二城市数据挡在世界视图之外。

    注：DistrictMetaSchema.id / BuildingSpecSchema.district_id 是 M3.1 锁定的 Literal
    （仅四城区 + core），第二城市的 district slug "other-district" 不在其中，一旦经
    Pydantic 序列化第二城市对象就 ValidationError——这是既定契约边界，不是隔离缺陷。
    故采用「SQL 直证 B 城数据已落库 + A 城查询结果不受其影响」的组合断言，
    聚焦 city_id 过滤本身，不触发第二城市的 Schema 序列化。
    """
    buildings = PgBuildingRepository(seeded_session)
    knowledge = PgKnowledgeRepository(seeded_session)
    relations = PgRelationRepository(seeded_session)

    # 1) SQL 直证：第二城市的建筑与知识节点确实已写入库（排除 fixture 未生效的假阳性）
    b_building_count = seeded_session.execute(
        text(
            "SELECT count(*) FROM buildings b "
            "JOIN districts d ON b.district_id = d.id "
            "JOIN cities c ON d.city_id = c.id WHERE c.slug = 'other-city'"
        )
    ).scalar_one()
    b_node_slugs = seeded_session.execute(
        text(
            "SELECT n.slug FROM knowledge_nodes n "
            "JOIN districts d ON n.metadata->>'district_slug' = d.slug "
            "JOIN cities c ON d.city_id = c.id WHERE c.slug = 'other-city'"
        )
    ).scalars().all()
    assert b_building_count == 1, f"第二城市建筑未落库: {b_building_count}"
    assert "other-kn" in b_node_slugs, f"第二城市知识节点未落库: {b_node_slugs}"

    # 2) 过滤侧：城市 A 的查询完全不受 B 城数据影响
    a_buildings = {b.id for b in buildings.list_buildings(city_id="nebulacity")}
    a_nodes = {n.id for n in knowledge.list_knowledge(city_id="nebulacity")}
    assert len(a_buildings) == 33
    assert "other-building" not in a_buildings
    assert "other-kn" not in a_nodes

    # 3) 关系隔离：城市 A 的关系里不出现 B 城节点
    a_relations = relations.list_relations(city_id="nebulacity")
    assert all(
        r.source_id != "other-kn" and r.target_id != "other-kn"
        for r in a_relations
    )

    # 4) 顶层聚合：WorldService 对城市 A 的结果与 Repository 同源、33 栋
    ctx = _PgContext(seeded_session)
    world_a = ctx.world_service.get_world("nebulacity")
    assert len(world_a.buildings) == 33
    assert all(b.id != "other-building" for b in world_a.buildings)
    assert all(n.id != "other-kn" for n in world_a.knowledge_nodes)
