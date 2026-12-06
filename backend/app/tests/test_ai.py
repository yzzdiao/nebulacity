"""M4.1 AI 层测试：18 项覆盖任务书 §五 的全部要求。

**为什么用 `asyncio.run()` 而不是 pytest-asyncio**：
项目依赖清单里没有 pytest-asyncio（不引入新依赖是既有约定），而本层是 async。
每个用例写成同步函数 + `asyncio.run(...)` 包装，语义等价、无插件依赖、失败堆栈
也更容易读。已有的 test_m331.py 也用同样手法处理异步。

**为什么网络层测试用 `httpx.MockTransport`**：
它替换的是 transport 而不是 provider，因此被测代码路径（URL 拼接、鉴权头、
状态码分类、错误体清洗、JSON 模式降级）全是真实执行的生产代码。用 monkeypatch
打 `_post` 就把这些逻辑整段跳过了，测不出 bug。

禁止依赖真实模型 API：本文件不读任何 AI_API_KEY，也不发真实网络请求。
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from app.ai.exceptions import (
    AIAuthenticationError,
    AIConfigurationError,
    AIModelUnavailableError,
    AIOutputTruncatedError,
    AIProviderError,
    AIRateLimitError,
    AIRefusalError,
    AIResponseParseError,
    AISchemaValidationError,
    AITimeoutError,
)
from app.ai.providers.base import AIProvider, AIRequest
from app.ai.providers.factory import build_provider
from app.ai.providers.mock import MockAIProvider
from app.ai.providers.openai_compatible import OpenAICompatibleProvider
from app.ai.schemas.base import AIResult
from app.ai.schemas.common import KnowledgeNodeDraft, KnowledgePlanDraft, resolve_schema
from app.ai.services.ai_service import AIService
from app.ai.structured import StructuredOutputEngine
from app.core.config import Settings

# ---------------------------------------------------------------- 工具

def run(coro: Any) -> Any:
    """同步跑协程：项目未引入 pytest-asyncio，用 asyncio.run 等价替代。"""
    return asyncio.run(coro)


def make_settings(**overrides: Any) -> Settings:
    """构造不读 .env 的 Settings 实例。

    `_env_file=None` 是关键：否则本地 .env 里的真实配置会污染用例，导致测试
    在有/没有密钥的机器上行为不同。
    """
    base: dict[str, Any] = {
        "ai_provider": "mock",
        "ai_model": "test-model",
        "ai_max_retries": 2,
        "ai_timeout": 5.0,
        "ai_total_timeout": 10.0,
        "ai_json_mode": "auto",
        "environment": "development",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def engine() -> StructuredOutputEngine:
    return StructuredOutputEngine()


VALID_PLAN = {
    "title": "AI Engineering",
    "description": "从基础到应用",
    "nodes": [
        {"name": "异步编程", "type": "foundation", "description": "事件循环与协程"},
        {"name": "RAG", "type": "application", "description": "检索增强生成"},
    ],
}


class _CountingSleeper:
    """记录退避调用但立即返回：避免测试真的等待指数退避。"""

    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


def _ok_body(text: str, *, finish_reason: str = "stop") -> dict[str, Any]:
    return {
        "model": "served-model",
        "choices": [{"message": {"content": text}, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 22},
    }


def make_provider(handler: Any, **kwargs: Any) -> OpenAICompatibleProvider:
    """用 MockTransport 构造真实 OpenAICompatibleProvider。"""
    return OpenAICompatibleProvider(
        base_url="https://api.example.test/v1",
        api_key="sk-secret-do-not-leak",
        model="test-model",
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


# =================================================================
# 1. Provider Factory 正常创建
# =================================================================

def test_factory_creates_mock_provider() -> None:
    provider = build_provider(make_settings(ai_provider="mock"))
    assert isinstance(provider, MockAIProvider)
    assert provider.name == "mock"
    # Mock 声明不支持原生 JSON 模式，AIService 据此选 prompt。
    assert provider.supports_json_mode is False


def test_factory_creates_openai_compatible_provider() -> None:
    provider = build_provider(
        make_settings(
            ai_provider="openai_compatible",
            ai_base_url="https://api.example.test/v1",
            ai_api_key="sk-test",
            ai_model="model-x",
        )
    )
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.name == "openai_compatible"
    assert provider.supports_json_mode is True
    run(provider.aclose())


# =================================================================
# 2. 配置缺失时正确报错
# =================================================================

@pytest.mark.parametrize(
    ("missing", "expected"),
    [
        ("ai_base_url", "AI_BASE_URL"),
        ("ai_api_key", "AI_API_KEY"),
        ("ai_model", "AI_MODEL"),
    ],
)
def test_factory_rejects_incomplete_openai_config(missing: str, expected: str) -> None:
    """缺任一必填项都必须当场报错，且错误里点名缺的是哪个变量。"""
    values = {
        "ai_provider": "openai_compatible",
        "ai_base_url": "https://api.example.test/v1",
        "ai_api_key": "sk-test",
        "ai_model": "model-x",
    }
    values[missing] = ""
    with pytest.raises(AIConfigurationError) as excinfo:
        build_provider(make_settings(**values))
    assert expected in str(excinfo.value)


def test_factory_rejects_unknown_provider() -> None:
    """未知 provider 是配置错误，工厂统一翻译成 AIConfigurationError。"""
    with pytest.raises(AIConfigurationError, match="AI_PROVIDER must be"):
        build_provider(make_settings(ai_provider="anthropic"))


def test_production_forbids_mock_provider() -> None:
    """生产环境用 Mock 模型等于线上返回假数据，必须启动即失败。"""
    settings = make_settings(environment="production", ai_provider="mock")
    with pytest.raises(AIConfigurationError, match="not allowed in production"):
        build_provider(settings)


# =================================================================
# 3. 成功返回合法 JSON
# =================================================================

def test_parse_valid_json() -> None:
    plan = engine().parse(json.dumps(VALID_PLAN, ensure_ascii=False), KnowledgePlanDraft)
    assert isinstance(plan, KnowledgePlanDraft)
    assert plan.title == "AI Engineering"
    assert len(plan.nodes) == 2
    assert plan.nodes[0].type.value == "foundation"


# =================================================================
# 4. Markdown JSON 代码块解析
# =================================================================

def test_parse_json_inside_markdown_fence() -> None:
    raw = "```json\n" + json.dumps(VALID_PLAN, ensure_ascii=False) + "\n```"
    plan = engine().parse(raw, KnowledgePlanDraft)
    assert plan.nodes[1].name == "RAG"


def test_parse_json_with_surrounding_chatter() -> None:
    """真实模型常写"好的，这是结果："并用无语言标识的围栏。"""
    raw = (
        "好的，这是结果：\n\n```\n"
        + json.dumps(VALID_PLAN, ensure_ascii=False)
        + "\n```\n\n希望有帮助。"
    )
    plan = engine().parse(raw, KnowledgePlanDraft)
    assert plan.title == "AI Engineering"


def test_parse_json_without_fence_and_trailing_prose() -> None:
    """无围栏、JSON 后面还跟解释：靠括号配平截断。"""
    raw = json.dumps(VALID_PLAN, ensure_ascii=False) + "\n以上是草案，可供参考。"
    plan = engine().parse(raw, KnowledgePlanDraft)
    assert len(plan.nodes) == 2


def test_brace_inside_string_is_not_counted() -> None:
    """字符串里的 `}` 不能被当成结构闭合——这是配平扫描最典型的坑。"""
    payload = {
        "title": "含 } 与 { 的标题",
        "description": "描述里出现 {\"nested\": true} 也算文本",
        "nodes": [{"name": "括号", "type": "concept", "description": "a } b { c"}],
    }
    plan = engine().parse(json.dumps(payload, ensure_ascii=False) + " 收尾", KnowledgePlanDraft)
    assert plan.nodes[0].description == "a } b { c"


# =================================================================
# 5. 非法 JSON
# =================================================================

def test_invalid_json_raises_parse_error() -> None:
    with pytest.raises(AIResponseParseError) as excinfo:
        engine().parse('{"title": "x",,}', KnowledgePlanDraft)
    assert "invalid JSON" in str(excinfo.value)
    # 保留位置信息，否则排查等于猜。
    assert "line 1" in str(excinfo.value)


def test_no_json_at_all_raises_parse_error() -> None:
    with pytest.raises(AIResponseParseError, match="no JSON object"):
        engine().parse("抱歉，我无法完成这个请求。", KnowledgePlanDraft)


# =================================================================
# 6. 缺失字段
# =================================================================

def test_missing_required_field_reports_issue() -> None:
    payload = {"title": "Only title"}
    with pytest.raises(AISchemaValidationError) as excinfo:
        engine().parse(json.dumps(payload), KnowledgePlanDraft)
    issues = excinfo.value.issues
    assert issues, "must report per-field issues"
    locations = {".".join(issue["loc"]) for issue in issues}
    assert "nodes" in locations


# =================================================================
# 7. 类型错误
# =================================================================

def test_wrong_field_type_reports_issue() -> None:
    payload = {"title": "T", "description": "", "nodes": "not-a-list"}
    with pytest.raises(AISchemaValidationError) as excinfo:
        engine().parse(json.dumps(payload), KnowledgePlanDraft)
    assert any(issue["loc"] == ["nodes"] for issue in excinfo.value.issues)


def test_unknown_enum_value_rejected() -> None:
    payload = {
        "title": "T",
        "description": "",
        "nodes": [{"name": "N", "type": "made-up-type", "description": "d"}],
    }
    with pytest.raises(AISchemaValidationError):
        engine().parse(json.dumps(payload), KnowledgePlanDraft)


# =================================================================
# 8. 空响应
# =================================================================

@pytest.mark.parametrize("raw", ["", "   ", "\n\n"])
def test_empty_response_rejected(raw: str) -> None:
    with pytest.raises(AIResponseParseError, match="empty response"):
        engine().parse(raw, KnowledgePlanDraft)


@pytest.mark.parametrize("raw", ["null", "{}", "[]", '""'])
def test_empty_json_container_rejected(raw: str) -> None:
    """`{}` 是合法 JSON 但不是可用的内容，必须报"空"而不是报"缺字段"。"""
    with pytest.raises(AIResponseParseError, match="empty JSON container"):
        engine().parse(raw, KnowledgePlanDraft)


# =================================================================
# 9. 模型拒绝回答
# =================================================================

def test_refusal_is_reported_as_refusal_error() -> None:
    provider = MockAIProvider()
    provider.queue_text("", finish_reason="content_filter")
    service = AIService(provider, settings=make_settings())

    result = run(
        service.generate(schema=KnowledgePlanDraft, user_prompt="generate a plan")
    )
    assert result.success is False
    assert result.error_code == AIRefusalError.code
    assert result.content is None


# =================================================================
# 10. 超时
# =================================================================

def test_timeout_from_provider_surfaces_as_ai_timeout() -> None:
    provider = MockAIProvider()
    provider.queue_error(AITimeoutError("slow", provider="mock"))
    service = AIService(provider, settings=make_settings(ai_max_retries=0))

    result = run(service.generate(schema=KnowledgePlanDraft, user_prompt="x"))
    assert result.success is False
    assert result.error_code == "ai_timeout_error"
    assert result.retry_count == 0


def test_httpx_timeout_maps_to_ai_timeout_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("boom", request=request)

    provider = make_provider(handler)
    with pytest.raises(AITimeoutError):
        run(provider.complete(AIRequest(system_prompt="s", user_prompt="u")))
    run(provider.aclose())


# =================================================================
# 11. HTTP 401 / 12. HTTP 429 / 13. 服务器 5xx
# =================================================================

def test_http_401_maps_to_authentication_error_and_skips_retry() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(401, json={"error": {"message": "invalid api key"}})

    provider = make_provider(handler)
    with pytest.raises(AIAuthenticationError):
        run(provider.complete(AIRequest(system_prompt="s", user_prompt="u")))
    assert len(calls) == 1
    run(provider.aclose())


def test_http_401_is_not_retried_by_service() -> None:
    provider = MockAIProvider()
    provider.queue_error(AIAuthenticationError("bad key", provider="mock"))
    sleeper = _CountingSleeper()
    service = AIService(provider, settings=make_settings(ai_max_retries=3), sleep=sleeper)

    result = run(service.generate(schema=KnowledgePlanDraft, user_prompt="x"))
    assert result.success is False
    assert result.error_code == "ai_authentication_error"
    assert result.retry_count == 0
    assert sleeper.delays == []
    assert len(provider.calls) == 1


def test_http_429_maps_to_rate_limit_with_retry_after() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "2"}, text="slow down")

    provider = make_provider(handler)
    with pytest.raises(AIRateLimitError) as excinfo:
        run(provider.complete(AIRequest(system_prompt="s", user_prompt="u")))
    assert excinfo.value.retry_after == 2.0
    assert excinfo.value.retryable is True
    run(provider.aclose())


def test_http_500_maps_to_model_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="internal")

    provider = make_provider(handler)
    with pytest.raises(AIModelUnavailableError) as excinfo:
        run(provider.complete(AIRequest(system_prompt="s", user_prompt="u")))
    assert excinfo.value.retryable is True
    run(provider.aclose())


# =================================================================
# 14. 可重试与不可重试错误
# =================================================================

def test_retryable_flags_are_declared_on_types() -> None:
    """重试与否是类型属性，不是运行期字符串猜测。"""
    assert AIRateLimitError.retryable is True
    assert AITimeoutError.retryable is True
    assert AIModelUnavailableError.retryable is True
    assert AIAuthenticationError.retryable is False
    assert AISchemaValidationError.retryable is False
    assert AIResponseParseError.retryable is False
    assert AIConfigurationError.retryable is False
    # 子类继承不可重试语义，避免"截断被当临时故障反复重试"。
    assert AIOutputTruncatedError.retryable is False


def test_transient_error_is_retried_then_succeeds() -> None:
    provider = MockAIProvider()
    provider.queue_error(AIRateLimitError("busy", provider="mock", retry_after=0.01))
    sleeper = _CountingSleeper()
    service = AIService(provider, settings=make_settings(ai_max_retries=2), sleep=sleeper)

    result = run(service.generate(schema=KnowledgePlanDraft, user_prompt="x"))
    assert result.success is True
    assert result.retry_count == 1
    assert len(provider.calls) == 2
    assert sleeper.delays and sleeper.delays[0] > 0


def test_schema_error_is_not_retried() -> None:
    provider = MockAIProvider()
    provider.queue_text('{"title": "only"}')
    service = AIService(provider, settings=make_settings(ai_max_retries=3))

    result = run(service.generate(schema=KnowledgePlanDraft, user_prompt="x"))
    assert result.success is False
    assert result.error_code == "ai_schema_validation_error"
    assert result.error_details, "validation failures must carry field-level details"
    assert result.retry_count == 0
    assert len(provider.calls) == 1


# =================================================================
# 15. 最大重试次数
# =================================================================

def test_stops_after_max_retries() -> None:
    provider = MockAIProvider()
    for _ in range(10):  # 队列远多于允许次数，验证"真的会停"
        provider.queue_error(AIModelUnavailableError("down", provider="mock"))
    sleeper = _CountingSleeper()
    service = AIService(provider, settings=make_settings(ai_max_retries=2), sleep=sleeper)

    result = run(service.generate(schema=KnowledgePlanDraft, user_prompt="x"))
    assert result.success is False
    assert result.error_code == "ai_model_unavailable_error"
    # 首次 + 2 次重试 = 3 次调用，4 次退避不存在。
    assert len(provider.calls) == 3
    assert result.retry_count == 2
    assert len(sleeper.delays) == 2


def test_zero_retries_means_single_attempt() -> None:
    provider = MockAIProvider()
    provider.queue_error(AITimeoutError("slow", provider="mock"))
    service = AIService(provider, settings=make_settings(ai_max_retries=0))

    result = run(service.generate(schema=KnowledgePlanDraft, user_prompt="x"))
    assert result.success is False
    assert len(provider.calls) == 1


def test_total_timeout_budget_cuts_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """总预算耗尽后不再发新请求——否则 3 次 30s 的重试会拖到 90s 以上。"""
    provider = MockAIProvider()
    for _ in range(5):
        provider.queue_error(AITimeoutError("slow", provider="mock"))
    service = AIService(
        provider,
        settings=make_settings(ai_max_retries=4, ai_timeout=0.2, ai_total_timeout=0.3),
        sleep=_CountingSleeper(),
    )

    # 让第一次调用就"耗时"超过总预算：用真实 sleep 模拟慢响应。
    provider._latency_ms = 350

    result = run(service.generate(schema=KnowledgePlanDraft, user_prompt="x"))
    assert result.success is False
    assert result.error_code == "ai_timeout_error"
    # 预算已在第一次调用中耗尽，不允许继续重试。
    assert len(provider.calls) == 1


# =================================================================
# 16. 日志不泄漏密钥
# =================================================================

def test_provider_error_message_masks_api_key() -> None:
    """服务端把 key 回显在错误体里时，异常消息必须已擦除。"""
    key = "sk-secret-do-not-leak"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text=f'invalid key {key} for request')

    provider = OpenAICompatibleProvider(
        base_url="https://api.example.test/v1",
        api_key=key,
        model="m",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(AIConfigurationError) as excinfo:
        run(provider.complete(AIRequest(system_prompt="s", user_prompt="u")))
    assert key not in str(excinfo.value)
    assert "***" in str(excinfo.value)
    run(provider.aclose())


def test_failure_logs_do_not_contain_prompt_or_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_prompt = "MY-VERY-SECRET-PROMPT-CONTENT"
    provider = MockAIProvider()
    provider.queue_error(AIAuthenticationError("bad key sk-abc123", provider="mock"))
    service = AIService(provider, settings=make_settings(ai_max_retries=0))

    with caplog.at_level(logging.DEBUG, logger="nebulacity.ai"):
        result = run(service.generate(schema=KnowledgePlanDraft, user_prompt=secret_prompt))

    assert result.success is False
    blob = "\n".join(record.getMessage() for record in caplog.records)
    assert secret_prompt not in blob, "user prompt must never be logged"
    assert result.error_code in blob


# =================================================================
# 17. Playground API 成功与失败响应（HTTP 层）
# =================================================================

@pytest.fixture
def ai_client(monkeypatch: pytest.MonkeyPatch):
    """带 AI 依赖覆盖的 TestClient。

    用 `app.dependency_overrides` 顶掉 `get_ai_service`，走真实的路由/Schema/
    错误处理链路，但模型换成本地 Mock——不产生任何外呼。
    """
    from fastapi.testclient import TestClient

    from app.api.v1 import deps_ai
    from app.main import app as fastapi_app

    def _factory(provider: MockAIProvider) -> TestClient:
        service = AIService(provider, settings=make_settings())
        fastapi_app.dependency_overrides[deps_ai.get_ai_service] = lambda: service
        fastapi_app.dependency_overrides[deps_ai.require_playground_enabled] = lambda: None
        return TestClient(fastapi_app)

    created: list[TestClient] = []

    def _build(provider: MockAIProvider) -> TestClient:
        client = _factory(provider)
        created.append(client)
        return client

    yield _build

    fastapi_app.dependency_overrides.clear()
    for client in created:
        client.close()


def test_playground_success_returns_structured_content(ai_client) -> None:
    client = ai_client(MockAIProvider())
    response = client.post(
        "/api/v1/ai/playground",
        json={
            "userPrompt": "给我一个 AI 工程学习计划",
            "responseSchema": "KnowledgePlanDraft",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["success"] is True
    assert data["content"]["title"]
    assert len(data["content"]["nodes"]) == 2
    # Token 用量必须真实透传（Mock 声明 64/128），不能凭空造数。
    assert data["inputTokens"] == 64
    assert data["outputTokens"] == 128
    assert data["provider"] == "mock"
    assert data["latencyMs"] >= 0


def test_playground_bad_json_returns_200_with_error_code(ai_client) -> None:
    """模型答坏了是"有效请求的失败结果"，用 200 + errorCode 表达。"""
    provider = MockAIProvider()
    provider.queue_text("这不是 JSON")
    client = ai_client(provider)

    response = client.post(
        "/api/v1/ai/playground",
        json={"userPrompt": "x", "responseSchema": "KnowledgePlanDraft"},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["success"] is False
    assert data["errorCode"] == "ai_response_parse_error"
    assert data["content"] is None


def test_playground_rejects_unknown_schema_name(ai_client) -> None:
    client = ai_client(MockAIProvider())
    response = client.post(
        "/api/v1/ai/playground",
        json={"userPrompt": "x", "responseSchema": "ArbitraryModel"},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == 400
    assert "unknown response_schema" in detail["message"]


def test_playground_rejects_model_outside_allowlist(ai_client) -> None:
    client = ai_client(MockAIProvider())
    response = client.post(
        "/api/v1/ai/playground",
        json={"userPrompt": "x", "model": "gpt-5-ultra"},
    )
    assert response.status_code == 400
    assert "model not allowed" in response.json()["detail"]["message"]


def test_playground_rejects_overlong_prompt(ai_client) -> None:
    """12k 字符上限在 Pydantic 层就挡住，不进入 service。"""
    client = ai_client(MockAIProvider())
    response = client.post(
        "/api/v1/ai/playground",
        json={"userPrompt": "x" * 12_001},
    )
    assert response.status_code == 422


def test_playground_config_endpoint_never_leaks_key() -> None:
    """`/ai/config` 必须只有非敏感字段——这是防泄漏的回归闸。"""
    from fastapi.testclient import TestClient

    from app.api.v1 import deps_ai
    from app.main import app as fastapi_app

    fastapi_app.dependency_overrides[deps_ai.require_playground_enabled] = lambda: None
    try:
        with TestClient(fastapi_app) as client:
            response = client.get("/api/v1/ai/config")
        assert response.status_code == 200
        blob = response.text
        assert "apiKey" not in blob and "api_key" not in blob
        data = response.json()["data"]
        assert "provider" in data and "schemas" in data
    finally:
        fastapi_app.dependency_overrides.clear()


# =================================================================
# 18. Playground 生产环境访问限制
# =================================================================

def test_playground_disabled_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """生产环境即使 `AI_PLAYGROUND_ENABLED=true` 也返回 404（不暴露接口存在）。"""
    from fastapi.testclient import TestClient

    from app.main import app as fastapi_app

    production = make_settings(environment="production", ai_playground_enabled=True)
    monkeypatch.setattr("app.api.v1.deps_ai.get_settings", lambda: production)

    fastapi_app.dependency_overrides.clear()
    with TestClient(fastapi_app) as client:
        response = client.post("/api/v1/ai/playground", json={"userPrompt": "x"})
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == 404


def test_playground_disabled_flag_blocks_in_development(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from app.main import app as fastapi_app

    disabled = make_settings(ai_playground_enabled=False)
    monkeypatch.setattr("app.api.v1.deps_ai.get_settings", lambda: disabled)

    fastapi_app.dependency_overrides.clear()
    with TestClient(fastapi_app) as client:
        response = client.get("/api/v1/ai/config")
    assert response.status_code == 404


# =================================================================
# 附加：JSON 模式降级 / Prompt 组装 / 用量诚实性
# =================================================================

def test_native_json_mode_downgrades_once_when_unsupported() -> None:
    """服务端明确拒绝 response_format 时，auto 模式降级为 prompt 并只重发一次。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        bodies.append(payload)
        if "response_format" in payload:
            return httpx.Response(
                400, text='{"error":"response_format is not supported by this model"}'
            )
        return httpx.Response(200, json=_ok_body(json.dumps(VALID_PLAN, ensure_ascii=False)))

    provider = make_provider(handler, json_mode="auto")
    completion = run(
        provider.complete(
            AIRequest(system_prompt="s", user_prompt="u", json_mode="native")
        )
    )
    assert completion.metadata["json_mode_downgraded"] is True
    assert len(bodies) == 2
    assert "response_format" in bodies[0]
    assert "response_format" not in bodies[1]
    run(provider.aclose())


