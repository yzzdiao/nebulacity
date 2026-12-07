"""世界生成端点（M5.1 §9）。

七端点，全部在 `/worlds` 下，与 M3.3 的 `/cities` 平行（`cities` 是静态演示城市，
`worlds` 是生成世界，两者不是同一层）：

  POST   /worlds                                 生成蓝图（幂等：同配置同世界）
  GET    /worlds                                 列出当前 owner 的世界
  GET    /worlds/{world_id}                      世界摘要
  GET    /worlds/{world_id}/blueprints           版本列表（§7「查看历史世界版本」）
  GET    /worlds/{world_id}/blueprints/{version} 单版本完整蓝图
  GET    /worlds/{world_id}/objects              对象索引（含 removedInVersion）
  GET    /worlds/{world_id}/verify               可验证性自检（checksum/引用完整性）
  POST   /worlds/{world_id}/sync                 图谱前进后标 stale（不自动重建）

错误语义与 M4.4 对齐：404 不存在或跨 owner（不区分，不泄漏存在性），409 状态不允许，
422 蓝图校验失败（带 issues），500 兜底。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from app.api.v1.deps_world import WorldOwnerDep, WorldServiceDep
from app.core.errors import error_payload
from app.schemas.common import ApiResponse
from app.world.exceptions import (
    WorldNotFoundError,
    WorldOwnershipError,
    WorldStateError,
    WorldValidationError,
    WorldVersionConflictError,
)
from app.world.schemas import (
    BlueprintDetail,
    BlueprintSummary,
    GenerateBlueprintRequest,
    GenerateBlueprintResponse,
    WorldObjectSummary,
    WorldSummary,
)

router = APIRouter(prefix="/worlds", tags=["world"])

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", None) or 422


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, WorldNotFoundError):
        return HTTPException(status_code=404, detail=error_payload(404, str(exc)))
    if isinstance(exc, WorldOwnershipError):
        return HTTPException(status_code=403, detail=error_payload(403, str(exc)))
    if isinstance(exc, WorldVersionConflictError):
        return HTTPException(status_code=409, detail=error_payload(409, str(exc)))
    if isinstance(exc, WorldStateError):
        payload = error_payload(409, exc.message)
        payload.update(exc.details)
        return HTTPException(status_code=409, detail=payload)
    if isinstance(exc, WorldValidationError):
        payload = error_payload(_HTTP_422, str(exc))
        payload["issues"] = exc.issues
        return HTTPException(status_code=_HTTP_422, detail=payload)
    return HTTPException(
        status_code=500, detail=error_payload(500, "world generation failed")
    )


@router.post("", response_model=ApiResponse[GenerateBlueprintResponse])
def generate_blueprint(
    body: GenerateBlueprintRequest,
    owner: WorldOwnerDep,
    service: WorldServiceDep,
) -> ApiResponse[GenerateBlueprintResponse]:
    try:
        return ApiResponse(data=service.generate(owner=owner, request=body))
    except Exception as exc:
        raise _translate(exc) from exc


@router.get("", response_model=ApiResponse[list[WorldSummary]])
def list_worlds(
    owner: WorldOwnerDep,
    service: WorldServiceDep,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[list[WorldSummary]]:
    return ApiResponse(data=service.list_worlds(owner=owner, limit=limit, offset=offset))


@router.get("/{world_id}", response_model=ApiResponse[WorldSummary])
def get_world(
    world_id: str, owner: WorldOwnerDep, service: WorldServiceDep
) -> ApiResponse[WorldSummary]:
    try:
        return ApiResponse(data=service.get_world(world_id, owner=owner))
    except Exception as exc:
        raise _translate(exc) from exc


# 固定子路径先注册，避免被 /{world_id} 之后的动态段抢占。
@router.get("/{world_id}/blueprints", response_model=ApiResponse[list[BlueprintSummary]])
def list_blueprints(
    world_id: str,
    owner: WorldOwnerDep,
    service: WorldServiceDep,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[list[BlueprintSummary]]:
    try:
        return ApiResponse(
            data=service.list_blueprints(world_id, owner=owner, limit=limit, offset=offset)
        )
    except Exception as exc:
        raise _translate(exc) from exc


@router.get("/{world_id}/blueprints/{version}", response_model=ApiResponse[BlueprintDetail])
def get_blueprint(
    world_id: str, version: int, owner: WorldOwnerDep, service: WorldServiceDep
) -> ApiResponse[BlueprintDetail]:
    try:
        return ApiResponse(data=service.get_blueprint(world_id, owner=owner, version=version))
    except Exception as exc:
        raise _translate(exc) from exc


@router.get("/{world_id}/objects", response_model=ApiResponse[list[WorldObjectSummary]])
def list_objects(
    world_id: str, owner: WorldOwnerDep, service: WorldServiceDep
) -> ApiResponse[list[WorldObjectSummary]]:
    try:
        return ApiResponse(data=service.get_objects(world_id, owner=owner))
    except Exception as exc:
        raise _translate(exc) from exc


@router.get("/{world_id}/verify", response_model=ApiResponse[dict])
def verify_world(
    world_id: str,
    owner: WorldOwnerDep,
    service: WorldServiceDep,
    version: int | None = Query(default=None, ge=1),
) -> ApiResponse[dict]:
    try:
        return ApiResponse(data=service.verify(world_id, owner=owner, version=version))
    except Exception as exc:
        raise _translate(exc) from exc


@router.post("/{world_id}/sync", response_model=ApiResponse[dict])
def sync_world(
    world_id: str, owner: WorldOwnerDep, service: WorldServiceDep
) -> ApiResponse[dict]:
    try:
        return ApiResponse(data=service.sync_graph_state(world_id, owner=owner))
    except Exception as exc:
        raise _translate(exc) from exc
