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


async def http_exception_handler(
    _request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """任意 HTTPException 统一 handler；detail 可能是 dict（ErrorPayload）或字符串。

    必须沿用 exc.status_code，而不是硬编码 404：本应用还有 405（方法不允许）
    等路径，把状态码一律改写成 404 会让前端的分支判断彻底失效。
    """
    detail = exc.detail
    if isinstance(detail, dict) and "message" in detail:
        message = str(detail["message"])
    else:
        message = str(detail)
    response = _error_response(exc.status_code, message)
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
