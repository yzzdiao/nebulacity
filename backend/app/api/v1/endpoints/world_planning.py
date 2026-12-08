"""世界规划端点（M5.2 §6）。

八个端点，全部在 `/world-planning` 下，与 `/worlds`（M5.1 生成）平行：

  POST   /world-planning/drafts                        生成规划草稿（九步编排）
  GET    /world-planning/drafts                        列出当前 owner 的草稿
  GET    /world-planning/drafts/{draft_id}             完整草稿（含内容/校验/元数据）
  GET    /world-planning/drafts/{draft_id}/status      轻量状态（轮询用）
  GET    /world-planning/drafts/{draft_id}/versions    历史版本列表
  PATCH  /world-planning/drafts/{draft_id}             修改命名/归组后重跑校验
  POST   /world-planning/drafts/{draft_id}/validate    重跑校验（不落修改）
  POST   /world-planning/drafts/{draft_id}/confirm     确认并落成 M5.1 蓝图
  POST   /world-planning/drafts/{draft_id}/reject      拒绝

**固定子路径先注册**：`/drafts/{draft_id}/status` 必须在 `/drafts/{draft_id}` 之前
声明吗？不必须 —— 两者段数不同（3 段 vs 2 段），FastAPI 不会抢占。但 `/versions`、
`/validate` 这类都在 3 段上，彼此靠路径字面区分，无歧义。

**所有端点都强制 `owner`**：`PlanningOwnerDep` 从请求头取，Store 层每个方法都要求
`owner` 且跨 owner 一律表现为 404（不泄漏「存在但不是你的」）。§6 用户隔离不靠
路由层写 if，靠端口签名。

**错误翻译在 `_translate`**：Router 不认识领域异常。这里做唯一一道映射
（领域 `PlanningError.status_code` → HTTP），并对带结构化附加信息的错误补
`issues` / `missing` / `duplicates` / `relations` 键。业务逻辑不在这里。
"""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Query, status

from app.api.v1.deps_world_planning import PlanningOwnerDep, PlanningServiceDep
from app.core.errors import error_payload
from app.schemas.common import ApiResponse
from app.world_planning.exceptions import (
    PlanningCoverageError,
    PlanningDuplicateAssignmentError,
    PlanningError,
    PlanningOwnershipError,
    PlanningRelationError,
    PlanningValidationError,
    PlanningVersionConflictError,
)
from app.world_planning.schemas import (
    ConfirmPlanningRequest,
    ConfirmPlanningResponse,
    GeneratePlanningRequest,
    GeneratePlanningResponse,
    PlanningDraftDetail,
    PlanningDraftSummary,
    PlanningStatusResponse,
    RejectPlanningRequest,
    UpdatePlanningDraftRequest,
    ValidationReport,
)
from app.world_planning.store import PlanningVersion

router = APIRouter(prefix="/world-planning", tags=["world-planning"])

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", None) or 422


def _translate(exc: Exception) -> HTTPException:
    """领域异常 → HTTP。`PlanningError` 自带 `status_code` / `code` / `details`。"""
    if isinstance(exc, PlanningError):
        payload = error_payload(exc.status_code, exc.message)
        payload["code"] = exc.status_code
        payload["errorCode"] = exc.code
        # 结构化附加信息逐类补，避免所有错误都塞进同一个 `details` 键让前端猜。
        if isinstance(exc, PlanningValidationError) and exc.details.get("issues"):
            payload["issues"] = exc.details["issues"]
        elif isinstance(exc, PlanningCoverageError) and exc.details.get("missing"):
            payload["missing"] = exc.details["missing"]
        elif isinstance(exc, PlanningDuplicateAssignmentError) and exc.details.get(
            "duplicates"
        ):
            payload["duplicates"] = exc.details["duplicates"]
        elif isinstance(exc, PlanningRelationError) and exc.details.get("relations"):
            payload["relations"] = exc.details["relations"]
        elif isinstance(exc, PlanningVersionConflictError) or isinstance(
            exc, PlanningOwnershipError
        ):
            pass
        elif exc.details:
            payload.update(exc.details)
        return HTTPException(status_code=exc.status_code, detail=payload)
    return HTTPException(
        status_code=500, detail=error_payload(500, "world planning failed")
    )


# ------------------------------------------------------------------ 生成


@router.post(
    "/drafts",
    response_model=ApiResponse[GeneratePlanningResponse],
    summary="从知识图谱生成世界规划草稿（九步编排，落待确认状态）",
    responses={
        200: {"description": "生成完成，草稿进入 pending_review"},
        404: {"description": "图谱或图谱版本不存在（跨 owner 同样 404）"},
        422: {"description": "图谱为空 / 覆盖不完整 / 校验失败（带 issues）"},
        503: {"description": "AI Provider 不可用（已降级到规则路径时不会返回此码）"},
    },
)
async def generate_draft(
    owner: PlanningOwnerDep,
    service: PlanningServiceDep,
    body: GeneratePlanningRequest = Body(...),
) -> ApiResponse[GeneratePlanningResponse]:
    """生成规划草稿。

    **三阶段 AI 失败不整体失败**：任一阶段模型不可用会降级到规则路径跑完，响应
    仍是 200，但 `draft.metadata.aiParticipated=false` 且 `fallbackReason` 写明原因。
    真正的结构性错误（图谱不存在 / 版本不存在 / 图谱为空）才抛错。
    """
    try:
        outcome = await service.generate(owner=owner, request=body)
    except Exception as exc:  # noqa: BLE001 - 唯一翻译点
        raise _translate(exc) from exc
    return ApiResponse(data=outcome)


