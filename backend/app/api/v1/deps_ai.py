"""AI 依赖装配（M4.1）：Provider 与 AIService 的唯一构造点。

**为什么 Provider 是进程级单例，而 Repository 是请求级**：
Provider 内部持有 httpx.AsyncClient（连接池），每请求新建会让 TLS 握手成本淹没
一次推理的收益；Repository 持有 Session，必须随请求创建/销毁以免事务串味。
所以这里用 `lru_cache` 缓存 provider+service，并用 `close_ai_service()` 在应用
关闭时释放连接。

**测试如何替换**：`app.dependency_overrides[get_ai_service] = ...` 直接顶掉整个
依赖，不需要 mock 网络，也不需要 API Key。这是 Playground 测试的唯一注入点。
"""
from __future__ import annotations

import logging
from functools import lru_cache

from fastapi import HTTPException, status

from app.ai.providers.base import AIProvider
from app.ai.providers.factory import build_provider
from app.ai.services.ai_service import AIService
from app.core.config import get_settings
from app.schemas.common import ErrorPayload

logger = logging.getLogger("nebulacity.ai.deps")

_shared_provider: AIProvider | None = None
_shared_service: AIService | None = None


@lru_cache(maxsize=1)
def _cached_provider() -> AIProvider:
    return build_provider(get_settings())


def get_ai_provider() -> AIProvider:
    """进程级 Provider 单例（按配置构造一次）。"""
    global _shared_provider
    if _shared_provider is None:
        _shared_provider = _cached_provider()
    return _shared_provider


def get_ai_service() -> AIService:
    """进程级 AIService 单例。"""
    global _shared_service
    if _shared_service is None:
        _shared_service = AIService(get_ai_provider(), settings=get_settings())
    return _shared_service


def require_playground_enabled() -> None:
    """Playground 的开关依赖：生产环境默认关闭。

    `settings.playground_enabled` = `AI_PLAYGROUND_ENABLED and not is_production`，
    也就是说只配 `AI_PLAYGROUND_ENABLED=true` 而环境是 production 时依然拒绝。
    这里用 404 而不是 403：对外不暴露「存在一个被关掉的调试接口」这个事实。
    """
    if not get_settings().playground_enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ErrorPayload(code=404, message="Not Found").model_dump(),
        )


async def close_ai_service() -> None:
    """应用关闭时释放 provider 连接池，并清空缓存以便测试重建。"""
    global _shared_provider, _shared_service
    if _shared_service is not None:
        try:
            await _shared_service.aclose()
        except Exception:  # pragma: no cover - 关闭期异常不应阻断退出
            logger.warning("failed to close AI provider cleanly", exc_info=True)
    _shared_service = None
    _shared_provider = None
    _cached_provider.cache_clear()


def reset_ai_dependencies() -> None:
    """测试辅助：丢弃单例（不 close），用于验证「重新按新配置构造」。"""
    global _shared_provider, _shared_service
    _shared_service = None
    _shared_provider = None
    _cached_provider.cache_clear()


__all__ = [
    "close_ai_service",
    "get_ai_provider",
    "get_ai_service",
    "require_playground_enabled",
    "reset_ai_dependencies",
]