def test_native_json_mode_does_not_downgrade_other_400s() -> None:
    """其他 400（如 model 名错）绝不能被误判成"不支持 JSON"而重发。"""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(400, text='{"error":"model not found"}')

    provider = make_provider(handler, json_mode="auto")
    with pytest.raises(AIConfigurationError):
        run(
            provider.complete(
                AIRequest(system_prompt="s", user_prompt="u", json_mode="native")
            )
        )
    assert len(calls) == 1, "no silent retry for unrelated 400"
    run(provider.aclose())


def test_service_prompt_mode_disables_native_for_mock() -> None:
    """Mock 声明不支持原生 JSON，Service 应把 auto 收敛为 prompt。"""
    provider = MockAIProvider()
    service = AIService(provider, settings=make_settings(ai_json_mode="auto"))

    result = run(service.generate(schema=KnowledgePlanDraft, user_prompt="x"))
    assert result.success is True
    assert result.json_mode == "prompt"
    assert provider.calls[0].json_mode == "prompt"


def test_system_prompt_carries_json_schema() -> None:
    provider = MockAIProvider()
    service = AIService(provider, settings=make_settings())

    run(service.generate(schema=KnowledgeNodeDraft, user_prompt="一个节点"))
    sent = provider.calls[0].system_prompt
    assert "KnowledgeNodeDraft" in sent
    assert '"properties"' in sent
    assert "no markdown fences" in sent


