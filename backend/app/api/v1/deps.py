"""依赖注入中心：Repository / Service 的唯一装配点（M3.3.1 P0-1）。

Mock / PostgreSQL 由 `REPOSITORY_BACKEND` 环境变量选择，默认 mock 保 M3.1 回归。
生产环境强制 postgres，`get_settings()` 启动时即校验，禁止静默回退。

关键约束（M3.3.1）：
1. Mock 模式**绝不创建** PostgreSQL Engine / Session —— `_conditional_session`
   在非 postgres 后端直接 yield None，不触碰 get_session()。
2. 只有 `REPOSITORY_BACKEND=postgres` 才注入真实 Session。
3. 同一请求内四个 Repository 共享同一个 Session，且共享同一套 Service 实例 ——
   靠 FastAPI 的依赖缓存（同一请求内 `_pg_context` 只解析一次）。
4. PG 模式缺驱动 / DSN 方言错误时给清晰 RuntimeError，禁止回退 Mock。
"""
from __future__ import annotations

from collections.abc import Generator

from fastapi import Depends
from sqlalchemy.orm import Session

from app.api.v1.deps_mock import (
    get_mock_building_service,
    get_mock_city_service,
    get_mock_knowledge_service,
    get_mock_relation_service,
    get_mock_repositories,
    get_mock_world_service,
)
from app.core.config import get_settings
from app.core.database import get_session
from app.repositories import (
    PgBuildingRepository,
    PgCityRepository,
    PgKnowledgeRepository,
    PgRelationRepository,
)
from app.repositories.mock import FullRepositories
from app.services import (
    BuildingService,
    CityService,
    KnowledgeService,
    RelationService,
    WorldService,
)


def _use_postgres() -> bool:
    return get_settings().repository_backend.strip().lower() == "postgres"


def _require_pg_driver() -> None:
    """PG 模式启动前主动校验驱动与 DSN 方言；失败给清晰错误，绝不回退 Mock。"""
    dsn = get_settings().database_url
    if not dsn.startswith("postgresql+psycopg://"):
        raise RuntimeError(
            "REPOSITORY_BACKEND=postgres requires a 'postgresql+psycopg://' DSN, "
            f"got {dsn.split('://')[0]!r}:// — install psycopg and fix DATABASE_URL"
        )
    try:
        import psycopg  # noqa: F401  # 仅探测驱动是否可导入
    except ImportError as exc:  # pragma: no cover - 取决于部署环境是否装驱动
        raise RuntimeError(
            "REPOSITORY_BACKEND=postgres requires the 'psycopg' driver; "
            "install it with `pip install 'psycopg[binary]==3.2.10'`. "
            "Automatic fallback to Mock is forbidden."
        ) from exc


def _conditional_session() -> Generator[Session | None, None, None]:
    """条件化 Session 依赖：Mock 模式 yield None，零 Engine / Session 创建。"""
    if not _use_postgres():
        yield None
        return
    _require_pg_driver()
    yield from get_session()


class _PgContext:
    """一次请求内的全部 PG 依赖，共享同一 Session 与同一套 Repository。"""

    def __init__(self, session: Session) -> None:
        _require_pg_driver()
        city_repo = PgCityRepository(session)
        building_repo = PgBuildingRepository(session)
        knowledge_repo = PgKnowledgeRepository(session)
        relation_repo = PgRelationRepository(session)
        knowledge_service = KnowledgeService(knowledge_repo)
        self.repositories: FullRepositories = (
            city_repo,
            building_repo,
            knowledge_repo,
            relation_repo,
        )
        self.city_service = CityService(city_repo)
        self.building_service = BuildingService(building_repo)
        self.knowledge_service = knowledge_service
        self.relation_service = RelationService(relation_repo, knowledge_repo)
        self.world_service = WorldService(
            city_repo, building_repo, knowledge_service, relation_repo
        )


def _pg_context(
    session: Session | None = Depends(_conditional_session),
) -> _PgContext | None:
    """FastAPI 依赖缓存保证同一请求只装配一次；Mock 模式返回 None。"""
    return _PgContext(session) if session is not None else None


def get_city_service(ctx: _PgContext | None = Depends(_pg_context)) -> CityService:
    return ctx.city_service if ctx is not None else get_mock_city_service()


def get_building_service(ctx: _PgContext | None = Depends(_pg_context)) -> BuildingService:
    return ctx.building_service if ctx is not None else get_mock_building_service()


def get_knowledge_service(ctx: _PgContext | None = Depends(_pg_context)) -> KnowledgeService:
    return ctx.knowledge_service if ctx is not None else get_mock_knowledge_service()


def get_relation_service(ctx: _PgContext | None = Depends(_pg_context)) -> RelationService:
    return ctx.relation_service if ctx is not None else get_mock_relation_service()


def get_world_service(ctx: _PgContext | None = Depends(_pg_context)) -> WorldService:
    return ctx.world_service if ctx is not None else get_mock_world_service()


def get_repositories(ctx: _PgContext | None = Depends(_pg_context)) -> FullRepositories:
    return ctx.repositories if ctx is not None else get_mock_repositories()


__all__ = [
    "get_building_service",
    "get_city_service",
    "get_knowledge_service",
    "get_relation_service",
    "get_repositories",
    "get_world_service",
]
