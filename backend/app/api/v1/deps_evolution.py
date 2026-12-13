"""M5.6 世界演化端点依赖装配。

四个依赖：
- `get_evolution_owner` —— 宽松 owner（读端点），与全项目共用 `resolve_identity`；
- `require_evolution_writer` —— 写端点的 owner：生产环境强制真实认证（JWT），
  开发环境允许 header 自称（与项目 `validate_auth()` 既有约定一致）；
- `get_evolution_store` —— PG 用 `PgEvolutionStore`，Mock 用进程级 `InMemoryEvolutionStore`；
- `get_evolution_service` —— 注入 store + session_factory（PG 执行器需要单事务 CAS）。

**为什么执行器必须传 session_factory 而不是 session**：
`EvolutionService._execute_pg()` 要在**一个新事务**里完成 advisory lock + CAS +
operations + history，不能复用请求级 Session（那个 Session 可能被其它依赖提前
commit / 生命周期不确定）。所以 PG 模式注入的是 `sessionmaker` 工厂，不是 Session 实例。
这与 learning/layout 的 `lambda: session` 不同，是 M5.6 单事务语义的硬要求。

**依赖图**：evolution 只读 layout / graph / learning 的 store，不写 M5.1～M5.5 的任何表。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.deps import _conditional_session, _use_postgres
from app.api.v1.deps_owner import (
    AuthHeader, IdentityDep, OwnerHeader, _provider, resolve_identity,
)
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.security import OwnerIdentity
from app.evolution.pg_store import PgEvolutionStore
from app.evolution.service import EvolutionService
from app.evolution.store import EvolutionStore, InMemoryEvolutionStore

_evolution_mock = InMemoryEvolutionStore()


def get_evolution_owner(
    authorization: AuthHeader = None,
    x_plan_owner: OwnerHeader = None,
) -> str:
    """只读端点用：与全项目共用 resolve_identity。"""
    return resolve_identity(_provider(), authorization, x_plan_owner).owner


def require_evolution_writer(
    identity: IdentityDep,
) -> str:
    """写端点的 owner：生产环境必须 JWT 真认证；开发环境允许 header 自称。

    header 模式的 `authenticated=False` 是诚实标注，不是错误；但生产环境不能
    靠客户端自称的 owner 做隔离。这里与 `Settings.validate_auth()` 的生产强校验
    保持同一口径，避免在 evolution 写端点上开后门。
    """
    if get_settings().is_production and not identity.authenticated:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": 403,
                "message": "evolution write endpoints require authenticated identity in production",
                "errorCode": "EVOLUTION_AUTH_REQUIRED",
            },
        )
    return identity.owner


def get_evolution_store(
    session: Annotated[Session | None, Depends(_conditional_session)],
) -> EvolutionStore:
    if _use_postgres():
        return PgEvolutionStore(get_session_factory())  # type: ignore[return-value]
    return _evolution_mock


def get_evolution_service(
    store: Annotated[EvolutionStore, Depends(get_evolution_store)],
) -> EvolutionService:
    """装配演化服务。上游 store 由端点按需读取，不在构造期强注入。"""
    session_factory: sessionmaker | None = get_session_factory() if _use_postgres() else None
    return EvolutionService(store, session_factory=session_factory)


EvolutionOwnerDep = Annotated[str, Depends(get_evolution_owner)]
EvolutionWriterDep = Annotated[str, Depends(require_evolution_writer)]
EvolutionServiceDep = Annotated[EvolutionService, Depends(get_evolution_service)]


def reset_evolution_state() -> None:
    """测试辅助：清空内存后端。"""
    _evolution_mock.clear()


__all__ = [
    "EvolutionOwnerDep", "EvolutionWriterDep", "EvolutionServiceDep",
    "get_evolution_owner", "get_evolution_service", "get_evolution_store",
    "require_evolution_writer", "reset_evolution_state",
]
