"""PostgreSQL 集成测试（M3.2 §8）：13 项验收，跑在独立 nebulacity_test 库。

前置：`alembic upgrade head` 已对 test DSN 执行（脚本检查版本，缺则 fail 提示）。
清场策略：每个模块级 fixture 只 seed 一次；写事务用 uow 显式回滚/提交，
读断言不依赖执行顺序。真连库，不 mock 不伪造。
"""
from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.v1.deps import get_city_service, get_repositories
from app.core.config import get_settings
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
    KnowledgeRelationModel,
    LearningRecordModel,
    UserModel,
)
from app.repositories import PgCityRepository, PgKnowledgeRepository, PgRelationRepository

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


@pytest.fixture(scope="module")
def seeded_session() -> Generator[Session, None, None]:
    factory = get_test_session_factory()
    with factory() as session:
        # 清场：TRUNCATE 一次，保证重复跑测试结果稳定。
        for table in (
            "building_knowledge",
            "learning_records",
            "learning_sources",
            "knowledge_relations",
            "buildings",
            "knowledge_nodes",
            "districts",
            "cities",
            "users",
        ):
            session.execute(text(f"TRUNCATE TABLE {table} CASCADE"))
        session.commit()
        with unit_of_work(session) as uow:
            seed_database(uow.session)
        yield session
        session.rollback()


def _client() -> TestClient:
    # 显式依赖覆盖：测试不走环境变量切换，保证 Mock 基线不受污染。
    def _pg_repos():
        with get_test_session_factory()() as session:
            yield (
                PgCityRepository(session),
                None,
                PgKnowledgeRepository(session),
                PgRelationRepository(session),
            )

    app.dependency_overrides[get_repositories] = _pg_repos
    return TestClient(app)


# 1. 数据库连接与迁移版本
def test_pg_connection_and_migration():
    with get_test_engine().connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    assert version and len(version) >= 12


# 2. 幂等种子：重复 seed 行数不变
def test_seed_idempotent(seeded_session: Session):
    before = seeded_session.scalar(select(func.count()).select_from(KnowledgeNodeModel))
    with unit_of_work(seeded_session) as uow:
        seed_database(uow.session)
    after = seeded_session.scalar(select(func.count()).select_from(KnowledgeNodeModel))
    assert before == after == 72


# 3. 实体数量完整
def test_all_entity_counts(seeded_session: Session):
    expected = {
        UserModel: 1,
        CityModel: 1,
        DistrictModel: 5,
        BuildingModel: 33,
        KnowledgeNodeModel: 72,
        BuildingKnowledgeModel: 156,
        KnowledgeRelationModel: 69,
        LearningRecordModel: 72,
    }
    for model, count in expected.items():
        actual = seeded_session.scalar(select(func.count()).select_from(model))
        assert actual == count, f"{model.__tablename__}: {actual} != {count}"


# 4. UUID 主键 + slug 唯一
def test_uuid_primary_keys_and_unique_slugs(seeded_session: Session):
    node = seeded_session.scalar(
        select(KnowledgeNodeModel).where(KnowledgeNodeModel.slug == "core-kn-00")
    )
    assert node is not None
    assert len(str(node.id).split("-")) == 5
    dup = seeded_session.scalar(
        select(func.count()).select_from(KnowledgeNodeModel).where(KnowledgeNodeModel.slug == "core-kn-00")
    )
    assert dup == 1


# 5. 城区 core 演示标识
def test_core_district_is_demo_flag(seeded_session: Session):
    core = seeded_session.scalar(select(DistrictModel).where(DistrictModel.slug == "core"))
    assert core is not None and core.is_demo_core is True
    real = seeded_session.scalar(
        select(DistrictModel).where(DistrictModel.slug == "agent-architecture")
    )
    assert real is not None and real.is_demo_core is False


