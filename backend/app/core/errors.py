"""统一错误处理（M3.1B）：404 / 422 / 500 全部收敛为同一响应体。

响应契约：{"detail": {"code": int, "message": str}}
- 404：NotFoundError（Service 抛出）→ Controller 转成 HTTPException
- 422：RequestValidationError（FastAPI 参数校验）→ 本模块 handler
- 500：未捕获异常 → 本模块 handler，记录堆栈，body 不泄漏内部细节

为什么同时注册 FastAPI 的 HTTPException 和 Starlette 的：
Starlette 的 ExceptionMiddleware 是按「异常的 MRO 精确匹配」找 handler 的。
路由未命中时抛的是 StarletteHTTPException（父类），如果只注册了
fastapi.HTTPException（子类），这个父类实例匹配不到任何 key，会退回
Starlette 默认的 {"detail": "Not Found"} 字符串形式——同一个 404 出现
两种 body，前端解析就会分叉。两个都注册才真正统一。
"""
from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas.common import ErrorPayload

logger = logging.getLogger("nebulacity.errors")


def _error_response(status: int, message: str) -> JSONResponse:
    payload = ErrorPayload(code=status, message=message).model_dump()
    return JSONResponse(status_code=status, content={"detail": payload})


def error_payload(status: int, message: str) -> dict:
    """构造端点侧 `HTTPException.detail` 用的标准错误体。

    为什么暴露成函数：端点自己 raise HTTPException 时需要一个 dict，而 dict 的
    形状必须与 `_error_response` 完全一致，否则同一个 4xx 出现两种 body
    （这正是 M3.1B 修过的那类 bug）。让两边共用同一个构造函数，形状就只能有一个。
    返回的 dict 允许调用方追加字段（如 validationIssues），因为 `detail` 会被
    `http_exception_handler` 原样透传。
    """
    return ErrorPayload(code=status, message=message).model_dump()


async def http_exception_handler(
    _request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """任意 HTTPException 统一 handler；detail 可能是 dict（ErrorPayload）或字符串。

    必须沿用 exc.status_code，而不是硬编码 404：本应用还有 405（方法不允许）
    等路径，把状态码一律改写成 404 会让前端的分支判断彻底失效。
    """
    detail = exc.detail
    if isinstance(detail, dict) and "message" in detail:
        # 只认识 message 会把端点附加的 issues / currentStatus 全部丢掉：业务
        # 校验失败时前端拿不到「哪几条坏」，只能显示一句笼统的 422。因此原样
        # 保留 dict 的其余键，只把 code 校正成真实状态码（端点与框架可能不一致）。
        payload = dict(detail)
        payload["code"] = exc.status_code
        response = JSONResponse(status_code=exc.status_code, content={"detail": payload})
    else:
        response = _error_response(exc.status_code, str(detail))
    for key, value in (exc.headers or {}).items():
        response.headers[key] = value
    return response


async def validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 参数校验失败：返回首个错误的字段路径 + 原因，便于前端定位。"""
    errors = exc.errors()
    if errors:
        loc = ".".join(str(p) for p in errors[0].get("loc", ()) if p != "body")
        reason = errors[0].get("msg", "invalid parameter")
        message = f"422 validation error: {loc or 'body'} — {reason}"
    else:
        message = "422 validation error"
    return _error_response(422, message)


async def internal_handler(_request: Request, exc: Exception) -> JSONResponse:
    """500 兜底：服务端记完整堆栈，客户端只拿到脱敏提示。"""
    logger.exception("Unhandled server error: %s", exc)
    return _error_response(500, "Internal server error")


def register_error_handlers(app: FastAPI) -> None:
    """在应用装配阶段一次性注册 handler。

    StarletteHTTPException 覆盖「路由未命中」等框架级路径；
    fastapi.HTTPException 覆盖业务端点主动 raise 的路径。两者都指向
    同一个实现，因此无论从哪条路进来，body 结构都完全一致。
    """
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_handler)
    app.add_exception_handler(Exception, internal_handler)
