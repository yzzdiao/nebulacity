"""归属（owner）依赖：M4.5.5 统一入口。

### 为什么不再让三个 deps 模块各写一份

M4.2/M4.3/M4.4 各自实现了一遍「从 `X-Plan-Owner` 取 owner，非法降级 anonymous」。
三份代码逻辑相同但各写一遍，改一处忘两处是迟早的事；更要紧的是，§7 要求「有
JWT 就统一用认证依赖取 user_id」——如果解析分散在三个模块，接 JWT 就要改三处，
而且很容易漏掉某一处（漏掉的那条路径就成了后门）。

所以现在只有这一个模块做解析，其它 deps 模块的 `get_*_owner` 都委托到这里。

### header 与 jwt 两种模式的语义差别

| 模式 | 来源 | `authenticated` | 生产可用 |
| --- | --- | --- | --- |
| `header` | `Authorization` 或 `X-Plan-Owner` | False | 否（启动即失败）|
| `jwt` | `Authorization: Bearer <HS256>` | True | 是 |

`owner` 的值在两种模式下都是字符串，下游仓储的 `owner` 列不用改 —— 这是
「保留 Owner Provider 抽象」的直接收益。
"""
from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header

from app.core.config import get_settings
from app.core.security import (
    ANONYMOUS_OWNER,
    OWNER_MAX_LEN,
    OwnerIdentity,
    OwnerProvider,
    build_owner_provider,
    clean_owner,
)

# FastAPI 的 `Annotated[str | None, Header()]` 不允许在 Annotated 里给 default，
# default 必须写在 `=` 上。这里把类型别名抽出来复用，避免 4 处重复写错。
AuthHeader = Annotated[str | None, Header()]
OwnerHeader = Annotated[str | None, Header()]


@lru_cache(maxsize=1)
def _provider() -> OwnerProvider:
    settings = get_settings()
    return build_owner_provider(
        mode=settings.auth_mode,
        secret=settings.auth_jwt_secret,
        issuer=settings.auth_jwt_issuer,
        audience=settings.auth_jwt_audience,
        claim=settings.auth_jwt_claim,
        is_production=settings.is_production,
    )


def get_owner_provider() -> OwnerProvider:
    return _provider()


def resolve_identity(
    provider: OwnerProvider,
    authorization: str | None,
    x_plan_owner: str | None,
) -> OwnerIdentity:
    """解析归属。抽成纯函数，便于单测不经过 FastAPI。"""
    return provider.resolve(authorization, x_plan_owner)


def get_owner(
    authorization: AuthHeader = None,
    x_plan_owner: OwnerHeader = None,
) -> str:
    """端点用的 owner 字符串。"""
    return _provider().resolve(authorization, x_plan_owner).owner


def get_identity(
    authorization: AuthHeader = None,
    x_plan_owner: OwnerHeader = None,
) -> OwnerIdentity:
    """需要区分「真认证」与「自称」时用这个。"""
    return _provider().resolve(authorization, x_plan_owner)


def reset_owner_state() -> None:
    """测试钩子：清掉 provider 缓存（切换 AUTH_MODE 后必须调用）。"""
    _provider.cache_clear()


OwnerDep = Annotated[str, Depends(get_owner)]
IdentityDep = Annotated[OwnerIdentity, Depends(get_identity)]


__all__ = [
    "ANONYMOUS_OWNER",
    "AuthHeader",
    "IdentityDep",
    "OWNER_MAX_LEN",
    "OwnerDep",
    "OwnerHeader",
    "clean_owner",
    "get_identity",
    "get_owner",
    "get_owner_provider",
    "reset_owner_state",
    "resolve_identity",
]
