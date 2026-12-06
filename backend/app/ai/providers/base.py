"""Provider 抽象（M4.1）：业务层只认这一层，永远不 import 厂商 SDK。

三层职责切分：
- `AIRequest` / `AICompletion`：跨 Provider 的数据契约，不含任何厂商字段。
- `AIProvider`（Protocol）：唯一需要实现的方法 `complete()`。用 Protocol 而不是
  ABC，是为了让测试里的假 Provider 不必继承任何东西——结构化子类型就是契约。
- 具体实现（openai_compatible / mock）只负责「发请求 + 把失败翻译成 AI 异常」，
  不做 JSON 解析与 Schema 校验，那是 StructuredOutputEngine 的活。

为什么让 provider 只返回文本而不返回解析结果：
不同厂商对 JSON 模式的支持差异巨大（有的强制 schema、有的只保证「是合法 JSON」、
有的完全不支持），一旦让 provider 参与解析，每个实现都要重复同一套容错逻辑。
把这些差异收敛成 `supports_json_mode` 一个能力位与 `json_mode` 一个开关，
解析与校验就只有一份实现。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass(slots=True)
class AIRequest:
    """一次模型调用的完整输入。

    `response_schema` 是已经 `model_json_schema()` 出来的 dict，而不是 Pydantic
    类：provider 层不该依赖具体业务 Schema，它只负责把这段 JSON 塞进请求。
    """

    system_prompt: str
    user_prompt: str
    response_schema: dict[str, Any] | None = None
    model: str = ""
    temperature: float = 0.2
    timeout: float = 30.0
    max_output_tokens: int | None = None
    # native=要求服务端强制 JSON；prompt=只在提示词里约定；由 Service 决策后写入。
    json_mode: str = "prompt"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class AICompletion:
    """Provider 的原始返回。

    token 字段用 `None` 表示「模型没给」，绝不用 0 冒充——0 会被下游当成
    「真的用了零 token」，从而在成本统计里静默失真。
    """

    text: str
    model: str
    provider: str
    finish_reason: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    # 服务端原始响应里的可公开附注（如 system_fingerprint），仅用于排查。
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def truncated(self) -> bool:
        return (self.finish_reason or "").lower() in {"length", "max_tokens"}

    @property
    def refused(self) -> bool:
        return (self.finish_reason or "").lower() in {"content_filter", "refusal"}


@runtime_checkable
class AIProvider(Protocol):
    """所有 Provider 必须满足的最小协议。"""

    name: str

    async def complete(self, request: AIRequest) -> AICompletion:
        """执行一次调用；失败时抛 `app.ai.exceptions` 里的具体异常。"""
        ...

    @property
    def supports_json_mode(self) -> bool:
        """是否支持服务端强制 JSON 输出（OpenAI 的 response_format）。"""
        ...

    async def aclose(self) -> None:
        """释放底层连接池。生命周期由 Service 的上下文管理器管理。"""
        ...


__all__ = ["AICompletion", "AIProvider", "AIRequest"]
