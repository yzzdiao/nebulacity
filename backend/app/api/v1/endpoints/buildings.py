"""建筑端点：Controller 不写查询逻辑，仅翻译业务异常。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.v1.deps import get_building_service, get_world_service
from app.schemas.building import BuildingSpecSchema
from app.schemas.common import ApiResponse, ErrorPayload
from app.schemas.knowledge import KnowledgeNodeSchema
from app.services import BuildingService, NotFoundError, WorldService

router = APIRouter(prefix="/buildings", tags=["buildings"])


@router.get(
    "/{building_id}/knowledge",
    response_model=ApiResponse[list[KnowledgeNodeSchema]],
    summary="建筑承载的知识节点",
    responses={404: {"model": ErrorPayload}},
)
def list_building_knowledge(
    building_id: str,
    service: WorldService = Depends(get_world_service),
) -> ApiResponse[list[KnowledgeNodeSchema]]:
    """建筑 -> 知识 的一跳跳转，供「点击楼体弹出知识点清单」使用。

    与 /knowledge/{id} 的区别：这里只认 building 的 knowledgeNodeIds 声明，
    返回顺序就是作者编排的顺序，不做二次排序——顺序本身携带语义。
    """
    try:
        return ApiResponse(data=service.get_building_knowledge(building_id))
    except NotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ErrorPayload(code=404, message=str(exc)).model_dump(),
        ) from exc


@router.get(
    "/{building_id}",
    response_model=ApiResponse[BuildingSpecSchema],
    summary="建筑详情",
    responses={404: {"model": ErrorPayload}},
)
def get_building(
    building_id: str,
    service: BuildingService = Depends(get_building_service),
) -> ApiResponse[BuildingSpecSchema]:
    try:
        return ApiResponse(data=service.get_building(building_id))
    except NotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ErrorPayload(code=404, message=str(exc)).model_dump(),
        ) from exc
