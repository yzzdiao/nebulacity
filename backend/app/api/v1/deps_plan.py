"""知识计划端点的依赖装配（M4.2）。

**为什么单独一个模块而不是塞进 `deps.py`**：`deps.py` 管的是「数据访问后端
（Mock/PG）」，它的每次改动都牵动 9 个既有端点；知识计划用的是另一套依赖
（AIService + 草稿存储），生命周期也不同。放一起会让「只想改计划相关装配」
变成一次有回归风险的操作。

**为什么草稿存储是进程级单例**：草稿要跨请求存活（生成 → 改 → 确认是三个请求）。
每次请求新建一个 store 等于把草稿扔进垃圾桶。因此这里用模块级实例 + 显式
reset 钩子（测试用）。代价是多 worker 部署下草稿不共享，这一点在交付文档里
作为已知限制写明，而不是假装没有。

**owner 从哪来**：§5 要求「若尚无完整 JWT，不得伪装成已完成真实认证」。
本阶段没有认证体系，因此 owner 由 `X-Plan-Owner` 头显式传入，缺省落到
`anonymous`。这不是认证，是**隔离维度占位**：等 JWT 落地时，只需要把这个依赖
换成「从 token 解出 user_id」，Service 与存储一行不改。遮羞布式的「假装已登录」
反而会让后续接入忘记替换。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header

from app.ai.services.ai_service import AIService
from app.api.v1.deps_ai import get_ai_service
from app.knowledge_plans.service import PlanService
from app.knowledge_plans.store import PlanDraftStore

# 进程级草稿存储。见模块文档：跨请求存活的必要代价。
_store = PlanDraftStore()

# 未认证请求共用的 owner 标识。不用空串，便于日志里一眼区分「匿名」与「没取到」。
ANONYMOUS_OWNER = "anonymous"

# 允许的 owner 字符集：与其它 slug 一致，避免把用户可控字符串直接当字典键之外的
# 用途（未来写进日志/文件名时不会被注入换行）。
_OWNER_MAX_LEN = 64


def get_plan_store() -> PlanDraftStore:
    return _store


def get_plan_owner(x_plan_owner: str | None = Header(default=None)) -> str:
    """从请求头取 owner；非法值降级为匿名。

    降级而不是 400：这个头是隔离占位，不是安全边界。用户传了个奇怪的值时，
    报错只会挡住功能；降级到匿名仍然保持「不同 owner 互相看不到」的语义。
    """
    if not x_plan_owner:
        return ANONYMOUS_OWNER
    cleaned = x_plan_owner.strip()
    if not cleaned or len(cleaned) > _OWNER_MAX_LEN:
        return ANONYMOUS_OWNER
    if not cleaned.replace("-", "").replace("_", "").isalnum():
        return ANONYMOUS_OWNER
    return cleaned


def get_plan_service(
    ai_service: Annotated[AIService, Depends(get_ai_service)],
) -> PlanService:
    """组装 PlanService。

    `ai_service` 通过 `Depends(get_ai_service)` 注入：M4.1 已经把它做成进程级
    单例（含 provider 与 httpx 连接池），这里复用同一实例，避免每次生成请求
    都新建一个 AsyncClient（连接池打满是最容易被忽略的泄漏）。
    """
    return PlanService(ai_service=ai_service, store=_store)


def reset_plan_state() -> None:
    """测试钩子：清空草稿。生产不调用。"""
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
