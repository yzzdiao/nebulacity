"""健康检查端点：不依赖任何 Repository，用于探活与配置可见性。"""
from __future__ import annotations

from fastapi import APIRouter

from app.core.config import get_settings
from app.schemas.city import HealthSchema
from app.schemas.common import ApiResponse

router = APIRouter(tags=["system"])


@router.get(
    "/health",
    response_model=ApiResponse[HealthSchema],
    summary="服务健康检查",
)
def health() -> ApiResponse[HealthSchema]:
    settings = get_settings()
    return ApiResponse(
        data=HealthSchema(
            status="ok",
            app_name=settings.app_name,
            version=settings.app_version,
            environment=settings.environment,
        )
    )
