"""NEBULA CITY FastAPI 应用入口（M3.1B 后端工程）。

职责边界：
- 这里只装配应用、CORS、日志/请求中间件、统一异常处理与 v1 路由；
- 业务逻辑在 services/，数据访问在 repositories/，HTTP 契约在 schemas/；
- 本阶段没有 Agent / RAG / 数据库写入，数据全部来自只读 Mock。

装配顺序有讲究：中间件按「先注册后执行」的栈序生效，请求日志要在
异常处理之前落在栈里，这样 500 也能被记到 method/path/状态与耗时。
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import router as v1_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import RequestLogMiddleware, configure_logging
from app.schemas.common import RootResponse

settings = get_settings()
configure_logging()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "NEBULA CITY 后端工程：M3.1B 使用只读 Mock Repository 提供九个只读端点，"
        "OpenAPI 文档可直接在 /docs 查看。"
    ),
)

# 开发环境只放行本地前端；配置可经 .env 覆盖，避免前端直连数据库。
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=True,
    allow_methods=["GET", "OPTIONS"],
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
