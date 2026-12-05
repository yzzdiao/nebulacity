"""pytest 全局 fixture。

HTTP 链路测试使用 fastapi.testclient.TestClient —— 它底层就是 httpx.Client，
因此满足「pytest + httpx」要求，同时免去 pytest-asyncio 的额外依赖与事件循环配置。
Repository / Service 独立测试直接实例化，不经过 HTTP。

五个 Service 共用 build_mock_repositories_full() 的同一份 store：如果各自
新建 store，world 聚合里的 building.knowledgeNodeIds 就会查不到节点。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.repositories import build_mock_repositories_full
from app.services import (
    BuildingService,
    CityService,
    KnowledgeService,
    RelationService,
    WorldService,
)

Services = tuple[
    CityService, BuildingService, KnowledgeService, RelationService, WorldService
]


@pytest.fixture
def client() -> TestClient:
    """走 ASGI 应用，真实命中路由 / Schema / 依赖注入。"""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def services() -> Services:
    """不经过 HTTP 的 Service 实例，用于独立层测试。"""
    city_repo, building_repo, knowledge_repo, relation_repo = (
        build_mock_repositories_full()
    )
    knowledge_service = KnowledgeService(knowledge_repo)
    return (
        CityService(city_repo),
        BuildingService(building_repo),
        knowledge_service,
        RelationService(relation_repo, knowledge_repo),
        WorldService(city_repo, building_repo, knowledge_service, relation_repo),
    )
