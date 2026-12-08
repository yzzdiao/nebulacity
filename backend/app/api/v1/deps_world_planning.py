"""世界规划端点依赖装配（M5.2）。

三个依赖各有明确来源，不互相 `get_xxx()` 直调：

- `get_planning_store` —— PG 模式用 `PgPlanningStore(session_factory)`，Mock 模式用
  进程级 `InMemoryPlanningStore`（与 M4.2/M5.1 同款）。
- `get_planning_service` —— 同时注入 store / graph_store / world_store / ai_service。
  **编排器需要 graph_store 读快照、world_store 落蓝图**，这两个都是既有模块的端口，
  不新建。
- `get_planning_owner` —— 与 M4.2/M4.3/M4.4/M5.1 共用 `deps_owner.resolve_identity`。

`PlanningService` 需要 `AIService` 但**允许为 None**：没有配置 Provider 的环境仍要能
跑纯规则规划（`use_ai=False` 或三阶段全降级）。把「AI 可选」写进依赖图，而不是在
服务里 `try import`，这样 Mock 后端测试不需要伪造 Provider。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.ai.services.ai_service import AIService
from app.api.v1.deps import _conditional_session, _use_postgres
from app.api.v1.deps_ai import get_ai_service
from app.api.v1.deps_graph import get_graph_store
from app.api.v1.deps_owner import AuthHeader, OwnerHeader, _provider, resolve_identity
from app.api.v1.deps_world import get_world_store
from app.knowledge_graph.store import GraphStore
from app.world.store import WorldStore
from app.world_planning.pg_store import PgPlanningStore
from app.world_planning.service import PlanningService
from app.world_planning.store import InMemoryPlanningStore, PlanningStore

ANONYMOUS_OWNER = "anonymous"

#: Mock 后端用进程级 store：草稿要跨请求存活，否则「生成 → 详情 → 确认」三步
#: 各自拿到一份空 store，链路走不通（M5.1 的 `_mock_store` 同款理由）。
_mock_store = InMemoryPlanningStore()


def get_planning_owner(
    authorization: AuthHeader = None,
    x_plan_owner: OwnerHeader = None,
) -> str:
    """从请求头取 owner。与 M4.5 起的四处同一入口，规则不许在这里分叉。"""
    return resolve_identity(_provider(), authorization, x_plan_owner).owner


def get_planning_store(
    session: Annotated[Session | None, Depends(_conditional_session)],
) -> PlanningStore:
    if _use_postgres():
        assert session is not None, "PG backend must provide a Session"
        return PgPlanningStore(lambda: session)  # type: ignore[return-value]
    return _mock_store


def get_planning_service(
    store: Annotated[PlanningStore, Depends(get_planning_store)],
    graph_store: Annotated[GraphStore, Depends(get_graph_store)],
    world_store: Annotated[WorldStore, Depends(get_world_store)],
    ai_service: Annotated[AIService, Depends(get_ai_service)],
) -> PlanningService:
    # `GraphStore` 结构上满足 `GraphVersionSource`（只需 get_version / list_versions）。
    # 显式标注而不 cast 到 `GraphStore`，是为了让类型面只暴露两个只读方法。
    return PlanningService(
        store=store,
        graph_store=graph_store,  # type: ignore[arg-type]
        world_store=world_store,
        ai_service=ai_service,
    )


def reset_planning_state() -> None:
    """测试钩子：清 Mock store。生产不调用。"""
    _mock_store.clear()


PlanningOwnerDep = Annotated[str, Depends(get_planning_owner)]
PlanningServiceDep = Annotated[PlanningService, Depends(get_planning_service)]


__all__ = [
    "ANONYMOUS_OWNER",
    "PlanningOwnerDep",
    "PlanningServiceDep",
    "get_planning_owner",
    "get_planning_service",
    "get_planning_store",
    "reset_planning_state",
]
