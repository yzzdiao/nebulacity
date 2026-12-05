"""日志基础设施（M3.1B）：统一格式 + 请求级日志 + 请求 ID。

设计边界：
- 只配置标准库 logging，不引入 structlog / loguru 等额外依赖；
- 请求日志放在中间件里，输出 method / path / status / 耗时 / request-id；
- request-id 由客户端 X-Request-ID 透传，缺省时本地生成，便于前后端对账。
"""
from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

LOG_FORMAT = "%(asctime)s %(levelname)-7s [%(name)s] %(message)s"
access_logger = logging.getLogger("nebulacity.access")


def configure_logging(level: int = logging.INFO) -> None:
    """幂等配置：只在 root 还没有 handler 时挂载，避免测试重复初始化。"""
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(handler)
    root.setLevel(level)
    # uvicorn 自带 access 日志会与本中间件重复，这里只保留业务侧记录。
    logging.getLogger("uvicorn.access").disabled = True


class RequestLogMiddleware(BaseHTTPMiddleware):
    """记录每个请求的耗时与状态，异常交给统一错误处理器，不在此吞掉。"""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            elapsed_ms = (time.perf_counter() - started) * 1000
            access_logger.exception(
                "%s %s -> 500 (%.1f ms) rid=%s",
                request.method,
                request.url.path,
                elapsed_ms,
                request_id,
            )
            raise
        elapsed_ms = (time.perf_counter() - started) * 1000
        response.headers["X-Request-ID"] = request_id
        access_logger.info(
            "%s %s -> %d (%.1f ms) rid=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            request_id,
        )
        return response
