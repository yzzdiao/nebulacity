"""知识计划端点（M4.2 §5 / §6）。

端点按生命周期排序：

    POST   /knowledge-plans/generate            生成草稿（五阶段编排）
    GET    /knowledge-plans                      列出我的草稿
    GET    /knowledge-plans/{draft_id}           草稿详情
    PATCH  /knowledge-plans/{draft_id}           修改草稿（标题/描述/结构）
    POST   /knowledge-plans/{draft_id}/confirm   确认（可选 materialize 落库）
    POST   /knowledge-plans/{draft_id}/reject    放弃（终态）
    GET    /knowledge-plans/{draft_id}/versions  版本记录
    GET    /knowledge-plans/{draft_id}/order     依赖拓扑顺序

owner 来自 `X-Plan-Owner` 头（见 `deps_plan.py`）：本阶段没有认证体系，owner 是
**隔离维度占位**，不冒充已完成真实认证。JWT 落地时只替换那一个依赖。

失败语义（与 `exceptions.py` 的表一致，六个端点必须完全统一）：
- 模型 / 超时 / 解析失败 → 200，`success=false` + `status=failed` + `errorCode`
- 业务校验失败          → 422，detail 里带全量 `issues`
- 草稿不存在或不属于我   → 404（不区分，防 ID 枚举）
- 状态机不允许          → 409，detail 里带 `currentStatus`
- 落库通道未接线        → 501（能力未实现，不是用户操作错误）
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, status

from app.api.v1.deps_plan import PlanOwnerDep, PlanServiceDep
from app.core.errors import error_payload
from app.knowledge_plans.exceptions import (
    PlanMaterializationUnavailable,
    PlanNotFoundError,
    PlanStateError,
    PlanValidationError,
)
from app.knowledge_plans.schemas import (
    ConfirmPlanRequest,
    ConfirmPlanResponse,
    GeneratePlanRequest,
    GeneratePlanResponse,
    PlanDetailResponse,
    PlanSummary,
    PlanVersionSummary,
    UpdatePlanRequest,
)
from app.schemas.common import ApiResponse, ErrorPayload

router = APIRouter(prefix="/knowledge-plans", tags=["knowledge-plans"])

_DOMAIN_ERRORS = (PlanNotFoundError, PlanStateError, PlanValidationError)

# 422 常量在较新 Starlette 里改名（..._ENTITY → ..._CONTENT）。旧名仍可用但会
# 触发弃用警告，新名在旧版本上不存在，因此二选一取到为止，再退回裸整数。
_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", None) or 422


# --------------------------------------------------------------- 错误翻译


def _translate(exc: Exception) -> HTTPException:
    """把领域异常翻成 HTTPException。

    集中在一个函数而不是每个端点各写一遍：六个端点的失败语义必须一致，分散写
    迟早出现「A 端点 404、B 端点 422」这种前端无法统一处理的分叉。
    """
    if isinstance(exc, PlanNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_payload(404, exc.message),
        )
    if isinstance(exc, PlanValidationError):
        payload = error_payload(422, exc.message)
        # 全量 issues 是用户改草稿的唯一依据，必须带出来。
        payload["issues"] = exc.issues
        return HTTPException(
            status_code=_HTTP_422,
            detail=payload,
        )
    if isinstance(exc, PlanStateError):
        payload = error_payload(409, exc.message)
        payload["currentStatus"] = exc.current_status
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=payload)
    if isinstance(exc, PlanMaterializationUnavailable):
        return HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=error_payload(501, exc.message),
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=error_payload(500, "knowledge plan operation failed"),
    )


def _detail_response(draft: Any) -> PlanDetailResponse:
    """把草稿转成详情响应。

    统一走这里而不是每个端点手拼：`plan is None` 时的错误语义只有一种
    （409，状态还没产出内容），散写会漏。
    """
    if draft.plan is None:
        raise _translate(
            PlanStateError(
                f"draft has no plan content yet (status={draft.status.value})",
                current_status=draft.status.value,
            )
        )
    return PlanDetailResponse(
        draft_id=draft.draft_id,
        status=draft.status,
        revision=draft.revision,
        plan=draft.plan,
        generation_metadata=draft.metadata,
        created_at=draft.created_at,
        updated_at=draft.updated_at,
        confirmed_at=draft.confirmed_at,
        owner=draft.owner,
    )


# ------------------------------------------------------------------ 生成


@router.post(
    "/generate",
    response_model=ApiResponse[GeneratePlanResponse],
    summary="根据学习目标生成知识计划草稿（五阶段编排）",
    responses={
        200: {"description": "生成成功，或模型侧失败（看 success / status）"},
        422: {"model": ErrorPayload, "description": "业务校验失败（detail 带 issues）"},
    },
)
async def generate_plan(
    service: PlanServiceDep,
    owner: PlanOwnerDep,
    payload: GeneratePlanRequest = Body(...),
) -> ApiResponse[GeneratePlanResponse]:
    """生成草稿。

    **这里不 try/except 包住生成**：`PlanService.generate()` 已把模型侧失败翻成
    `success=false` 的正常返回。再包一层只会把「合法请求的模型失败」变成 500，
    违反 §7「区分模型错误 / 解析错误 / 业务校验错误」。
    """
    outcome = await service.generate(payload, owner=owner)
    draft = outcome.draft
    return ApiResponse(
        data=GeneratePlanResponse(
            draft_id=draft.draft_id,
            status=draft.status,
            success=outcome.success,
            plan=draft.plan,
            generation_metadata=draft.metadata,
            validation_issues=outcome.issues,
            error_code=outcome.error_code,
            error_message=outcome.error_message,
            reused=outcome.reused,
        )
    )


# ------------------------------------------------------------------ 列表


@router.get(
    "",
    response_model=ApiResponse[list[PlanSummary]],
    summary="列出当前 owner 的知识计划草稿（新的在前）",
)
def list_plans(
    service: PlanServiceDep,
    owner: PlanOwnerDep,
    limit: int = Query(default=20, ge=1, le=100),
) -> ApiResponse[list[PlanSummary]]:
    drafts = service.list_drafts(owner=owner, limit=limit)
    return ApiResponse(
        data=[
            PlanSummary(
                draft_id=draft.draft_id,
                status=draft.status,
                # 生成中/失败的草稿没有 plan，用 goal 截断兜底，避免列表一片空白。
                title=draft.plan.title if draft.plan else draft.goal[:60],
                goal=draft.goal,
                revision=draft.revision,
                prompt_version=draft.metadata.prompt_version,
                node_count=len(draft.plan.nodes) if draft.plan else 0,
                domain_count=len(draft.plan.domains) if draft.plan else 0,
                total_estimated_hours=(
                    draft.plan.total_estimated_hours if draft.plan else 0.0
                ),
                created_at=draft.created_at,
                updated_at=draft.updated_at,
            )
            for draft in drafts
        ]
    )


# ------------------------------------------------------------------ 详情


@router.get(
    "/{draft_id}",
    response_model=ApiResponse[PlanDetailResponse],
    summary="草稿详情（完整计划 + 生成元数据）",
    responses={404: {"model": ErrorPayload}, 409: {"model": ErrorPayload}},
)
def get_plan_detail(
    service: PlanServiceDep,
    owner: PlanOwnerDep,
    draft_id: str,
) -> ApiResponse[PlanDetailResponse]:
    try:
        draft = service.get_detail(draft_id, owner=owner)
        return ApiResponse(data=_detail_response(draft))
    except _DOMAIN_ERRORS as exc:
        raise _translate(exc) from exc


# ------------------------------------------------------------------ 修改


@router.patch(
    "/{draft_id}",
    response_model=ApiResponse[PlanDetailResponse],
    summary="修改草稿（标题 / 描述 / 完整计划结构），修改后自动重校验",
    responses={
        404: {"model": ErrorPayload},
        409: {"model": ErrorPayload},
        422: {"model": ErrorPayload},
    },
)
def update_plan(
    service: PlanServiceDep,
    owner: PlanOwnerDep,
    draft_id: str,
    payload: UpdatePlanRequest = Body(...),
) -> ApiResponse[PlanDetailResponse]:
    try:
        draft = service.update(
            draft_id,
            owner=owner,
            title=payload.title,
            description=payload.description,
            plan=payload.plan,
        )
        return ApiResponse(data=_detail_response(draft))
    except _DOMAIN_ERRORS as exc:
        raise _translate(exc) from exc


# ------------------------------------------------------------------ 确认


@router.post(
    "/{draft_id}/confirm",
    response_model=ApiResponse[ConfirmPlanResponse],
    summary="确认草稿（draft → confirmed，可选 materialize 落正式知识体系）",
    responses={
        404: {"model": ErrorPayload},
        409: {"model": ErrorPayload},
        422: {"model": ErrorPayload},
        501: {"model": ErrorPayload},
    },
)
def confirm_plan(
    service: PlanServiceDep,
    owner: PlanOwnerDep,
    draft_id: str,
    payload: ConfirmPlanRequest | None = Body(default=None),
) -> ApiResponse[ConfirmPlanResponse]:
    # body 可选：不传等价于 materialize=false。用 `None` 默认值而不是
    # `ConfirmPlanRequest()`，避免在函数签名里留下一个模块导入期就构造好的实例。
    materialize = bool(payload.materialize) if payload is not None else False
    try:
        draft, materialized, node_count, relation_count, skipped = service.confirm(
            draft_id, owner=owner, materialize=materialize
        )
    except _DOMAIN_ERRORS as exc:
        raise _translate(exc) from exc
    except PlanMaterializationUnavailable as exc:
        raise _translate(exc) from exc

    return ApiResponse(
        data=ConfirmPlanResponse(
            draft_id=draft.draft_id,
            status=draft.status,
            revision=draft.revision,
            confirmed_at=draft.confirmed_at or "",
            materialized=materialized,
            materialized_node_count=node_count,
            materialized_relation_count=relation_count,
            skipped_existing=skipped,
        )
    )


# ------------------------------------------------------------------ 放弃


@router.post(
    "/{draft_id}/reject",
    response_model=ApiResponse[PlanDetailResponse],
    summary="放弃草稿（→ rejected，终态不可再改）",
    responses={404: {"model": ErrorPayload}, 409: {"model": ErrorPayload}},
)
def reject_plan(
    service: PlanServiceDep,
    owner: PlanOwnerDep,
    draft_id: str,
) -> ApiResponse[PlanDetailResponse]:
    try:
        draft = service.reject(draft_id, owner=owner)
        return ApiResponse(data=_detail_response(draft))
    except _DOMAIN_ERRORS as exc:
        raise _translate(exc) from exc


# ------------------------------------------------------------------ 版本


@router.get(
    "/{draft_id}/versions",
    response_model=ApiResponse[list[PlanVersionSummary]],
    summary="版本记录（每次状态变更一条，只记摘要不存全文）",
    responses={404: {"model": ErrorPayload}},
)
def list_plan_versions(
    service: PlanServiceDep,
    owner: PlanOwnerDep,
    draft_id: str,
) -> ApiResponse[list[PlanVersionSummary]]:
    try:
        versions = service.versions(draft_id, owner=owner)
    except _DOMAIN_ERRORS as exc:
        raise _translate(exc) from exc

    return ApiResponse(
        data=[
            PlanVersionSummary(
                version=item.version,
                status=item.status,
                reason=item.reason,
                revision=item.revision,
                created_at=item.created_at,
                node_count=item.node_count,
            )
            for item in versions
        ]
    )


# ------------------------------------------------------------------ 拓扑顺序


@router.get(
    "/{draft_id}/order",
    response_model=ApiResponse[dict[str, Any]],
    summary="按 prerequisite 依赖排好的学习顺序（服务端拓扑排序）",
    responses={404: {"model": ErrorPayload}, 409: {"model": ErrorPayload}, 422: {"model": ErrorPayload}},
)
def get_plan_order(
    service: PlanServiceDep,
    owner: PlanOwnerDep,
    draft_id: str,
) -> ApiResponse[dict[str, Any]]:
    """拓扑排序放服务端：前端自己算就得复制一遍图与环检测逻辑，而这份实现
    已经在校验阶段验证过同一张图（同一套 Kahn）。"""
    try:
        order = service.topo_order(draft_id, owner=owner)
    except _DOMAIN_ERRORS as exc:
        raise _translate(exc) from exc
    return ApiResponse(data={"order": order, "count": len(order)})


__all__ = ["router"]
