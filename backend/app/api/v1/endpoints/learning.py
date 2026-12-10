"""学习闭环端点（M5.5 §三 §四）。

十二条路由，全部在 `/learning` 下：

  GET    /learning/space                       空间 → 可学习单元映射（含进度快照）
  GET    /learning/dashboard                   学习面板（统计 / 薄弱 / 待复习 / 近期掌握）
  GET    /learning/progress                    进度列表（可只看到期）
  GET    /learning/progress/{node_ref}         单节点进度（未学习返回零值，不是 404）
  GET    /learning/cues/{node_ref}             记忆线索（无则 data=null）
  POST   /learning/cues/{node_ref}             生成记忆线索（命中已有则不调 LLM）
  PATCH  /learning/cues/{node_ref}             用户修订线索（revision+1，source=user）
  GET    /learning/questions/{node_ref}        题库（includeAnswer 默认 false）
  POST   /learning/questions/{node_ref}        生成题目（题型与 seq 由后端重排）
  POST   /learning/attempts                    提交答案（attemptId 幂等）
  GET    /learning/attempts                    答题流水
  GET    /learning/review-queue                复习队列（按 priority 降序）

**为什么 `GET /progress/{node_ref}` 不返回 404**：前端面板对每个单元都要渲染进度条，
「没学过」是正常状态而非异常。返回零值快照让前端不必写空态分支。真正会 404 的是
`PATCH /cues/{node_ref}` —— 没有线索就无从修改。

**node_ref 走路径参数而不是查询参数**：它同时是业务 ID 与前端路由段，查询参数会让
`/progress?nodeRef=x` 与「列表」共用同一路径，语义含混。
"""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Query, status

from app.api.v1.deps_learning import LearningOwnerDep, LearningServiceDep
from app.core.errors import error_payload
from app.learning.dto import (
    AttemptListResponse,
    AttemptResultDTO,
    CueDTO,
    DashboardResponse,
    GenerateCueRequest,
    GenerateCueResponse,
    GenerateQuestionsRequest,
    GenerateQuestionsResponse,
    ProgressDTO,
    ProgressListResponse,
    QuestionListResponse,
    ReviewQueueResponse,
    SpaceMapResponse,
    SubmitAttemptRequest,
    UpdateCueRequest,
)
from app.learning.exceptions import LearningError, LearningValidationError
from app.layout.exceptions import LayoutError
from app.schemas.common import ApiResponse
from app.world_planning.exceptions import PlanningError

router = APIRouter(prefix="/learning", tags=["learning"])

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", None) or 422


def _translate(exc: Exception) -> HTTPException:
    """领域异常 → HTTP。三个上游异常体系都要认。

    学习层同时读 M5.2（草稿）与 M5.3（布局），任一上游抛的是各自体系的异常，
    只认 `LearningError` 会把「布局不存在」变成 500。
    """
    for family in (LearningError, LayoutError, PlanningError):
        if isinstance(exc, family):
            payload = error_payload(exc.status_code, exc.message)
            payload["code"] = exc.status_code
            payload["errorCode"] = exc.code
            issues = getattr(exc, "issues", None)
            if isinstance(exc, LearningValidationError) and issues:
                payload["issues"] = issues
            elif exc.details:
                payload.update(exc.details)
            return HTTPException(status_code=exc.status_code, detail=payload)
    return HTTPException(
        status_code=500, detail=error_payload(500, "learning operation failed")
    )


# ------------------------------------------------------------------ 空间映射
@router.get(
    "/space",
    response_model=ApiResponse[SpaceMapResponse],
    summary="把 M5.3 布局铺成可学习单元（城区 / 建筑 / 房间）并附进度快照",
    responses={
        200: {"description": "单元列表 + 每个 nodeRef 的进度"},
        404: {"description": "布局不存在或属于其他 owner"},
    },
)
def get_space_map(
    owner: LearningOwnerDep,
    service: LearningServiceDep,
    layout_id: str = Query(alias="layoutId", min_length=1, max_length=64),
) -> ApiResponse[SpaceMapResponse]:
    try:
        data = service.space_map(owner=owner, layout_id=layout_id)
    except Exception as exc:  # noqa: BLE001 - 唯一翻译点
        raise _translate(exc) from exc
    return ApiResponse(data=data)


@router.get(
    "/dashboard",
    response_model=ApiResponse[DashboardResponse],
    summary="学习面板：统计 + 薄弱节点 + 待复习 + 近期掌握",
)
def get_dashboard(
    owner: LearningOwnerDep,
    service: LearningServiceDep,
    layout_id: str = Query(alias="layoutId", min_length=1, max_length=64),
) -> ApiResponse[DashboardResponse]:
    try:
        data = service.dashboard(owner=owner, layout_id=layout_id)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


