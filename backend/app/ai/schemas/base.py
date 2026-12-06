"""AI 层对外契约（M4.1）：统一响应结构 + Token 用量。

这三个模型的定位是「跨层交接凭据」：
- Provider 产出 `AICompletion`（原始文本 + 用量）；
- StructuredOutputEngine 产出 `AIResult[T]`（已验证对象 or 结构化错误）；
- API 把 `AIResult[T]` 直接序列化给前端，前端只认这一种形状。

刻意设计成**从不抛异常给 API 层**：Playground 拿到「模型返回了坏 JSON」时需要的
是 200 + `success=false` + 明确 error_code（便于前端展示与重试），而不是 500。
异常仍然存在——它们只活在三层内部，到 `AIResult` 边界被翻译成错误码。

`input_tokens` / `output_tokens` 全用 `int | None`：模型没给就是 None，
序列化成 null，前端显示「—」。用 0 会让「没测量」和「真的零消耗」无法区分。
"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import Field

from app.schemas._base import CamelModel

T = TypeVar("T")


class TokenUsage(CamelModel):
    """Token 用量。任一字段为 None 表示模型没提供该项。"""

    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)

    @property
    def measured(self) -> bool:
        """是否至少有一项真实测量值——用于区分「没报」与「报了 0」。"""
        return self.input_tokens is not None or self.output_tokens is not None


class AIResult(CamelModel, Generic[T]):
    """统一 AI 调用结果。

    字段顺序按「前端首屏需要的信息」排列：success 与 content 决定渲染分支，
    后面是排障用的元数据。
    """

    success: bool
    content: T | None = None

    model: str = ""
    provider: str = ""
    latency_ms: int = Field(default=0, ge=0)
    # 与响应体里的 usage 分开：这里保持扁平，避免前端多套一层。
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)

    error_code: str | None = None
    error_message: str | None = None
    # 结构化校验失败时的逐字段问题，形如 [{"loc": ["nodes", 0, "name"], "msg": "..."}]
    error_details: list[dict[str, Any]] | None = None

    # 可观测性：重试了几次、是否发生过 JSON 模式降级。None 表示不适用。
    retry_count: int = Field(default=0, ge=0)
    json_mode: str | None = None
    request_id: str | None = None

    @property
    def usage(self) -> TokenUsage:
        return TokenUsage(input_tokens=self.input_tokens, output_tokens=self.output_tokens)

    @classmethod
    def ok(
        cls,
        content: T,
        *,
        model: str,
        provider: str,
        latency_ms: int,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        retry_count: int = 0,
        json_mode: str | None = None,
        request_id: str | None = None,
    ) -> AIResult[T]:
        return cls(
            success=True,
            content=content,
            model=model,
            provider=provider,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            retry_count=retry_count,
            json_mode=json_mode,
            request_id=request_id,
        )

    @classmethod
    def fail(
        cls,
        *,
        error_code: str,
        error_message: str,
        model: str = "",
        provider: str = "",
        latency_ms: int = 0,
        retry_count: int = 0,
        json_mode: str | None = None,
        request_id: str | None = None,
        error_details: list[dict[str, Any]] | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> AIResult[T]:
        return cls(
            success=False,
            content=None,
            model=model,
            provider=provider,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            error_code=error_code,
            error_message=error_message,
            error_details=error_details,
            retry_count=retry_count,
            json_mode=json_mode,
            request_id=request_id,
        )


__all__ = ["AIResult", "TokenUsage"]
