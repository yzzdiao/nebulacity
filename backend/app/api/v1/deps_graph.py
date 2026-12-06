"""知识图谱端点依赖装配（M4.4）。

设计要点：
- PG 模式：GraphStore 用 PgGraphStore，Session 由 deps._conditional_session 注入，
  与 M3.x 数据访问共享同一请求级 Session（FastAPI 依赖缓存保证只解析一次）。
- Mock 模式：没有 Session，用 InMemoryGraphStore；它不是「假装有数据库」，而是
  让 API 在无 PG 环境也能跑通 build → validate → commit 全链路，边界写进交付文档。
- owner 继续用 X-Plan-Owner（M4.2/M4.3 同款），JWT 落地时一处替换。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.acquisition.store import InMemoryAcquisitionStore
from app.ai.services.ai_service import AIService
from app.api.v1.deps import _conditional_session, _use_postgres
from app.api.v1.deps_acquisition import get_acquisition_store
from app.api.v1.deps_ai import get_ai_service
from app.api.v1.deps_plan import get_plan_store
from app.knowledge_plans.store import PlanDraftStore
from app.knowledge_graph.pg_store import PgGraphStore
from app.knowledge_graph.service import GraphService
from app.knowledge_graph.store import GraphStore, InMemoryGraphStore

ANONYMOUS_OWNER = "anonymous"
_OWNER_MAX_LEN = 64

# Mock 后端用进程级 store：草稿跨请求存活（与 M4.2/M4.3 同款）。
_mock_store = InMemoryGraphStore()


def get_graph_owner(x_plan_owner: str | None = Header(default=None)) -> str:
    # 与 deps_plan.get_plan_owner 同一套规则；不复用是因为 owner 来源未来可能分化。
    if not x_plan_owner:
        return ANONYMOUS_OWNER
    cleaned = x_plan_owner.strip()
    if not cleaned or len(cleaned) > _OWNER_MAX_LEN:
        return ANONYMOUS_OWNER
    if not cleaned.replace("-", "").replace("_", "").isalnum():
        return ANONYMOUS_OWNER
    return cleaned


def get_graph_store(session: Annotated[Session | None, Depends(_conditional_session)]) -> GraphStore:
    if _use_postgres():
        assert session is not None, "PG backend must provide a Session"
        return PgGraphStore(session)
    return _mock_store


def get_graph_service(
    store: Annotated[GraphStore, Depends(get_graph_store)],
    ai_service: Annotated[AIService, Depends(get_ai_service)],
    plan_store: Annotated[PlanDraftStore, Depends(get_plan_store)],
    acquisition_store: Annotated[InMemoryAcquisitionStore, Depends(get_acquisition_store)],
) -> GraphService:
    return GraphService(
        store=store,
        plan_store=plan_store,
        acquisition_store=acquisition_store,
        ai_service=ai_service,
    )


def reset_graph_state() -> None:
    """测试钩子：清 Mock store。生产不调用。"""
    _mock_store.clear()


GraphOwnerDep = Annotated[str, Depends(get_graph_owner)]
GraphServiceDep = Annotated[GraphService, Depends(get_graph_service)]


__all__ = [
    "ANONYMOUS_OWNER",
    "GraphOwnerDep",
    "GraphServiceDep",
    "get_graph_owner",
    "get_graph_service",
    "get_graph_store",
    "reset_graph_state",
]