# ------------------------------------------------------------------ 进度
@router.get(
    "/progress",
    response_model=ApiResponse[ProgressListResponse],
    summary="进度列表（按掌握度升序，可只看到期）",
)
def list_progress(
    owner: LearningOwnerDep,
    service: LearningServiceDep,
    due_only: bool = Query(default=False, alias="dueOnly"),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[ProgressListResponse]:
    try:
        data = service.list_progress(
            owner=owner, due_only=due_only, limit=limit, offset=offset
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


@router.get(
    "/progress/{node_ref}",
    response_model=ApiResponse[ProgressDTO],
    summary="单节点进度（未学习返回零值快照）",
)
def get_progress(
    node_ref: str,
    owner: LearningOwnerDep,
    service: LearningServiceDep,
) -> ApiResponse[ProgressDTO]:
    try:
        data = service.get_progress(owner=owner, node_ref=node_ref)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


# ------------------------------------------------------------------ 记忆线索
@router.get(
    "/cues/{node_ref}",
    response_model=ApiResponse[CueDTO | None],
    summary="读取记忆线索（未生成时 data=null，不是 404）",
)
def get_cue(
    node_ref: str,
    owner: LearningOwnerDep,
    service: LearningServiceDep,
) -> ApiResponse[CueDTO | None]:
    try:
        data = service.get_cue(owner=owner, node_ref=node_ref)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


@router.post(
    "/cues/{node_ref}",
    response_model=ApiResponse[GenerateCueResponse],
    summary="生成记忆线索（已有内容且未 regenerate 时不调 LLM）",
    responses={
        200: {"description": "线索内容；aiParticipated=false 表示走本地模板降级"},
    },
)
async def generate_cue(
    node_ref: str,
    owner: LearningOwnerDep,
    service: LearningServiceDep,
    body: GenerateCueRequest = Body(default_factory=GenerateCueRequest),
) -> ApiResponse[GenerateCueResponse]:
    try:
        data = await service.generate_cue(
            owner=owner,
            node_ref=node_ref,
            regenerate=body.regenerate,
            hint=body.hint,
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


@router.patch(
    "/cues/{node_ref}",
    response_model=ApiResponse[CueDTO],
    summary="用户修订记忆线索（revision+1，source 置 user）",
    responses={404: {"description": "该节点尚无记忆线索"}},
)
def update_cue(
    node_ref: str,
    owner: LearningOwnerDep,
    service: LearningServiceDep,
    body: UpdateCueRequest = Body(...),
) -> ApiResponse[CueDTO]:
    try:
        # `exclude_unset` 是关键：PATCH 语义下「没传」与「传 null」必须可区分。
        fields = body.model_dump(exclude_unset=True)
        data = service.update_cue(owner=owner, node_ref=node_ref, fields=fields)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


# ------------------------------------------------------------------ 题目
@router.get(
    "/questions/{node_ref}",
    response_model=ApiResponse[QuestionListResponse],
    summary="题库列表（默认不带参考答案）",
)
def list_questions(
    node_ref: str,
    owner: LearningOwnerDep,
    service: LearningServiceDep,
    include_answer: bool = Query(default=False, alias="includeAnswer"),
) -> ApiResponse[QuestionListResponse]:
    try:
        data = service.list_questions(
            owner=owner, node_ref=node_ref, include_answer=include_answer
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


@router.post(
    "/questions/{node_ref}",
    response_model=ApiResponse[GenerateQuestionsResponse],
    summary="生成题目（题型与 seq 由后端重排，LLM 只给内容）",
)
async def generate_questions(
    node_ref: str,
    owner: LearningOwnerDep,
    service: LearningServiceDep,
    body: GenerateQuestionsRequest = Body(default_factory=GenerateQuestionsRequest),
    layout_id: str | None = Query(default=None, alias="layoutId"),
) -> ApiResponse[GenerateQuestionsResponse]:
    try:
        data = await service.generate_questions(
            owner=owner,
            node_ref=node_ref,
            question_types=body.question_types,
            per_type=body.per_type,
            regenerate=body.regenerate,
            difficulty=body.difficulty,
            layout_id=layout_id,
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


# ------------------------------------------------------------------ 答题
@router.post(
    "/attempts",
    response_model=ApiResponse[AttemptResultDTO],
    summary="提交答案（attemptId 幂等，重复提交返回首次结果）",
    responses={
        200: {"description": "评分 + 掌握度变化 + 下次复习计划"},
        409: {"description": "题目已失效或状态冲突"},
        422: {"description": "答案与题型不匹配（带 issues）"},
    },
)
async def submit_attempt(
    owner: LearningOwnerDep,
    service: LearningServiceDep,
    body: SubmitAttemptRequest = Body(...),
    layout_id: str | None = Query(default=None, alias="layoutId"),
) -> ApiResponse[AttemptResultDTO]:
    try:
        data = await service.submit_attempt(
            owner=owner,
            attempt_id=body.attempt_id,
            node_ref=body.node_ref,
            question_id=body.question_id,
            answer=body.answer,
            duration_ms=body.duration_ms,
            confidence=body.confidence,
            layout_id=layout_id,
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


@router.get(
    "/attempts",
    response_model=ApiResponse[AttemptListResponse],
    summary="答题流水（新的在前）",
)
def list_attempts(
    owner: LearningOwnerDep,
    service: LearningServiceDep,
    node_ref: str | None = Query(default=None, alias="nodeRef"),
    limit: int = Query(default=50, ge=1, le=200),
) -> ApiResponse[AttemptListResponse]:
    try:
        data = service.list_attempts(owner=owner, node_ref=node_ref, limit=limit)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


# ------------------------------------------------------------------ 复习队列
@router.get(
    "/review-queue",
    response_model=ApiResponse[ReviewQueueResponse],
    summary="复习队列（按 priority 降序；给 layoutId 时只统计该布局内的节点）",
)
def get_review_queue(
    owner: LearningOwnerDep,
    service: LearningServiceDep,
    layout_id: str | None = Query(default=None, alias="layoutId"),
    limit: int = Query(default=20, ge=1, le=100),
) -> ApiResponse[ReviewQueueResponse]:
    try:
        data = service.review_queue(owner=owner, layout_id=layout_id, limit=limit)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc) from exc
    return ApiResponse(data=data)


__all__ = ["router"]
