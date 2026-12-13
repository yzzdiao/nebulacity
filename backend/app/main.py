"""NEBULA CITY FastAPI 应用入口。

职责边界：
- 这里只装配应用、CORS、日志/请求中间件、统一异常处理与 v1 路由；
- 业务逻辑在 services/，数据访问在 repositories/，HTTP 契约在 schemas/，
  AI 能力在 ai/（Provider 抽象 + 结构化输出引擎 + AIService）；
- M3.x 提供九个只读城市端点，M4.1 增加仅开发环境的 AI Playground。

装配顺序有讲究：中间件按「先注册后执行」的栈序生效，请求日志要在
异常处理之前落在栈里，这样 500 也能被记到 method/path/状态与耗时。

lifespan 负责两件事：
1. 启动时做一次采集任务恢复（M4.5.2 §4）：把上个进程遗留的 `running` 任务收成
   `failed` 并给出可重试原因，`pending` 保持可重调度但不自动重跑 —— 重启瞬间
   批量重跑会把外呼配额一次打光，而用户可能根本没在看结果。
2. 关闭时释放 AI Provider 的 httpx 连接池；不关闭会在 uvicorn reload 时累积
   文件句柄（Windows 上尤其明显，会报 WinError 10048 或句柄泄漏）。
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.deps_acquisition import recover_jobs
from app.api.v1.deps_ai import close_ai_service
from app.api.v1.router import router as v1_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import RequestLogMiddleware, configure_logging
from app.schemas.common import RootResponse

settings = get_settings()
configure_logging()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """启动/关闭钩子：启动做任务恢复，关闭释放 AI 连接池。"""
    recover_jobs()
    yield
    await close_ai_service()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "NEBULA CITY 后端工程：九个只读城市端点（Mock 或 PostgreSQL），"
        "外加仅开发环境可用的 AI Playground（M4.1）。OpenAPI 见 /docs。"
    ),
    lifespan=lifespan,
)

# 开发环境只放行本地前端；配置可经 .env 覆盖，避免前端直连数据库。
# M4.1 起放行 POST：Playground 需要写请求体（此前只有只读 GET）。
# M5.5 起放行 PATCH（线索修订）；M5.6 全部写端点用 POST，无需 DELETE/PUT。
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["*"],
)

# 请求日志放在 CORS 之内层（后注册 = 更靠内），保证预检请求不刷屏业务日志。
app.add_middleware(RequestLogMiddleware)

# 统一错误处理：HTTPException / RequestValidationError / 未捕获异常三条路径
# 产出同构的 {"detail": {"code", "message"}}，前端只需一套解析。
register_error_handlers(app)

app.include_router(v1_router)


@app.get("/", include_in_schema=False, response_model=RootResponse)
def root() -> RootResponse:
    """根路径给一个人可读的提示，正式接口统一在 /api/v1。"""
    return RootResponse(
        message="NEBULA CITY API", docs="/docs", api=settings.api_prefix
    )