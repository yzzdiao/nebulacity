"""OpenAI 兼容 Provider（M4.1）：一个适配器打通所有 /chat/completions 兼容服务。

覆盖 Groq、DeepSeek、Together、vLLM、Ollama、LM Studio、OpenRouter 等——它们的
差异只在「支持哪些参数」，不在协议形状。因此这里不做「按厂商分支」，而是做
**能力探测 + 单次降级**：

1. `AI_JSON_MODE=native`：始终带 `response_format={"type":"json_object"}`，服务端
   不支持就让它 400，我们翻译成 AIConfigurationError 让人去改配置。
2. `AI_JSON_MODE=prompt`：从不带 response_format，靠提示词约束。
3. `AI_JSON_MODE=auto`（默认）：第一次带 native；如果服务端明确以 400 拒绝且
   错误体提到 response_format / json，就**这一次调用**降级为 prompt 重发一次，
   并在 metadata 里留下 `json_mode_downgraded=True`。降级只发生在「服务端说不
   支持」这一种情形，绝不因为「模型输出不是合法 JSON」而放宽——那是解析层的
   问题，必须让 AISchemaValidationError / AIResponseParseError 冒出来。

安全边界：
- api_key 只出现在请求头，绝不进 URL、日志、异常消息或返回值。
- `_safe_message` 对服务端错误体做截断，避免把回显的 Prompt 写进日志。
- base_url 由 Settings 决定，客户端无法注入（Playground 不接受 URL 参数）。
"""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from app.ai.exceptions import (
    AIAuthenticationError,
    AIConfigurationError,
    AIModelUnavailableError,
    AIProviderError,
    AIRateLimitError,
    AITimeoutError,
)
from app.ai.providers.base import AICompletion, AIRequest

logger = logging.getLogger("nebulacity.ai.provider")

# 服务端错误体最多保留这么多字符写进异常消息：足够定位，又不至于把
# 用户 Prompt 回显出来（兼容服务常在 400 里回显 input）。
_ERROR_PREVIEW_LIMIT = 240

# 判定「服务端不支持 response_format」的线索词。只在这里用 400/422 上下文判断，
# 不做全局子串匹配，避免把其他参数错误误判成 JSON 能力缺失。
_JSON_UNSUPPORTED_HINTS = ("response_format", "json_object", "json mode", "json_schema")


def _safe_message(raw: str) -> str:
    """压缩并截断服务端错误文本，去掉换行以保持单行日志。"""
    text = " ".join((raw or "").split())
    if len(text) > _ERROR_PREVIEW_LIMIT:
        text = text[:_ERROR_PREVIEW_LIMIT] + "…"
    return text


