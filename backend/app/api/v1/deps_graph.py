"""知识图谱端点依赖装配（M4.4 / M4.5）。

设计要点：
- PG 模式：GraphStore 用 PgGraphStore，Session 由 deps._conditional_session 注入，
  与 M3.x 数据访问共享同一请求级 Session（FastAPI 依赖缓存保证只解析一次）。
- Mock 模式：没有 Session，用 InMemoryGraphStore；它不是「假装有数据库」，而是
  让 API 在无 PG 环境也能跑通 build → validate → commit 全链路，边界写进交付文档。
- owner 继续用 X-Plan-Owner（M4.2/M4.3 同款），JWT 落地时一处替换。

M4.5 起两处收紧：
1. `plan_store` / `acquisition_store` 的类型由具体类改为 Port 协议 —— 装配层可以
   在 PG 与内存实现之间切换，Service 不知道差异。
2. Mock 后端给 `InMemoryGraphStore` 挂一个查内存采集 Store 的证据 resolver，
   让绑定校验在 Mock 下也真的走一遍（否则「跳过关键证据」的问题只在生产暴露）。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.acquisition.store import AcquisitionStorePort, InMemoryAcquisitionStore
from app.ai.services.ai_service import AIService
from app.api.v1.deps import _conditional_session, _use_postgres
from app.api.v1.deps_acquisition import get_acquisition_store
from app.api.v1.deps_ai import get_ai_service
from app.api.v1.deps_owner import AuthHeader, OwnerHeader, _provider, resolve_identity
from app.api.v1.deps_plan import get_plan_store
from app.knowledge_graph.binding import ResolvedEvidence
from app.knowledge_graph.pg_store import PgGraphStore
from app.knowledge_graph.service import GraphService
from app.knowledge_graph.store import GraphStore, InMemoryGraphStore
from app.knowledge_plans.store import PlanStorePort

ANONYMOUS_OWNER = "anonymous"
_OWNER_MAX_LEN = 64

# Mock 后端用进程级 store：草稿跨请求存活（与 M4.2/M4.3 同款）。
_mock_store = InMemoryGraphStore()


def get_graph_owner(
    authorization: AuthHeader = None,
    x_plan_owner: OwnerHeader = None,
) -> str:
    """从请求头取 owner（M4.5.5 起统一委托给 deps_owner）。"""
    return resolve_identity(_provider(), authorization, x_plan_owner).owner


def _memory_lookup(store: InMemoryAcquisitionStore):
    """内存采集 Store 的证据查证器：`(slug, owner) -> ResolvedEvidence | None`。

    查不到不抛异常而是返回 None —— 校验层需要区分「不存在」与「查出错」，
    前者是业务判定（拒绝绑定），后者才是故障。
    """

    def lookup(key: str, owner: str) -> ResolvedEvidence | None:
        try:
            record = store.get_evidence(key, owner=owner)
        except Exception:
            return None
        return ResolvedEvidence(
            key=record.slug,
            owner=owner,
            job_id=record.job_id,
            chunk_id=record.chunk_id or None,
            source_id=record.source_id or None,
        )

    return lookup


def get_graph_store(
    session: Annotated[Session | None, Depends(_conditional_session)],
) -> GraphStore:
    if _use_postgres():
        assert session is not None, "PG backend must provide a Session"
        return PgGraphStore(session)
    return _mock_store


def get_graph_service(
    store: Annotated[GraphStore, Depends(get_graph_store)],
    ai_service: Annotated[AIService, Depends(get_ai_service)],
    plan_store: Annotated[PlanStorePort, Depends(get_plan_store)],
    acquisition_store: Annotated[AcquisitionStorePort, Depends(get_acquisition_store)],
) -> GraphService:
    # Mock 后端：给进程级 store 挂上证据查证器。PG 后端自带（PgGraphStore.evidence_resolver）。
    if isinstance(store, InMemoryGraphStore) and store.evidence_lookup is None:
        if isinstance(acquisition_store, InMemoryAcquisitionStore):
            store.set_evidence_lookup(_memory_lookup(acquisition_store))
    return GraphService(
        store=store,
        plan_store=plan_store,
        acquisition_store=acquisition_store,
        ai_service=ai_service,
    )


def reset_graph_state() -> None:
    """测试钩子：清 Mock store。生产不调用。"""
    _mock_store.clear()
    _mock_store.set_evidence_lookup(None)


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
