"""Mock Provider（M4.1）：把「模型的各种坏行为」变成可复现的测试输入。

它不是给生产用的假数据源，而是**故障注入器**：`queued_completions` 里排好的
每一项要么是一段原始文本（模拟模型输出），要么是一个异常实例（模拟超时、
限流、认证失败）。排空后回落到 `default_text`。

为什么测试要用它而不是 monkeypatch httpx：
Provider → StructuredOutputEngine → AIService 三层各自都有失败路径，用 monkeypatch
只能验证其中一层；用真实 Provider 接口注入假数据，能把「provider 抛错 → 重试
策略 → 错误分类 → AIResult」整条链路一次跑通，且不需要任何 API Key。
"""
from __future__ import annotations

import asyncio
from collections import deque
from typing import Any

from app.ai.exceptions import AIProviderError
from app.ai.providers.base import AICompletion, AIRequest

# Mock 回显用的合法结构：与 Playground 的 KnowledgePlanDraft 形状一致，
# 让「成功路径」在默认配置下就能直接跑通，不必每个测试自己造 schema 示例。
DEFAULT_MOCK_JSON = (
    '{"title":"AI Engineering Foundation",'
    '"description":"从 Python 与数学基础通往 Agent 与 RAG 的学习路线草案",'
    '"nodes":[{"name":"Python 异步编程","type":"foundation",'
    '"description":"理解 event loop、协程与 await 的调度语义"},'
    '{"name":"RAG 检索增强","type":"application",'
    '"description":"把外部资料检索接入生成链路并控制幻觉"}]}'
)


class MockAIProvider:
    """确定性 Provider：默认返回一段合法 JSON，可按需排队指定行为。"""

    name = "mock"
    supports_json_mode = False

    def __init__(
        self,
        *,
        default_text: str = DEFAULT_MOCK_JSON,
        finish_reason: str | None = "stop",
        input_tokens: int | None = 64,
        output_tokens: int | None = 128,
        latency_ms: float = 0.0,
    ) -> None:
        self._default_text = default_text
        self._finish_reason = finish_reason
        self._input_tokens = input_tokens
        self._output_tokens = output_tokens
        self._latency_ms = latency_ms
        self._queue: deque[str | AIProviderError] = deque()
        # 记录每次请求，供测试断言「重试了几次」「带了什么 json_mode」。
        self.calls: list[AIRequest] = []

    # ---------------------------------------------------------------- 测试钩子

    def queue_text(self, text: str, *, finish_reason: str | None = "stop") -> None:
        """排一段自定义输出。finish_reason 用于模拟截断（"length"）。"""
        self._queue.append(text)
        self._finish_reason = finish_reason

    def queue_error(self, error: AIProviderError) -> None:
        """排一个待抛出的异常，用于模拟 401/429/超时/5xx。"""
        self._queue.append(error)

    def reset(self) -> None:
        self._queue.clear()
        self.calls.clear()
        self._finish_reason = "stop"

    # ---------------------------------------------------------------- 协议实现

    async def complete(self, request: AIRequest) -> AICompletion:
        self.calls.append(request)
        if self._latency_ms:
            await asyncio.sleep(self._latency_ms / 1000)

        item: str | AIProviderError = (
            self._queue.popleft() if self._queue else self._default_text
        )
        if isinstance(item, AIProviderError):
            raise item

        return AICompletion(
            text=item,
            model=request.model or "mock-model",
            provider=self.name,
            finish_reason=self._finish_reason,
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
            metadata={"mock": True},
        )

    async def aclose(self) -> None:  # pragma: no cover - 无资源可释放
        return None


def make_mock_provider(**kwargs: Any) -> MockAIProvider:
    """工厂别名，保持与 factory.py 的命名风格一致。"""
    return MockAIProvider(**kwargs)


__all__ = ["DEFAULT_MOCK_JSON", "MockAIProvider", "make_mock_provider"]
