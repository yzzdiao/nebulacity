"""城市端点：Controller 只做参数接收、调用 Service 和包装响应。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.v1.deps import get_city_service, get_world_service
from app.api.v1.params import IdentifierPath
from app.schemas.city import CitySchema
from app.schemas.common import ApiResponse, ErrorPayload
from app.schemas.world import WorldDataSchema
from app.services import CityService, NotFoundError, WorldService

router = APIRouter(prefix="/cities", tags=["cities"])

# 404 的 detail 结构必须与 core/errors.py 的 handler 保持一致，
# 否则前端 client.ts 对同一状态的解析路径会分叉成两套。
_ERROR_RESPONSES = {
    404: {"model": ErrorPayload},
    422: {"model": ErrorPayload},
}


@router.get(
    "",
    response_model=ApiResponse[list[CitySchema]],
    summary="城市列表",
)
def list_cities(service: CityService = Depends(get_city_service)) -> ApiResponse[list[CitySchema]]:
    return ApiResponse(data=service.list_cities())


@router.get(
    "/{city_id}/world",
    response_model=ApiResponse[WorldDataSchema],
    summary="世界聚合快照（城市 + 建筑 + 知识 + 关系）",
    responses=_ERROR_RESPONSES,
)
def get_world(
    city_id: IdentifierPath, service: WorldService = Depends(get_world_service)
) -> ApiResponse[WorldDataSchema]:
    """一次调用拿齐可探索世界，避免前端首屏发 N 个请求。

    注册在 /{city_id} 之前并不是必须的（段数不同不会被吞），但保持
    「更具体的路径在前」能让 OpenAPI 文档顺序更符合阅读直觉。
    """
    try:
        return ApiResponse(data=service.get_world(city_id))
    except NotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ErrorPayload(code=404, message=str(exc)).model_dump(),
        ) from exc


@router.get(
    "/{city_id}",
    response_model=ApiResponse[CitySchema],
    summary="城市详情",
    responses=_ERROR_RESPONSES,
)
def get_city(
    city_id: IdentifierPath, service: CityService = Depends(get_city_service)
) -> ApiResponse[CitySchema]:
    try:
        return ApiResponse(data=service.get_city(city_id))
    except NotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ErrorPayload(code=404, message=str(exc)).model_dump(),
        ) from exc
