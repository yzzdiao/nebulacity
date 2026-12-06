"""AI 异常体系（M4.1）：让调用方能按「能不能重试」分流，而不是猜字符串。

设计约束：
1. 每类异常都带机器可读的 `code`，用于日志、AIResult.error_code 和 HTTP 映射。
2. `retryable` 是类属性而不是运行时判断——重试策略必须在异常定义处一次说清，
   避免 Service 里散落一堆 `if "429" in str(exc)`。
3. 异常消息里绝不包含 API Key、完整 Prompt 或响应原文；敏感内容的截断责任
   在 provider 层（见 `openai_compatible._safe_message`）。
"""
from __future__ import annotations


class AIProviderError(Exception):
    """AI 调用基类。默认不可重试：只有明确临时性的子类才标 retryable。"""

    code = "ai_provider_error"
    retryable = False

    def __init__(self, message: str, *, provider: str = "", model: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.model = model

    def __str__(self) -> str:  # pragma: no cover - 仅用于日志可读性
        parts = [self.message]
        if self.provider:
            parts.append(f"provider={self.provider}")
        if self.model:
            parts.append(f"model={self.model}")
        return " | ".join(parts)


class AIAuthenticationError(AIProviderError):
    """401/403：密钥错误或无权限。重试只会浪费配额，绝不重试。"""

    code = "ai_authentication_error"
    retryable = False


class AIRateLimitError(AIProviderError):
    """429：限流，通常带 Retry-After。可重试。"""

    code = "ai_rate_limit_error"
    retryable = True

    def __init__(
        self,
        message: str,
        *,
        provider: str = "",
        model: str = "",
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message, provider=provider, model=model)
        self.retry_after = retry_after


class AITimeoutError(AIProviderError):
    """超时（连接或读取）。可重试，但受总耗时上限约束。"""

    code = "ai_timeout_error"
    retryable = True


class AIResponseParseError(AIProviderError):
    """响应不是合法 JSON / 结构无法识别。默认不重试。

    为什么不可重试：同一模型在 temperature 不变时对同一 Prompt 重复返回
    同一种坏格式的概率很高，重试烧配额而不改变结果；这类问题应改 Prompt
    或换模型，属于开发期信号。

    `raw_preview` 只保留前若干字符：排查需要看到"坏在哪"，但完整输出可能含
    用户数据，不允许整体流入异常消息。
    """

    code = "ai_response_parse_error"
    retryable = False

    def __init__(
        self,
        message: str,
        *,
        raw_preview: str = "",
        provider: str = "",
        model: str = "",
    ) -> None:
        super().__init__(message, provider=provider, model=model)
        self.raw_preview = raw_preview


class AISchemaValidationError(AIProviderError):
    """JSON 合法但不符合 Pydantic Schema。不可重试，携带结构化错误明细。"""

    code = "ai_schema_validation_error"
    retryable = False

    def __init__(
        self,
        message: str,
        *,
        issues: list[dict[str, object]] | None = None,
        raw_preview: str = "",
        provider: str = "",
        model: str = "",
    ) -> None:
        super().__init__(message, provider=provider, model=model)
        self.issues = issues or []
        self.raw_preview = raw_preview


class AIModelUnavailableError(AIProviderError):
    """5xx / 连接失败 / 模型下线。可重试（服务端瞬时故障占多数）。"""

    code = "ai_model_unavailable_error"
    retryable = True


class AIConfigurationError(AIProviderError):
    """配置缺失或非法（缺 base_url / model / key、provider 名不认识）。

    单独成一类是因为它属于部署问题，必须在启动或首次调用时立即暴露，
    既不该重试，也不该被上层当作「模型出问题」写进业务日志。
    """

    code = "ai_configuration_error"
    retryable = False


class AIOutputTruncatedError(AIResponseParseError):
    """输出被 max_tokens 截断（finish_reason=length）。

    继承 AIResponseParseError 是因为从调用方视角它就是「拿不到可用结构」；
    单独成子类是为了让错误信息能明确指向「调大 token 上限或缩短输出」，
    而不是让人去查 JSON 语法。
    """

    code = "ai_output_truncated"


class AIRefusalError(AIProviderError):
    """模型明确拒绝回答（finish_reason=content_filter 或 refusal 字段）。

    与「返回空内容」区分：拒绝是模型主动行为，重试同一个 Prompt 通常无效。
    """

    code = "ai_refusal"
    retryable = False


__all__ = [
    "AIAuthenticationError",
    "AIConfigurationError",
    "AIModelUnavailableError",
    "AIOutputTruncatedError",
    "AIProviderError",
    "AIRateLimitError",
    "AIResponseParseError",
    "AIRefusalError",
    "AISchemaValidationError",
    "AITimeoutError",
]