# ------------------------------------------------------------------ 读


@router.get(
    "/drafts",
    response_model=ApiResponse[list[PlanningDraftSummary]],
    summary="列出当前 owner 的规划草稿（新的在前）",
)
def list_drafts(
    owner: PlanningOwnerDep,
    service: PlanningServiceDep,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[list[PlanningDraftSummary]]:
    try:
        rows = service.list_drafts(owner=owner, limit=limit, offset=offset)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=rows)


@router.get(
    "/drafts/{draft_id}",
    response_model=ApiResponse[PlanningDraftDetail],
    summary="规划草稿详情（内容 + 校验报告 + 生成元数据）",
    responses={404: {"description": "草稿不存在或属于其他 owner"}},
)
def get_draft(
    draft_id: str,
    owner: PlanningOwnerDep,
    service: PlanningServiceDep,
) -> ApiResponse[PlanningDraftDetail]:
    try:
        detail = service.get_draft(draft_id, owner=owner)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=detail)


@router.get(
    "/drafts/{draft_id}/status",
    response_model=ApiResponse[PlanningStatusResponse],
    summary="规划状态（轻量轮询：状态 / revision / 覆盖率 / 下一步动作）",
)
def get_status(
    draft_id: str,
    owner: PlanningOwnerDep,
    service: PlanningServiceDep,
) -> ApiResponse[PlanningStatusResponse]:
    try:
        payload = service.get_status(draft_id, owner=owner)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=payload)


@router.get(
    "/drafts/{draft_id}/versions",
    response_model=ApiResponse[list[PlanningVersion]],
    summary="草稿历史版本（每次内容变更一条不可变快照）",
)
def list_versions(
    draft_id: str,
    owner: PlanningOwnerDep,
    service: PlanningServiceDep,
) -> ApiResponse[list[PlanningVersion]]:
    try:
        rows = service.versions(draft_id, owner=owner)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=rows)


# ------------------------------------------------------------------ 改


@router.patch(
    "/drafts/{draft_id}",
    response_model=ApiResponse[PlanningDraftDetail],
    summary="修改规划（命名 / 主题 / 归组），随后重跑校验",
    responses={
        404: {"description": "草稿不存在，或 patch 指向的对象不存在"},
        409: {"description": "草稿已终态，或 expectedRevision 与当前 revision 不符"},
        422: {"description": "改后结构不合法（例如把节点挪到不存在的楼里）"},
    },
)
def update_draft(
    draft_id: str,
    owner: PlanningOwnerDep,
    service: PlanningServiceDep,
    body: UpdatePlanningDraftRequest = Body(...),
) -> ApiResponse[PlanningDraftDetail]:
    """只允许改人可读字段与归组。**ID 不可改** —— 规划 ID 是语义哈希，改 ID 等于
    改语义，应改内容后重新生成，否则与蓝图对象 ID 的追溯链会当场断裂。"""
    try:
        detail = service.update(draft_id, owner=owner, request=body)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=detail)


@router.post(
    "/drafts/{draft_id}/validate",
    response_model=ApiResponse[ValidationReport],
    summary="重跑规划校验（不修改草稿内容）",
)
def validate_draft(
    draft_id: str,
    owner: PlanningOwnerDep,
    service: PlanningServiceDep,
) -> ApiResponse[ValidationReport]:
    try:
        report = service.validate(draft_id, owner=owner)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=report)


# ------------------------------------------------------------------ 确认 / 拒绝


@router.post(
    "/drafts/{draft_id}/confirm",
    response_model=ApiResponse[ConfirmPlanningResponse],
    summary="确认草稿并落成 M5.1 世界蓝图（幂等：已确认不再产第二版）",
    responses={
        409: {"description": "状态不允许（非 pending_review）或 revision 冲突"},
        422: {"description": "校验未通过，或校验报告缺失"},
    },
)
def confirm_draft(
    draft_id: str,
    owner: PlanningOwnerDep,
    service: PlanningServiceDep,
    body: ConfirmPlanningRequest = Body(...),
) -> ApiResponse[ConfirmPlanningResponse]:
    """确认 = 校验 + 生成蓝图 + 写蓝图版本 + 标 confirmed + 回填（同一逻辑事务）。

    `materialize=false` 只标确认不落蓝图，用于「先审核通过，稍后再出图」的批次场景。
    """
    try:
        outcome = service.confirm(
            draft_id,
            owner=owner,
            expected_revision=body.expected_revision,
            actor=body.actor,
            materialize=body.materialize,
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=outcome)


@router.post(
    "/drafts/{draft_id}/reject",
    response_model=ApiResponse[PlanningDraftSummary],
    summary="拒绝草稿（终态，可重新生成新草稿）",
    responses={409: {"description": "状态不允许或 revision 冲突"}},
)
def reject_draft(
    draft_id: str,
    owner: PlanningOwnerDep,
    service: PlanningServiceDep,
    body: RejectPlanningRequest = Body(...),
) -> ApiResponse[PlanningDraftSummary]:
    try:
        summary = service.reject(
            draft_id,
            owner=owner,
            expected_revision=body.expected_revision,
            reason=body.reason,
            actor=body.actor,
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=summary)


__all__ = ["router"]
