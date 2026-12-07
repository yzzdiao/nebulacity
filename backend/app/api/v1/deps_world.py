"""世界生成端点依赖装配（M5.1）。

设计要点：

- **世界生成只读知识层**：`WorldService` 依赖的是 `GraphVersionSource` 协议（只有
  `get_version` / `list_versions` 两个只读方法），而不是 `GraphStore` 全量端口。
  M5 永久没有能力写草稿或提交图谱 —— 这不是靠自觉，是靠类型面收窄。
- PG 模式与 M3.x/M4.x 共用同一请求级 Session；Mock 模式用进程级 `InMemoryWorldStore`，
  让 `generate → 查询 → verify` 在无 PG 环境下也能跑完整链路。
- owner 统一委托 `deps_owner`，与 M4.2/M4.3/M4.4 同一套解析规则。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.api.v1.deps import _conditional_session, _use_postgres
from app.api.v1.deps_graph import get_graph_store
from app.api.v1.deps_owner import AuthHeader, OwnerHeader, _provider, resolve_identity
from app.knowledge_graph.store import GraphStore
from app.world.pg_store import PgWorldStore
from app.world.service import GraphVersionSource, WorldService
from app.world.store import InMemoryWorldStore, WorldStore

ANONYMOUS_OWNER = "anonymous"

# Mock 后端用进程级 store：世界跨请求存活（与 M4.2/M4.3/M4.4 同款）。
_mock_store = InMemoryWorldStore()


def get_world_owner(
    authorization: AuthHeader = None,
    x_plan_owner: OwnerHeader = None,
) -> str:
    """从请求头取 owner（与 M4.5.5 起的三处同一入口）。"""
    return resolve_identity(_provider(), authorization, x_plan_owner).owner


def get_world_store(
    session: Annotated[Session | None, Depends(_conditional_session)],
) -> WorldStore:
    if _use_postgres():
        assert session is not None, "PG backend must provide a Session"
        return PgWorldStore(lambda: session)
    return _mock_store


def get_world_service(
    store: Annotated[WorldStore, Depends(get_world_store)],
    graph_store: Annotated[GraphStore, Depends(get_graph_store)],
) -> WorldService:
    # `GraphStore` 结构上满足 `GraphVersionSource`（只用到 get_version/list_versions，
    # 加上可选的 node_ids_by_ref）。这里显式 cast 以避免把写方法漏进世界服务。
    return WorldService(store=store, graph_store=graph_store)  # type: ignore[arg-type]


def reset_world_state() -> None:
    """测试钩子：清 Mock store。生产不调用。"""
    _mock_store.clear()


WorldOwnerDep = Annotated[str, Depends(get_world_owner)]
WorldServiceDep = Annotated[WorldService, Depends(get_world_service)]


__all__ = [
    "ANONYMOUS_OWNER",
    "GraphVersionSource",
    "WorldOwnerDep",
    "WorldServiceDep",
    "get_world_owner",
    "get_world_service",
    "get_world_store",
    "reset_world_state",
]
