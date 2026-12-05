"""Repository / Service 独立测试：证明分层可脱离 HTTP 使用。"""
from __future__ import annotations

import pytest

from app.repositories import build_mock_repositories_full
from app.services import (
    BuildingService,
    CityService,
    KnowledgeService,
    NotFoundError,
    RelationService,
    WorldService,
)


def test_repository_independent() -> None:
    """8a. Repository 可独立实例化并读取种子数据。"""
    city_repo, building_repo, knowledge_repo, relation_repo = (
        build_mock_repositories_full()
    )
    assert city_repo.get_city("nebulacity") is not None
    assert city_repo.get_city("wrong") is None
    assert len(city_repo.list_cities()) == 1
    assert len(city_repo.list_cities()[0].districts) == 4
    assert city_repo.get_district("rag-research") is not None
    assert building_repo.get_building("core-ai-tower") is not None
    assert len(building_repo.list_buildings("python-backend")) == 8
    assert knowledge_repo.get_knowledge("core-kn-00") is not None
    assert len(knowledge_repo.list_knowledge("python-backend")) == 16
    # 关系是派生数据，但必须能独立读取且非空。
    assert len(relation_repo.list_relations()) > 0
    assert len(relation_repo.list_relations("core-kn-00")) > 0


def test_service_independent(services) -> None:
    """8b. Service 可独立实例化并执行业务校验。"""
    city_service, building_service, knowledge_service, relation_service, world_service = (
        services
    )
    assert city_service.get_city("nebulacity").id == "nebulacity"
    # Pydantic 内部属性是 snake_case，别名只在序列化时生效。
    assert city_service.get_district("model-engineering").meta.cn_name == "模型工程区"
    assert building_service.get_building("core-ai-tower").height == 236
    assert knowledge_service.get_knowledge("core-kn-00").difficulty == "foundation"

    # 关系服务：节点存在时返回边，节点不存在时报 knowledge node 而不是空数组。
    assert relation_service.list_relations_for_knowledge("core-kn-00")
    # 世界聚合：一次拿齐四类数据。
    world = world_service.get_world("nebulacity")
    assert world.city_id == "nebulacity"
    assert len(world.buildings) == 33
    assert len(world.knowledge_nodes) == 72
    assert len(world.relations) > 0
    # 建筑 -> 知识：只返回该楼声明的节点，顺序即声明顺序。
    building = building_service.get_building("core-ai-tower")
    nodes = world_service.get_building_knowledge("core-ai-tower")
    assert [node.id for node in nodes] == building.knowledge_node_ids

    with pytest.raises(NotFoundError):
        city_service.get_city("wrong")
    with pytest.raises(NotFoundError):
        building_service.get_building("wrong")
    with pytest.raises(NotFoundError):
        knowledge_service.get_knowledge("wrong")
    with pytest.raises(NotFoundError):
        relation_service.list_relations_for_knowledge("wrong")
    with pytest.raises(NotFoundError):
        world_service.get_world("wrong")
    with pytest.raises(NotFoundError):
        world_service.get_building_knowledge("wrong")


def test_repositories_share_single_store() -> None:
    """8c. 四个 Repository 共享同一 store：building 声明的节点必须查得到。"""
    city_repo, building_repo, knowledge_repo, relation_repo = (
        build_mock_repositories_full()
    )
    for building in building_repo.list_buildings():
        for knowledge_id in building.knowledge_node_ids:
            assert knowledge_repo.get_knowledge(knowledge_id) is not None, (
                f"{building.id} 声明了不存在的知识节点 {knowledge_id}"
            )
    # 关系的两端也必须真实存在。
    for relation in relation_repo.list_relations():
        assert knowledge_repo.get_knowledge(relation.source_id) is not None
        assert knowledge_repo.get_knowledge(relation.target_id) is not None
    assert city_repo.get_city("nebulacity") is not None


def test_relation_derivation_is_deterministic() -> None:
    """8d. 派生关系必须幂等：两次构建得到完全相同的 id 集合。"""
    _, _, _, first = build_mock_repositories_full()
    _, _, _, second = build_mock_repositories_full()
    assert sorted(first.list_relations().__iter__(), key=lambda r: r.id) == sorted(
        second.list_relations().__iter__(), key=lambda r: r.id
    )
    types = {relation.relation_type for relation in first.list_relations()}
    assert types == {"prerequisite", "related"}
    for relation in first.list_relations():
        assert 0.0 < relation.weight <= 1.0
        assert relation.source_id != relation.target_id


def test_world_service_does_not_leak_orm() -> None:
    """8e. world 返回的是 Schema 而非 ORM Model（可被 Pydantic 校验）。"""
    city_repo, building_repo, knowledge_repo, relation_repo = (
        build_mock_repositories_full()
    )
    service = WorldService(
        city_repo, building_repo, KnowledgeService(knowledge_repo), relation_repo
    )
    world = service.get_world("nebulacity")
    dumped = world.model_dump(by_alias=True)
    assert set(dumped) == {
        "cityId",
        "name",
        "description",
        "stats",
        "buildings",
        "knowledgeNodes",
        "relations",
    }
    assert dumped["buildings"][0]["kind"] in {
        "knowledge-tower",
        "research-building",
        "data-center",
        "residential-tower",
        "energy-core",
    }
