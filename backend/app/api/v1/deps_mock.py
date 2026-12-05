"""Mock 依赖装配：M3.1 基线，进程内共享一份 store。"""
from __future__ import annotations

from functools import lru_cache

from app.repositories.mock import FullRepositories, build_mock_repositories_full
from app.services import (
    BuildingService,
    CityService,
    KnowledgeService,
    RelationService,
    WorldService,
)


@lru_cache
def _mock_repositories() -> FullRepositories:
    """全局共享一份 store：所有 Service 看到同一份种子数据。"""
    return build_mock_repositories_full()


@lru_cache
def _mock_services() -> tuple[
    CityService, BuildingService, KnowledgeService, RelationService, WorldService
]:
    city_repo, building_repo, knowledge_repo, relation_repo = _mock_repositories()
    knowledge_service = KnowledgeService(knowledge_repo)
    return (
        CityService(city_repo),
        BuildingService(building_repo),
        knowledge_service,
        RelationService(relation_repo, knowledge_repo),
        WorldService(city_repo, building_repo, knowledge_service, relation_repo),
    )


def get_mock_repositories() -> FullRepositories:
    return _mock_repositories()


def get_mock_city_service() -> CityService:
    return _mock_services()[0]


def get_mock_building_service() -> BuildingService:
    return _mock_services()[1]


def get_mock_knowledge_service() -> KnowledgeService:
    return _mock_services()[2]


def get_mock_relation_service() -> RelationService:
    return _mock_services()[3]


def get_mock_world_service() -> WorldService:
    return _mock_services()[4]


__all__ = [
    "get_mock_building_service",
    "get_mock_city_service",
    "get_mock_knowledge_service",
    "get_mock_repositories",
    "get_mock_relation_service",
    "get_mock_world_service",
]
