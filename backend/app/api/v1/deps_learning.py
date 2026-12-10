"""M5.5 学习端点依赖装配。

四个依赖：
- `get_learning_owner` —— 与全项目共用 `deps_owner.resolve_identity`；
- `get_learning_store` —— PG 用 `PgLearningStore`，Mock 用进程级 `InMemoryLearningStore`；
- `get_learning_service` —— 注入 learning store + layout store（读）+ planning store（读）；
- `get_ai_service` —— 直接用 M4.1 的进程级单例，不在这里另建第二套 Provider。

**依赖图里 layout/planning 都只读**：学习模块不写 M5.1/M5.2/M5.3 的任何表。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.ai.services.ai_service import AIService
from app.api.v1.deps import _conditional_session, _use_postgres
from app.api.v1.deps_ai import get_ai_service
from app.api.v1.deps_layout import get_layout_store
from app.api.v1.deps_owner import AuthHeader, OwnerHeader, _provider, resolve_identity
from app.api.v1.deps_world_planning import get_planning_store
from app.learning.pg_store import PgLearningStore
from app.learning.service import LearningService
from app.learning.store import InMemoryLearningStore, LearningStore
from app.layout.store import LayoutStore
from app.world_planning.store import PlanningStore

_learning_mock = InMemoryLearningStore()


def get_learning_owner(
    authorization: AuthHeader = None,
    x_plan_owner: OwnerHeader = None,
) -> str:
    return resolve_identity(_provider(), authorization, x_plan_owner).owner


def get_learning_store(
    session: Annotated[Session | None, Depends(_conditional_session)],
) -> LearningStore:
    if _use_postgres():
        assert session is not None, "PG backend must provide a Session"
        return PgLearningStore(lambda: session)  # type: ignore[return-value]
    return _learning_mock


def get_learning_service(
    store: Annotated[LearningStore, Depends(get_learning_store)],
    layout_store: Annotated[LayoutStore, Depends(get_layout_store)],
    planning_store: Annotated[PlanningStore, Depends(get_planning_store)],
    ai_service: Annotated[AIService, Depends(get_ai_service)],
) -> LearningService:
    return LearningService(
        store,
        layout_store=layout_store,
        planning_store=planning_store,
        ai_service=ai_service,
    )


def reset_learning_state() -> None:
    """测试辅助：清空内存后端。"""
    _learning_mock.clear()


LearningOwnerDep = Annotated[str, Depends(get_learning_owner)]
LearningServiceDep = Annotated[LearningService, Depends(get_learning_service)]


__all__ = [
    "LearningOwnerDep",
    "LearningServiceDep",
    "get_learning_owner",
    "get_learning_service",
    "get_learning_store",
    "reset_learning_state",
]