# 6. 建筑 ↔ 知识 关联顺序
def test_building_knowledge_order(seeded_session: Session):
    rows = seeded_session.execute(
        select(KnowledgeNodeModel.slug, BuildingKnowledgeModel.order_index)
        .join(BuildingKnowledgeModel, BuildingKnowledgeModel.knowledge_node_id == KnowledgeNodeModel.id)
        .join(BuildingModel, BuildingModel.id == BuildingKnowledgeModel.building_id)
        .where(BuildingModel.slug == "core-ai-tower")
        .order_by(BuildingKnowledgeModel.order_index)
    ).all()
    assert [r[1] for r in rows] == list(range(8))
    assert rows[0][0] == "core-kn-00"


# 7. 关系约束：无自环、无重复边
def test_relation_constraints(seeded_session: Session):
    dup = seeded_session.execute(
        text(
            "SELECT source_node_id, target_node_id, relation_type, count(*) "
            "FROM knowledge_relations GROUP BY 1,2,3 HAVING count(*) > 1"
        )
    ).all()
    assert dup == []
    loops = seeded_session.scalar(
        select(func.count())
        .select_from(KnowledgeRelationModel)
        .where(
            KnowledgeRelationModel.source_node_id == KnowledgeRelationModel.target_node_id
        )
    )
    assert loops == 0


# 8. CHECK 约束：非法难度被拒
def test_difficulty_check_constraint(seeded_session: Session):
    with pytest.raises(Exception):
        with unit_of_work(seeded_session) as uow:
            uow.session.add(
                KnowledgeNodeModel(
                    slug="bad-node",
                    title="bad",
                    content="",
                    node_type="concept",
                    difficulty="impossible",
                    metadata_json={},
                )
            )
            uow.session.flush()


# 9. FK 约束：删除被引用知识节点被 RESTRICT
def test_knowledge_node_restrict_on_delete(seeded_session: Session):
    node = seeded_session.scalar(
        select(KnowledgeNodeModel).where(KnowledgeNodeModel.slug == "core-kn-00")
    )
    with pytest.raises(Exception):
        with unit_of_work(seeded_session) as uow:
            uow.session.delete(uow.session.merge(node))
            uow.session.flush()


# 10. 事务原子性：中途失败整体回滚
def test_transaction_rollback(seeded_session: Session):
    before = seeded_session.scalar(select(func.count()).select_from(UserModel))
    with pytest.raises(RuntimeError):
        with unit_of_work(seeded_session) as uow:
            uow.session.add(UserModel(slug="temp-user", display_name="temp"))
            uow.session.flush()
            raise RuntimeError("force rollback")
    after = seeded_session.scalar(select(func.count()).select_from(UserModel))
    assert before == after


# 11. PG Repository 返回与 M3.1 相同 Schema
def test_pg_repository_schema_contract(seeded_session: Session):
    repo = PgCityRepository(seeded_session)
    city = repo.get_city("nebulacity")
    assert city.id == "nebulacity"
    assert city.stats.building_count == 33
    assert city.stats.district_count == 4
    assert [d.id for d in city.districts] == [
        "agent-architecture",
        "rag-research",
        "model-engineering",
        "python-backend",
    ]


# 12. 404 由 NotFoundError 表示
def test_pg_repository_not_found(seeded_session: Session):
    from app.services.exceptions import NotFoundError

    with pytest.raises(NotFoundError):
        PgKnowledgeRepository(seeded_session).get_knowledge("does-not-exist")
    with pytest.raises(NotFoundError):
        PgCityRepository(seeded_session).get_city("nope")


# 13. 关系 endpoint 数据与派生规则一致
def test_pg_relation_repository(seeded_session: Session):
    repo = PgRelationRepository(seeded_session)
    all_relations = repo.list_relations()
    assert len(all_relations) == 69
    related = repo.list_relations("core-kn-00")
    assert related
    assert all(r.source_id == "core-kn-00" or r.target_id == "core-kn-00" for r in related)
    weight = [r.weight for r in all_relations]
    assert all(0.0 <= w <= 1.0 for w in weight)