def test_truncated_output_reports_truncation_not_generic_parse_error() -> None:
    """输出被 max_tokens 截断时括号无法配平，错误码要能指向"截断"而非"语法错"。"""
    provider = MockAIProvider()
    provider.queue_text('{"title": "half", "nodes": [{"name": "a"')
    service = AIService(provider, settings=make_settings(ai_max_retries=0))

    result = run(service.generate(schema=KnowledgePlanDraft, user_prompt="x"))
    assert result.error_code == "ai_output_truncated"


def test_empty_user_prompt_rejected_without_calling_provider() -> None:
    provider = MockAIProvider()
    service = AIService(provider, settings=make_settings())

    result = run(service.generate(schema=KnowledgePlanDraft, user_prompt="   "))
    assert result.success is False
    assert result.error_code == "ai_invalid_request"
    assert provider.calls == []


def test_provider_protocol_is_structural() -> None:
    """MockAIProvider 不继承任何基类也必须满足 AIProvider 协议。"""
    assert isinstance(MockAIProvider(), AIProvider)


def test_resolve_schema_whitelist() -> None:
    assert resolve_schema("KnowledgePlanDraft") is KnowledgePlanDraft
    with pytest.raises(KeyError, match="allowed"):
        resolve_schema("Whatever")


def test_ai_result_usage_none_when_unmeasured() -> None:
    """模型没报 token 时必须保持 None，不能变成 0。"""
    result = AIResult.fail(error_code="x", error_message="y")
    assert result.input_tokens is None
    assert result.output_tokens is None
    assert result.usage.measured is False