class OpenAICompatibleProvider:
    """基于 httpx.AsyncClient 的最小实现，不依赖官方 openai SDK。

    不用 SDK 的理由：官方 SDK 对「非 OpenAI 服务」的参数校验过严（它会拒绝
    自己不认识的 base_url 与字段组合），而本项目的目标恰恰是兼容一堆松散的
    第三方实现。直接打 HTTP，可控性更高，也少一个重依赖。
    """

    name = "openai_compatible"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        json_mode: str = "auto",
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not base_url.strip():
            raise AIConfigurationError("AI_BASE_URL is required", provider=self.name)
        if not api_key.strip():
            raise AIConfigurationError("AI_API_KEY is required", provider=self.name)
        if not model.strip():
            raise AIConfigurationError("AI_MODEL is required", provider=self.name)

        self._endpoint = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key.strip()
        self._default_model = model.strip()
        self._json_mode = json_mode.strip().lower() or "auto"
        self._timeout = timeout
        # transport 只在测试里注入 ASGITransport / MockTransport；生产走默认连接池。
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            transport=transport,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
        )

    # ------------------------------------------------------------------ 能力

    @property
    def supports_json_mode(self) -> bool:
        """配置层面的声明；真实能力仍以服务端响应为准（auto 会实测）。"""
        return self._json_mode in {"auto", "native"}

    # ------------------------------------------------------------------ 调用

    async def complete(self, request: AIRequest) -> AICompletion:
        model = (request.model or self._default_model).strip()
        want_native = request.json_mode == "native" and self.supports_json_mode

        payload = self._build_payload(request, model, native=want_native)
        try:
            data = await self._post(payload, model=model, timeout=request.timeout)
        except AIProviderError as exc:
            # 只有「服务端明确说不支持 response_format」+ auto 模式，才降级重发一次。
            if (
                want_native
                and self._json_mode == "auto"
                and isinstance(exc, AIConfigurationError)
                and _mentions_json_unsupported(str(exc))
            ):
                logger.info(
                    "provider=%s model=%s json_mode downgraded native->prompt",
                    self.name,
                    model,
                )
                payload = self._build_payload(request, model, native=False)
                data = await self._post(payload, model=model, timeout=request.timeout)
                return self._to_completion(data, model, downgraded=True)
            raise
        return self._to_completion(data, model, downgraded=False)

    def _build_payload(self, request: AIRequest, model: str, *, native: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "temperature": request.temperature,
        }
        if request.max_output_tokens:
            payload["max_tokens"] = request.max_output_tokens
        if native:
            payload["response_format"] = {"type": "json_object"}
        return payload

    async def _post(self, payload: dict[str, Any], *, model: str, timeout: float) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            response = await self._client.post(self._endpoint, json=payload, timeout=timeout)
        except httpx.TimeoutException as exc:
            raise AITimeoutError(
                f"request timed out after {timeout:.1f}s",
                provider=self.name,
                model=model,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIModelUnavailableError(
                f"connection failed: {type(exc).__name__}",
                provider=self.name,
                model=model,
            ) from exc

        elapsed_ms = (time.perf_counter() - started) * 1000
        self._raise_for_status(response, model=model, elapsed_ms=elapsed_ms)

        try:
            data = response.json()
        except ValueError as exc:
            raise AIModelUnavailableError(
                "provider returned non-JSON body",
                provider=self.name,
                model=model,
            ) from exc
        if not isinstance(data, dict):
            raise AIModelUnavailableError(
                "provider returned unexpected body shape",
                provider=self.name,
                model=model,
            )
        return data

    def _raise_for_status(
        self, response: httpx.Response, *, model: str, elapsed_ms: float
    ) -> None:
        status = response.status_code
        if status < 400:
            return

        detail = _safe_message(response.text or "")
        # 错误体里可能回显 api_key（少见但存在），兜底擦除一次。
        detail = detail.replace(self._api_key, "***")

        if status in (401, 403):
            raise AIAuthenticationError(
                f"authentication failed (HTTP {status}): {detail}",
                provider=self.name,
                model=model,
            )
        if status == 429:
            raise AIRateLimitError(
                f"rate limited (HTTP 429): {detail}",
                provider=self.name,
                model=model,
                retry_after=_parse_retry_after(response.headers.get("retry-after")),
            )
        if status in (400, 404, 422):
            # 400 多数是参数/能力不匹配；404 多为 base_url 或 model 名写错。
            raise AIConfigurationError(
                f"provider rejected request (HTTP {status}): {detail}",
                provider=self.name,
                model=model,
            )
        if status >= 500:
            raise AIModelUnavailableError(
                f"provider error (HTTP {status}): {detail}",
                provider=self.name,
                model=model,
            )
        logger.debug("unmapped provider status %s in %.1f ms", status, elapsed_ms)
        raise AIProviderError(
            f"unexpected provider status (HTTP {status}): {detail}",
            provider=self.name,
            model=model,
        )

    def _to_completion(
        self, data: dict[str, Any], model: str, *, downgraded: bool
    ) -> AICompletion:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AIModelUnavailableError(
                "provider response has no choices", provider=self.name, model=model
            )
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message") if isinstance(first.get("message"), dict) else {}
        text = message.get("content")
        if not isinstance(text, str):
            # 有些兼容实现把 refusal 单独放在 message.refusal 上。
            text = ""

        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        metadata: dict[str, Any] = {"json_mode_downgraded": downgraded}
        if isinstance(data.get("system_fingerprint"), str):
            metadata["system_fingerprint"] = data["system_fingerprint"]
        if isinstance(message.get("refusal"), str) and message["refusal"]:
            metadata["refusal"] = message["refusal"]

        return AICompletion(
            text=text,
            model=str(data.get("model") or model),
            provider=self.name,
            finish_reason=first.get("finish_reason") if isinstance(first.get("finish_reason"), str) else None,
            input_tokens=_as_int(usage.get("prompt_tokens")),
            output_tokens=_as_int(usage.get("completion_tokens")),
            metadata=metadata,
        )

    async def aclose(self) -> None:
        await self._client.aclose()


def _as_int(value: Any) -> int | None:
    """只接受真正的整数；None / 字符串 / 布尔一律返回 None（不虚构用量）。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def _parse_retry_after(raw: str | None) -> float | None:
    if not raw:
        return None
    try:
        seconds = float(raw.strip())
    except (TypeError, ValueError):
        return None
    return seconds if seconds >= 0 else None


def _mentions_json_unsupported(message: str) -> bool:
    lowered = message.lower()
    return any(hint in lowered for hint in _JSON_UNSUPPORTED_HINTS)


__all__ = ["OpenAICompatibleProvider"]
