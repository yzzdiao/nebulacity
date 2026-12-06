"""知识计划端点的依赖装配（M4.2 / M4.5.1）。

**为什么单独一个模块而不是塞进 `deps.py`**：`deps.py` 管的是「数据访问后端
（Mock/PG）」，它的每次改动都牵动 9 个既有端点；知识计划用的是另一套依赖
（AIService + 草稿存储），生命周期也不同。放一起会让「只想改计划相关装配」
变成一次有回归风险的操作。

**M4.5.1 起的存储选择**：`REPOSITORY_BACKEND=postgres` 时用 `PgPlanDraftStore`
（每次状态变更一个短事务，重启后可恢复）；否则仍用进程内的 `PlanDraftStore`。
两者共用同一组公开方法，Service 只依赖 `PlanStorePort` 协议，不知道差异。

**为什么 PG 版不需要注入请求级 Session**：草稿存储的生命周期跨越多个请求
（生成 → 改 → 确认），用一个请求的 Session 会在请求结束时被关闭。
`PgPlanDraftStore` 自己持 `session_factory`，每个方法开自己的短事务。

**owner 从哪来**：§5 要求「若尚无完整 JWT，不得伪装成已完成真实认证」。
本阶段没有认证体系，因此 owner 由 `X-Plan-Owner` 头显式传入，缺省落到
`anonymous`。这不是认证，是**隔离维度占位**：等 JWT 落地时，只需要把这个依赖
换成「从 token 解出 user_id」，Service 与存储一行不改。遮羞布式的「假装已登录」
反而会让后续接入忘记替换。
"""
from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header

from app.ai.services.ai_service import AIService
from app.api.v1.deps import _use_postgres
from app.api.v1.deps_ai import get_ai_service
from app.api.v1.deps_owner import AuthHeader, OwnerHeader, _provider, resolve_identity
from app.knowledge_plans.pg_store import PgPlanDraftStore
from app.knowledge_plans.service import PlanService
from app.knowledge_plans.store import PlanDraftStore, PlanStorePort

# 进程级草稿存储（Mock 后端）。见模块文档：跨请求存活的必要代价。
_store = PlanDraftStore()

# 未认证请求共用的 owner 标识。不用空串，便于日志里一眼区分「匿名」与「没取到」。
ANONYMOUS_OWNER = "anonymous"

# 允许的 owner 字符集：与其它 slug 一致，避免把用户可控字符串直接当字典键之外的
# 用途（未来写进日志/文件名时不会被注入换行）。
_OWNER_MAX_LEN = 64


@lru_cache(maxsize=1)
def _pg_store() -> PgPlanDraftStore:
    """PG 版单例：内部持 session_factory，天然跨请求。"""
    return PgPlanDraftStore()


def get_plan_store() -> PlanStorePort:
    if _use_postgres():
        return _pg_store()
    return _store


def get_plan_owner(
    authorization: AuthHeader = None,
    x_plan_owner: OwnerHeader = None,
) -> str:
    """从请求头取 owner（M4.5.5 起统一委托给 deps_owner）。

    保留这个函数名是为了不改 M4.2 端点的依赖签名；实现收敛到 `deps_owner`，
    header / jwt 两种模式的差异在那里处理。非法值仍降级为匿名 —— 这个头在
    header 模式下是隔离占位、不是安全边界，报错只会挡住功能。
    """
    return resolve_identity(_provider(), authorization, x_plan_owner).owner


def get_plan_service(
    ai_service: Annotated[AIService, Depends(get_ai_service)],
    store: Annotated[PlanStorePort, Depends(get_plan_store)],
) -> PlanService:
    """组装 PlanService。

    `ai_service` 通过 `Depends(get_ai_service)` 注入：M4.1 已经把它做成进程级
    单例（含 provider 与 httpx 连接池），这里复用同一实例，避免每次生成请求
    都新建一个 AsyncClient（连接池打满是最容易被忽略的泄漏）。
    """
    return PlanService(ai_service=ai_service, store=store)


def reset_plan_state() -> None:
    """测试钩子：清空草稿。生产不调用。

    PG 后端下只清内存版：真库数据要保留（集成测试自己管理自己的表），
    这也是不让 reset 变成「一键删库」的刻意选择。
    """
    _store.clear()


PlanServiceDep = Annotated[PlanService, Depends(get_plan_service)]
PlanOwnerDep = Annotated[str, Depends(get_plan_owner)]


__all__ = [
    "ANONYMOUS_OWNER",
    "PlanOwnerDep",
    "PlanServiceDep",
    "get_plan_owner",
    "get_plan_service",
    "get_plan_store",
    "reset_plan_state",
]
