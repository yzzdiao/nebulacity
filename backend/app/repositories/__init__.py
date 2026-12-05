"""数据访问层：抽象接口 + 可替换的 Mock / PostgreSQL 实现。"""

from app.repositories.base import (
    BuildingRepository,
    CityRepository,
    KnowledgeRepository,
    RelationRepository,
)
from app.repositories.mock import (
    FullRepositories,
    MockBuildingRepository,
    MockCityRepository,
    MockKnowledgeRepository,
    MockRelationRepository,
    build_mock_repositories,
    build_mock_repositories_full,
)
from app.repositories.postgres import (
    PgBuildingRepository,
    PgCityRepository,
    PgKnowledgeRepository,
    PgRelationRepository,
)

__all__ = [
    "BuildingRepository",
    "CityRepository",
    "FullRepositories",
    "KnowledgeRepository",
    "MockBuildingRepository",
    "MockCityRepository",
    "MockKnowledgeRepository",
    "MockRelationRepository",
    "PgBuildingRepository",
    "PgCityRepository",
    "PgKnowledgeRepository",
    "PgRelationRepository",
    "RelationRepository",
    "build_mock_repositories",
    "build_mock_repositories_full",
]
