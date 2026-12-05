"""城区端点：独立的 /districts/{district_id} 资源，不复用 /cities 的路径。

为什么要单开前缀而不是挂在城市下：城区的 id（agent-architecture 等）在
整个世界范围内唯一，前端做 Deep Link 时不必知道它属于哪个城市。代价是
Repository 必须能直接按 district_id 查，M3.1 已支持。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.v1.deps import get_city_service
from app.api.v1.params import IdentifierPath
from app.schemas.city import DistrictBundleSchema
from app.schemas.common import ApiResponse, ErrorPayload
from app.services import CityService, NotFoundError

router = APIRouter(prefix="/districts", tags=["districts"])


@router.get(
    "/{district_id}",
    response_model=ApiResponse[DistrictBundleSchema],
    summary="城区详情（元信息 + 建筑）",
    responses={404: {"model": ErrorPayload}, 422: {"model": ErrorPayload}},
)
def get_district(
    district_id: IdentifierPath,
    service: CityService = Depends(get_city_service),
) -> ApiResponse[DistrictBundleSchema]:
    try:
        return ApiResponse(data=service.get_district(district_id))
    except NotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ErrorPayload(code=404, message=str(exc)).model_dump(),
        ) from exc
