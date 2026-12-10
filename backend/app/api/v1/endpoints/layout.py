"""程序化布局端点（M5.3 §四）。

九条路由，全部在 `/layouts` 下：

  POST   /layouts                        从 M5.2 草稿生成空间布局
  GET    /layouts                        列出当前 owner 的布局
  GET    /layouts/{layout_id}            完整布局（含碰撞/质量/校验）
  GET    /layouts/{layout_id}/quality    质量报告八项指标
  GET    /layouts/{layout_id}/verify     一致性自检（checksum + 校验项）
  GET    /layouts/{layout_id}/status     轻量状态（含 stale 判断）
  GET    /layouts/{layout_id}/versions   历史版本列表
  POST   /layouts/{layout_id}/regenerate 用新配置强制重生成
  PATCH  /layouts/{layout_id}            局部更新（换配置，稳定 ID 保留未变对象）

**Controller 只有三件事**：接 DTO → 调 Service → 翻异常。几何算法、事务、幂等、
owner 隔离全在各自的层里。这里不写 if 判断业务状态。

**错误翻译在 `_translate`**：领域异常自带 `status_code`/`code`，结构化信息
（issues）按类补齐。跨 owner 表现为 404，不泄漏「存在但不是你的」。
"""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Query, status

from app.api.v1.deps_layout import LayoutOwnerDep, LayoutServiceDep
from app.core.errors import error_payload
from app.layout.dto import (
    GenerateLayoutRequest,
    GenerateLayoutResponse,
    LayoutDetail,
    LayoutStatusResponse,
    LayoutSummary,
    LayoutVerifyResponse,
)
from app.layout.exceptions import LayoutError, LayoutValidationError
from app.schemas.common import ApiResponse
from app.world_planning.exceptions import PlanningError

router = APIRouter(prefix="/layouts", tags=["layout"])

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", None) or 422


def _translate(exc: Exception) -> HTTPException:
    # 布局层的上游是 M5.2 规划层：`planning_store.get()` 找不到草稿时抛的是
    # `PlanningNotFoundError`（M5.2 异常体系），不是 `LayoutError`。只认 LayoutError
    # 会让「草稿不存在」变成 500 —— 实测 p10 的 `POST /layouts` 返回
    # `{"code":500,"message":"layout generation failed"}` 而期望 404。
    if isinstance(exc, LayoutError):
        payload = error_payload(exc.status_code, exc.message)
        payload["code"] = exc.status_code
        payload["errorCode"] = exc.code
        if isinstance(exc, LayoutValidationError) and exc.issues:
            payload["issues"] = exc.issues
        elif exc.details:
            payload.update(exc.details)
        return HTTPException(status_code=exc.status_code, detail=payload)
    if isinstance(exc, PlanningError):
        payload = error_payload(exc.status_code, exc.message)
        payload["code"] = exc.status_code
        payload["errorCode"] = exc.code
        if exc.details:
            payload.update(exc.details)
        return HTTPException(status_code=exc.status_code, detail=payload)
    return HTTPException(
        status_code=500, detail=error_payload(500, "layout generation failed")
    )


# ------------------------------------------------------------------ 生成
@router.post(
    "",
    response_model=ApiResponse[GenerateLayoutResponse],
    summary="从 M5.2 规划草稿生成确定性空间布局",
    responses={
        200: {"description": "生成完成，布局落库（同指纹复用时 stored=false）"},
        404: {"description": "草稿或基线布局不存在（跨 owner 同样 404）"},
        409: {"description": "草稿尚无可布局内容 / 状态非法"},
        422: {"description": "布局校验失败（带 issues）"},
    },
)
def generate_layout(
    owner: LayoutOwnerDep,
    service: LayoutServiceDep,
    body: GenerateLayoutRequest = Body(...),
) -> ApiResponse[GenerateLayoutResponse]:
    try:
        outcome = service.generate(owner=owner, request=body)
    except Exception as exc:  # noqa: BLE001 - 唯一翻译点
        raise _translate(exc) from exc
    return ApiResponse(data=outcome)


