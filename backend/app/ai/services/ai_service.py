"""AI Service（M4.1）：把「一次可能的失败调用」包装成「一个永远返回的结果」。

它是整个 AI 层唯一的编排者，负责四件事，四件事都必须在一起才能保证语义一致：

1. **构造 Prompt**：把业务输入 + Schema 约束拼成 system/user 两段，并做长度限制。
2. **重试**：只重试 `retryable` 的临时错误（429 / 超时 / 5xx），指数退避 + 抖动；
   认证失败、Schema 不符、解析失败一律不重试——重试它们只会烧配额。
3. **总超时**：`AI_TOTAL_TIMEOUT` 是硬上限。单次请求有自己的 timeout，但 3 次各
   30 秒的重试能跑到 90 秒以上，所以每次重试前都要重新计算剩余预算，用尽了就
   抛最后一次的错误，绝不无限拖延。
4. **翻译**：所有异常在出口被翻译成 `AIResult.fail()`，API 层不需要写 try/except。

**幂等性说明（任务书 §3.6 "避免重试导致重复执行非幂等业务"）**：
本层只做「读模型、拿文本」，不写库、不产生副作用。真正的业务写入由上层在拿到
`AIResult.success=True` 之后单独执行，因此这里的重试是安全的。这个前提必须保持，
否则重试样例会变成重复插入。
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
import uuid
from typing import Any, TypeVar

from pydantic import BaseModel

from app.ai.exceptions import (
    AIProviderError,
    AIRateLimitError,
    AIRefusalError,
    AITimeoutError,
)
from app.ai.providers.base import AIProvider, AIRequest
from app.ai.schemas.base import AIResult
from app.ai.structured import StructuredOutputEngine
from app.core.config import Settings, get_settings

logger = logging.getLogger("nebulacity.ai.service")

TModel = TypeVar("TModel", bound=BaseModel)

# 单次调用的 Prompt 上限（字符）。超长直接拒，不发请求：既防超支也防误用接口。
MAX_PROMPT_CHARS = 12_000
MAX_SYSTEM_PROMPT_CHARS = 4_000

# 指数退避的基准与上限（秒）。抖动范围 ±25%，避免多实例同时重试造成尖峰。
_BACKOFF_BASE = 0.5
_BACKOFF_CAP = 6.0
_JITTER_RATIO = 0.25


def _backoff_seconds(attempt: int, *, retry_after: float | None = None) -> float:
    """第 attempt 次重试（从 0 开始）前的等待秒数。

    服务端给了 Retry-After 就尊重它（但压到上限，避免一个畸形响应让请求挂几分钟）。
    """
    if retry_after is not None and retry_after >= 0:
        return min(retry_after, _BACKOFF_CAP)
    raw = min(_BACKOFF_BASE * (2**attempt), _BACKOFF_CAP)
    jitter = raw * _JITTER_RATIO
    return max(0.0, raw + random.uniform(-jitter, jitter))


class AIService:
    """结构化生成的服务入口。

    生命周期：持有 provider 与 engine 两个外部依赖，由调用方注入（测试用 Mock）。
    每次 `generate` 会记录耗时、重试次数与 token 用量，写一条结构化日志。
    """

    def __init__(
        self,
        provider: AIProvider,
        *,
        settings: Settings | None = None,
        engine: StructuredOutputEngine | None = None,
        sleep: Any = asyncio.sleep,
    ) -> None:
        self._provider = provider
        self._settings = settings or get_settings()
        self._engine = engine or StructuredOutputEngine()
        # sleep 可注入：测试里换成「立即返回并记录调用」，不必真的等退避。
        self._sleep = sleep

    # ---------------------------------------------------------------- 只读视图

    @property
    def provider_name(self) -> str:
        """下游（如知识计划 Service）要在响应里标注用了哪家 provider。

        暴露只读属性而不是让调用方摸 `_provider.name`：`_` 前缀是私有约定，
        跨模块访问会让「Provider 接口长什么样」这件事散落在多个文件里。
        """
        return getattr(self._provider, "name", "")

    @property
    def model_name(self) -> str:
        return (self._settings.ai_model or "").strip()

    @property
    def json_mode(self) -> str:
        """当前实际会用的 JSON 模式（把配置里的 auto 收敛后的值）。"""
        return self._decide_json_mode()

    @property
    def settings(self) -> Settings:
        return self._settings

    # ---------------------------------------------------------------- 主入口

    async def generate(
        self,
        *,
        schema: type[TModel],
        user_prompt: str,
        system_prompt: str = "",
        model: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        request_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AIResult[TModel]:
        """生成并校验一个结构化对象。永不抛异常——失败以 AIResult 返回。"""
        cfg = self._settings
        rid = request_id or uuid.uuid4().hex[:12]
        started = time.perf_counter()

        # --- 入口校验（不消耗配额）-------------------------------------------
        validation_error = self._precheck(user_prompt, system_prompt, model)
        if validation_error is not None:
            return AIResult.fail(
                error_code="ai_invalid_request",
                error_message=validation_error,
                provider=self._provider.name,
                model=model or cfg.ai_model,
                request_id=rid,
                latency_ms=self._elapsed_ms(started),
            )

        chosen_model = (model or cfg.ai_model).strip()
        json_mode = self._decide_json_mode()
        schema_json = schema.model_json_schema()

        request = AIRequest(
            system_prompt=self._compose_system(system_prompt, schema, schema_json),
            user_prompt=user_prompt.strip(),
            response_schema=schema_json,
            model=chosen_model,
            temperature=cfg.ai_temperature if temperature is None else temperature,
            timeout=cfg.ai_timeout,
            max_output_tokens=max_output_tokens or cfg.ai_max_output_tokens,
            json_mode=json_mode,
            metadata={"request_id": rid, **(metadata or {})},
        )

        # --- 重试循环 --------------------------------------------------------
        max_retries = max(0, cfg.ai_max_retries)
        deadline = started + max(cfg.ai_total_timeout, cfg.ai_timeout)
        last_error: AIProviderError | None = None
        attempt = 0

        while attempt <= max_retries:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                # 预算耗尽：不再发新请求，直接把最后一次错误转成结果。
                last_error = last_error or AITimeoutError(
                    "total time budget exhausted before request",
                    provider=self._provider.name,
                    model=chosen_model,
                )
                break

            try:
                completion = await self._provider.complete(request)
            except AIProviderError as exc:
                last_error = exc
                if not self._should_retry(exc, attempt, max_retries):
                    break
                retry_after = exc.retry_after if isinstance(exc, AIRateLimitError) else None
                delay = _backoff_seconds(attempt, retry_after=retry_after)
                # 退避本身也不能突破总预算：截断到剩余时间的 80%，留出一次请求的余地。
                delay = min(delay, max(0.0, remaining * 0.8))
                logger.warning(
                    "ai retry %d/%d after %s in %.2fs request_id=%s",
                    attempt + 1,
                    max_retries,
                    exc.code,
                    delay,
                    rid,
                )
                await self._sleep(delay)
                attempt += 1
                continue

            # --- 成功拿到文本：走解析与校验 ----------------------------------
            try:
                if completion.refused:
                    raise AIRefusalError(
                        "model refused to answer",
                        provider=completion.provider,
                        model=completion.model,
                    )
                content = self._engine.parse(completion.text, schema)
            except AIProviderError as exc:
                last_error = exc
                # 解析/校验失败一律不重试（retryable=False），直接出结果。
                self._log_result(rid, completion.provider, completion.model, started, exc, attempt)
                return self._failure_result(
                    exc,
                    provider=completion.provider,
                    model=completion.model,
                    latency_ms=self._elapsed_ms(started),
                    retry_count=attempt,
                    json_mode=json_mode,
                    request_id=rid,
                    input_tokens=completion.input_tokens,
                    output_tokens=completion.output_tokens,
                )

            latency = self._elapsed_ms(started)
            logger.info(
                "ai ok provider=%s model=%s latency=%dms retry=%d in=%s out=%s request_id=%s",
                completion.provider,
                completion.model,
                latency,
                attempt,
                completion.input_tokens,
                completion.output_tokens,
                rid,
            )
            return AIResult.ok(
                content,
                model=completion.model,
                provider=completion.provider,
                latency_ms=latency,
                input_tokens=completion.input_tokens,
                output_tokens=completion.output_tokens,
                retry_count=attempt,
                json_mode=json_mode,
                request_id=rid,
            )

        # --- 重试耗尽 / 遇到不可重试错误 --------------------------------------
        assert last_error is not None  # 循环只在这种情况下退出
        self._log_result(rid, self._provider.name, chosen_model, started, last_error, attempt)
        return self._failure_result(
            last_error,
            provider=self._provider.name,
            model=chosen_model,
            latency_ms=self._elapsed_ms(started),
            retry_count=attempt,
            json_mode=json_mode,
            request_id=rid,
        )

    # ---------------------------------------------------------------- 内部

    def _precheck(self, user_prompt: str, system_prompt: str, model: str | None) -> str | None:
        """返回错误消息（None 表示通过）。不含任何外呼。"""
        if not (user_prompt or "").strip():
            return "user_prompt must not be empty"
        if len(user_prompt) > MAX_PROMPT_CHARS:
            return f"user_prompt exceeds {MAX_PROMPT_CHARS} characters"
        if len(system_prompt or "") > MAX_SYSTEM_PROMPT_CHARS:
            return f"system_prompt exceeds {MAX_SYSTEM_PROMPT_CHARS} characters"
        if model:
            allowed = self._settings.ai_allowed_model_list()
            # 白名单为空时视为「不限制」（只配了 AI_MODEL 的场景），
            # 非空时必须精确匹配，避免客户端用任意 model 名探测厂商。
            if allowed and model not in allowed:
                return f"model not allowed: {model}"
        return None

    def _decide_json_mode(self) -> str:
        """把配置里的 auto 收敛成具体值，并尊重 provider 的能力声明。

        auto 的语义是「能原生就原生」：provider 声明 supports_json_mode=False（如
        Mock、部分开源模型）时退回 prompt，避免每次都靠 400 探测。
        """
        configured = self._settings.ai_json_mode
        if configured == "prompt":
            return "prompt"
        if configured == "native":
            return "native" if self._provider.supports_json_mode else "prompt"
        # auto
        return "native" if self._provider.supports_json_mode else "prompt"

    def _compose_system(
        self, system_prompt: str, schema: type[BaseModel], schema_json: dict[str, Any]
    ) -> str:
        """组装 system prompt：业务指令 + 结构约束 + 硬规则。

        把 Schema 的 JSON 原文贴进提示词，而不是用人话描述字段——模型对 JSON
        Schema 的遵循度明显高于自然语言描述，也避免"描述与代码不一致"。
        """
        import json as _json

        parts: list[str] = []
        if system_prompt.strip():
            parts.append(system_prompt.strip())

        parts.append(
            "You must respond with a single JSON object that validates against this "
            f"JSON Schema (name: {schema.__name__}). Do not wrap it in prose.\n"
            f"{_json.dumps(schema_json, ensure_ascii=False)}"
        )
        parts.append(
            "Rules: output JSON only, no markdown fences, no explanations; "
            "use exactly the property names from the schema; "
            "never invent fields that are not in the schema."
        )
        return "\n\n".join(parts)

    def _should_retry(self, exc: AIProviderError, attempt: int, max_retries: int) -> bool:
        """只有可重试且还有次数才重试。"""
        if attempt >= max_retries:
            return False
        if not exc.retryable:
            return False
        # 超时/限流/5xx 都是瞬时问题，允许重试；其余即使标了 retryable 也保守处理。
        return isinstance(exc, (AIRateLimitError, AITimeoutError)) or exc.retryable

    def _failure_result(
        self,
        exc: AIProviderError,
        *,
        provider: str,
        model: str,
        latency_ms: int,
        retry_count: int,
        json_mode: str,
        request_id: str,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> AIResult[TModel]:
        details = getattr(exc, "issues", None)
        return AIResult.fail(
            error_code=exc.code,
            error_message=exc.message,
            model=model,
            provider=provider,
            latency_ms=latency_ms,
            retry_count=retry_count,
            json_mode=json_mode,
            request_id=request_id,
            error_details=details,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return int((time.perf_counter() - started) * 1000)

    @staticmethod
    def _log_result(
        request_id: str,
        provider: str,
        model: str,
        started: float,
        exc: AIProviderError,
        retry_count: int,
    ) -> None:
        """失败日志：只记 code 与短消息，绝不记 Prompt 或响应正文。"""
        logger.warning(
            "ai failed provider=%s model=%s latency=%dms retry=%d code=%s msg=%s request_id=%s",
            provider,
            model,
            int((time.perf_counter() - started) * 1000),
            retry_count,
            exc.code,
            exc.message[:160],
            request_id,
        )

    async def aclose(self) -> None:
        await self._provider.aclose()


__all__ = ["MAX_PROMPT_CHARS", "MAX_SYSTEM_PROMPT_CHARS", "AIService"]
