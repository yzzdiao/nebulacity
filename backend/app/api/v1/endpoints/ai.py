"""AI Playground 端点（M4.1）：唯一让客户端直接触达模型的接口。

三条硬边界，都在这一层或紧邻的依赖里落地：

1. **结构白名单**：`response_schema` 只能是 `SCHEMA_REGISTRY` 里的名字，
   客户端不能提交 JSON Schema 或类名，杜绝任意类型加载。
2. **模型白名单**：`model` 先在这里比对 `ai_allowed_model_list()`，AIService 里
   再复核一次——两道闸，因为配置可能被改而本层缓存不会。
3. **生产关闭**：`require_playground_enabled` 依赖返回 404，不暴露接口存在。

响应统一用 `AIResult[Any]`：成功失败同构，HTTP 永远 200（除非请求本身非法或
接口被关）。理由见 `app/ai/schemas/base.py` 顶部说明——模型"答坏了"不是 HTTP
错误，把它变成 500 会让前端无法区分"网络挂了"和"模型输出不合格"。
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, status

from app.ai.schemas.base import AIResult
from app.ai.schemas.common import SCHEMA_REGISTRY, resolve_schema
from app.ai.services.ai_service import AIService
from app.api.v1.deps_ai import get_ai_service, require_playground_enabled
from app.core.config import get_settings
from app.schemas.ai import PlaygroundRequest
from app.schemas.common import ApiResponse, ErrorPayload

router = APIRouter(prefix="/ai", tags=["ai"], dependencies=[Depends(require_playground_enabled)])

logger = logging.getLogger("nebulacity.api.ai")


@router.post(
    "/playground",
    response_model=ApiResponse[AIResult[Any]],
    summary="AI Playground：用白名单结构做一次结构化生成（仅开发环境）",
    responses={
        404: {"model": ErrorPayload},
        422: {"model": ErrorPayload},
    },
)
async def run_playground(
    payload: PlaygroundRequest = Body(...),
    service: AIService = Depends(get_ai_service),
) -> ApiResponse[AIResult[Any]]:
    """把一次 Prompt 送给模型，返回统一 AIResult。

    失败分两类，处理方式不同：
    - **调用前就能判定的**（Schema 名不存在、model 不在白名单）→ 400 / 422，
      因为请求本身有错，不该消耗配额。
    - **调用后才知道的**（模型超时、输出不合格）→ 200 + `success=false`，
      因为这是一次"有效请求的失败结果"，前端要拿 errorCode 做分支。
    """
    settings = get_settings()

    # --- 结构白名单 ---------------------------------------------------------
    try:
        schema = resolve_schema(payload.response_schema)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ErrorPayload(code=400, message=str(exc)).model_dump(),
        ) from exc

    # --- 模型白名单 ---------------------------------------------------------
    if payload.model:
        allowed = settings.ai_allowed_model_list()
        # 白名单为空表示「服务端没配任何可选模型」，此时客户端不能自选——
        # 否则任何人都能指定任意 model 名去探测厂商的可用模型。
        if payload.model not in allowed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ErrorPayload(
                    code=400,
                    message=f"model not allowed: {payload.model}",
                ).model_dump(),
            )

    result = await service.generate(
        schema=schema,
        user_prompt=payload.user_prompt,
        system_prompt=payload.system_prompt,
        model=payload.model,
        temperature=payload.temperature,
        max_output_tokens=payload.max_output_tokens,
        metadata={"source": "playground"},
    )
    return ApiResponse(data=result)


@router.get(
    "/playground/schemas",
    response_model=ApiResponse[dict[str, list[dict[str, Any]]]],
    summary="Playground 允许的结构白名单与字段摘要",
    responses={404: {"model": ErrorPayload}},
)
def list_playground_schemas() -> ApiResponse[dict[str, list[dict[str, Any]]]]:
    """列出可用结构，附最小字段摘要。

    只给字段名与是否必填，不给完整 JSON Schema：前端需要的是"提示用户填什么"，
    完整 Schema 只会让接口文档变长且泄露实现细节。
    """
    catalog: dict[str, list[dict[str, Any]]] = {}
    for name, model in sorted(SCHEMA_REGISTRY.items()):
        catalog[name] = [
            {"name": field_name, "required": field_info.is_required()}
            for field_name, field_info in model.model_fields.items()
        ]
    return ApiResponse(data=catalog)


@router.get(
    "/config",
    response_model=ApiResponse[dict[str, Any]],
    summary="当前 AI 配置摘要（不含密钥）",
    responses={404: {"model": ErrorPayload}},
)
def get_ai_config_summary() -> ApiResponse[dict[str, Any]]:
    """给前端/运维看的配置快照。**密钥字段永不出现在这里**。

    只暴露「用什么 provider、什么 model、允不允许哪些 model、JSON 模式」，
    这些都是排查"为什么模型答得不对"所必需的，且不构成凭据泄漏。
    """
    settings = get_settings()
    return ApiResponse(
        data={
            "provider": settings.ai_provider,
            "model": settings.ai_model,
            "allowedModels": settings.ai_allowed_model_list(),
            "jsonMode": settings.ai_json_mode,
            "maxRetries": settings.ai_max_retries,
            "timeout": settings.ai_timeout,
            "playgroundEnabled": settings.playground_enabled,
            "schemas": sorted(SCHEMA_REGISTRY),
        }
    )


__all__ = ["router"]