# ------------------------------------------------------------------ 列表 / 详情
@router.get(
    "",
    response_model=ApiResponse[list[LayoutSummary]],
    summary="列出当前 owner 的空间布局（新的在前）",
)
def list_layouts(
    owner: LayoutOwnerDep,
    service: LayoutServiceDep,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[list[LayoutSummary]]:
    try:
        rows = service.list_layouts(owner=owner, limit=limit, offset=offset)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=rows)


@router.get(
    "/{layout_id}",
    response_model=ApiResponse[LayoutDetail],
    summary="布局详情（几何 + 碰撞报告 + 质量报告 + 校验）",
    responses={404: {"description": "布局不存在或属于其他 owner"}},
)
def get_layout(
    layout_id: str,
    owner: LayoutOwnerDep,
    service: LayoutServiceDep,
) -> ApiResponse[LayoutDetail]:
    try:
        detail = service.get(layout_id, owner=owner)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=detail)


# ------------------------------------------------------------------ 质量 / 校验 / 状态
@router.get(
    "/{layout_id}/quality",
    response_model=ApiResponse[dict],
    summary="质量报告八项指标",
)
def get_quality(
    layout_id: str,
    owner: LayoutOwnerDep,
    service: LayoutServiceDep,
) -> ApiResponse[dict]:
    try:
        report = service.get_quality(layout_id, owner=owner)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=report)


@router.get(
    "/{layout_id}/verify",
    response_model=ApiResponse[LayoutVerifyResponse],
    summary="一致性自检（checksum 复算 + 校验项）",
)
def verify_layout(
    layout_id: str,
    owner: LayoutOwnerDep,
    service: LayoutServiceDep,
) -> ApiResponse[LayoutVerifyResponse]:
    try:
        report = service.verify(layout_id, owner=owner)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=report)


@router.get(
    "/{layout_id}/status",
    response_model=ApiResponse[LayoutStatusResponse],
    summary="轻量状态（含图谱版本 stale 判断）",
)
def layout_status(
    layout_id: str,
    owner: LayoutOwnerDep,
    service: LayoutServiceDep,
) -> ApiResponse[LayoutStatusResponse]:
    try:
        report = service.status(layout_id, owner=owner)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=report)


@router.get(
    "/{layout_id}/versions",
    response_model=ApiResponse[list[dict]],
    summary="布局历史版本列表",
)
def layout_versions(
    layout_id: str,
    owner: LayoutOwnerDep,
    service: LayoutServiceDep,
) -> ApiResponse[list[dict]]:
    try:
        rows = service.versions(layout_id, owner=owner)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=rows)


# ------------------------------------------------------------------ 重生成 / 局部更新
@router.post(
    "/{layout_id}/regenerate",
    response_model=ApiResponse[GenerateLayoutResponse],
    summary="用新配置强制重生成（忽略同指纹复用，稳定 ID 保留未变对象）",
)
def regenerate_layout(
    layout_id: str,
    owner: LayoutOwnerDep,
    service: LayoutServiceDep,
    body: GenerateLayoutRequest = Body(...),
) -> ApiResponse[GenerateLayoutResponse]:
    try:
        # layout_id 存在性由 service.generate 里的 previous_layout_id 加载保证。
        outcome = service.generate(
            owner=owner,
            request=body.model_copy(
                update={
                    "previous_layout_id": layout_id,
                    "regenerate": True,
                }
            ),
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=outcome)


@router.patch(
    "/{layout_id}",
    response_model=ApiResponse[GenerateLayoutResponse],
    summary="局部更新（换配置重算，未变对象保持稳定 ID 与坐标）",
)
def partial_update_layout(
    layout_id: str,
    owner: LayoutOwnerDep,
    service: LayoutServiceDep,
    body: GenerateLayoutRequest = Body(...),
) -> ApiResponse[GenerateLayoutResponse]:
    try:
        outcome = service.partial_update(
            layout_id, owner=owner, config=body.config
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=outcome)


__all__ = ["router"]
