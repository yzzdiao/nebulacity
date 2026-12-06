"""Provider 工厂（M4.1）：全项目唯一决定「用哪个模型」的地方。

为什么要有工厂而不是在 Service 里 `if provider == "openai_compatible"`：
装配点的数量会随 provider 增长而增长，一旦分散，就会出现「A 路由用真模型、
B 路由还留着 Mock」这种静默不一致。这里做成单点，测试也可以直接 monkeypatch
这个函数来替换整个 AI 层。

硬规则（对应 §P0 的「生产禁静默回退」）：
- `environment=production` 且 `ai_provider=mock` → 启动即抛错，绝不用假模型顶替。
- `ai_provider=openai_compatible` 但缺 base_url / api_key / model → 抛错，不回退 Mock。
"""
from __future__ import annotations

import logging

from app.ai.exceptions import AIConfigurationError
from app.ai.providers.base import AIProvider
from app.ai.providers.mock import MockAIProvider
from app.ai.providers.openai_compatible import OpenAICompatibleProvider
from app.core.config import Settings, get_settings

logger = logging.getLogger("nebulacity.ai.factory")

# 允许的 provider 标识；新增实现时同时改这里与 config.validate_ai_provider()。
SUPPORTED_PROVIDERS = ("mock", "openai_compatible")


def build_provider(settings: Settings | None = None) -> AIProvider:
    """按配置构造一个 Provider 实例。每次调用都新建，由调用方负责 aclose()。"""
    cfg = settings or get_settings()
    try:
        cfg.validate_ai_provider()
    except (RuntimeError, ValueError) as exc:
        # Settings 层的校验抛 RuntimeError/ValueError（配置错误就是配置错误，
        # 不该让 core 依赖 ai 的异常类型）。到工厂边界统一翻译成
        # AIConfigurationError，让调用方只需捕获一类异常。
        raise AIConfigurationError(str(exc)) from exc
    provider = cfg.ai_provider.strip().lower()

    if provider == "mock":
        if cfg.is_production:
            # 双保险：validate_ai_provider 已经拦过一次，这里再拦一次，
            # 防止有人绕过校验直接调工厂。
            raise AIConfigurationError(
                "mock AI provider is not allowed in production",
                provider="mock",
            )
        logger.info("AI provider = mock (no external calls)")
        return MockAIProvider()

    if provider == "openai_compatible":
        logger.info(
            "AI provider = openai_compatible base_url=%s model=%s json_mode=%s",
            _mask_url(cfg.ai_base_url),
            cfg.ai_model,
            cfg.ai_json_mode,
        )
        return OpenAICompatibleProvider(
            base_url=cfg.ai_base_url,
            api_key=cfg.ai_api_key,
            model=cfg.ai_model,
            json_mode=cfg.ai_json_mode,
            timeout=cfg.ai_timeout,
        )

    raise AIConfigurationError(
        f"unsupported ai_provider: {provider}; expected one of {SUPPORTED_PROVIDERS}",
        provider=provider,
    )


def _mask_url(url: str) -> str:
    """日志里只留 scheme + host，避免把带 token 的 query 打出来。"""
    if not url:
        return ""
    scheme, _, rest = url.partition("://")
    host = rest.split("/", 1)[0]
    return f"{scheme}://{host}" if scheme else host


__all__ = ["SUPPORTED_PROVIDERS", "build_provider"]
