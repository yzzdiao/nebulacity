"""M5.3 布局端点依赖装配。

三个依赖各有明确来源，互不直调：
- `get_layout_store` —— PG 用 `PgLayoutStore`，Mock 用进程级 `InMemoryLayoutStore`；
- `get_layout_service` —— 注入 store / planning_store / graph_store；
- `get_layout_owner` —— 与 M4.5 起所有模块共用 `deps_owner.resolve_identity`。

布局层是纯计算 + 持久化，不依赖 AI Provider；依赖图里刻意没有 `AIService`。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.api.v1.deps import _conditional_session, _use_postgres
from app.api.v1.deps_graph import get_graph_store
from app.api.v1.deps_owner import AuthHeader, OwnerHeader, _provider, resolve_identity
from app.api.v1.deps_world_planning import get_planning_store
from app.layout.pg_store import PgLayoutStore
from app.layout.service import LayoutService
from app.layout.store import InMemoryLayoutStore, LayoutStore
from app.knowledge_graph.store import GraphStore
from app.world_planning.store import PlanningStore

ANONYMOUS_OWNER = "anonymous"

_mock_store = InMemoryLayoutStore()


def get_layout_owner(
    authorization: AuthHeader = None,
    x_plan_owner: OwnerHeader = None,
) -> str:
    return resolve_identity(_provider(), authorization, x_plan_owner).owner


def get_layout_store(
    session: Annotated[Session | None, Depends(_conditional_session)],
) -> LayoutStore:
    if _use_postgres():
        assert session is not None, "PG backend must provide a Session"
        return PgLayoutStore(lambda: session)  # type: ignore[return-value]
    return _mock_store


def get_layout_service(
    store: Annotated[LayoutStore, Depends(get_layout_store)],
    planning_store: Annotated[PlanningStore, Depends(get_planning_store)],
    graph_store: Annotated[GraphStore, Depends(get_graph_store)],
) -> LayoutService:
    return LayoutService(
        store=store,
        planning_store=planning_store,
        graph_store=graph_store,  # type: ignore[arg-type]
    )


def reset_layout_state() -> None:
    _mock_store.clear()


LayoutOwnerDep = Annotated[str, Depends(get_layout_owner)]
LayoutServiceDep = Annotated[LayoutService, Depends(get_layout_service)]


__all__ = [
    "ANONYMOUS_OWNER",
    "LayoutOwnerDep",
    "LayoutServiceDep",
    "get_layout_owner",
    "get_layout_service",
    "get_layout_store",
    "reset_layout_state",
]
