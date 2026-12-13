"""世界演化引擎端点（M5.6 §三 §四）。

十一条路由，全部在 `/evolution` 下：

  GET  /evolution/runs                    演化 run 列表（可按 worldId 过滤）
  GET  /evolution/runs/{run_slug}         单个 run 详情（change_set + plan + operations）
  GET  /evolution/history                 演化历史账本（worldId 必填）
  GET  /evolution/compare                 两版本操作差（worldId/from/to）
  GET  /evolution/version                 世界当前演化版本（worldId 必填）
  POST /evolution/detect/knowledge        知识变化检测（纯函数，不写库）
  POST /evolution/detect/learning         学习变化检测（只产视觉态变化，不写库）
  POST /evolution/prepare                 生成计划 + 校验 + 落 detected run（幂等）
  POST /evolution/execute                 执行计划（单事务 CAS + 锁 + 流水 + 历史）
  POST /evolution/rollback                回滚到历史版本（作为新版本追加）
  POST /evolution/visual-state            学习进度 → 建筑视觉态投影（只读）

**认证边界**：读端点用 `EvolutionOwnerDep`（宽松 owner，与项目其它读端点一致）；
所有会写演化表的端点用 `EvolutionWriterDep` —— 生产环境必须是 JWT 真认证，
header 自称的 owner 在生产被 403 拒绝。检测与视觉投影虽然是纯函数不写库，
但它们处理用户学习数据，同样走 writer 依赖，避免匿名探测他人进度。

**变化检测的快照由调用方传入**：端点层不替调用方去 knowledge_graph / layout 拉快照，
因为 before 版本必须来自调用方明确指定的版本，端点自作主张拉「当前版本」会让
版本校验失去意义。这与 `LearningService` 的 `layoutId` 显式传参是同一口径。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from app.api.v1.deps_evolution import (
    EvolutionOwnerDep, EvolutionServiceDep, EvolutionWriterDep,
)
from app.core.errors import error_payload
from app.evolution.exceptions import EvolutionError, EvolutionValidationError
from app.evolution.schemas import (
    ChangeSet, EvolutionCompareResponse, EvolutionHistoryResponse,
    EvolutionRunDetail, EvolutionRunSummary, ExecuteEvolutionRequest,
    ExecuteEvolutionResponse, EvolutionVersionResponse, KnowledgeDetectionRequest,
    LearningDetectionRequest, PlanValidationReport, RollbackRequest,
    RollbackResponse, VisualStateRequest, VisualStateResponse,
)
from app.evolution.service import EvolutionService
from app.schemas.common import ApiResponse

router = APIRouter(prefix="/evolution", tags=["evolution"])


def _translate(exc: Exception) -> HTTPException:
    """演化领域异常 → HTTP 同构错误体。"""
    if isinstance(exc, EvolutionError):
        payload = error_payload(exc.status_code, exc.message)
        payload["code"] = exc.status_code
        payload["errorCode"] = exc.code
        if isinstance(exc, EvolutionValidationError) and exc.issues:
            payload["issues"] = exc.issues
        elif exc.details:
            payload.update(exc.details)
        return HTTPException(status_code=exc.status_code, detail=payload)
    raise exc


def _service_with_writer(
    service: EvolutionService, owner: str,
) -> tuple[EvolutionService, str]:
    """写端点统一返回 (service, owner)，保留显式形态便于未来加审计上下文。"""
    return service, owner


# ------------------------------------------------------------------ 只读查询
@router.get(
    "/runs",
    response_model=ApiResponse[list[EvolutionRunSummary]],
    summary="演化 run 列表",
)
def list_runs(
    service: EvolutionServiceDep,
    owner: EvolutionOwnerDep,
    world_id: str | None = Query(default=None, alias="worldId"),
    limit: int = Query(default=50, ge=1, le=200),
) -> ApiResponse[list[EvolutionRunSummary]]:
    items = service.list_runs(owner=owner, world_id=world_id, limit=limit)
    return ApiResponse(data=items)


@router.get(
    "/runs/{run_slug}",
    response_model=ApiResponse[EvolutionRunDetail],
    summary="演化 run 详情",
    responses={404: {"description": "run 不存在或属于其他 owner"}},
)
def get_run(
    run_slug: str,
    service: EvolutionServiceDep,
    owner: EvolutionOwnerDep,
) -> ApiResponse[EvolutionRunDetail]:
    try:
        detail = service.get_detail(run_slug, owner=owner)
    except Exception as exc:
        raise _translate(exc) from exc
    return ApiResponse(data=detail)


@router.get(
    "/history",
    response_model=ApiResponse[EvolutionHistoryResponse],
    summary="世界演化历史账本",
)
def get_history(
    service: EvolutionServiceDep,
    owner: EvolutionOwnerDep,
    world_id: str = Query(alias="worldId"),
) -> ApiResponse[EvolutionHistoryResponse]:
    return ApiResponse(data=service.history(owner=owner, world_id=world_id))


@router.get(
    "/compare",
    response_model=ApiResponse[EvolutionCompareResponse],
    summary="比较两个演化版本的操作差",
)
def compare_versions(
    service: EvolutionServiceDep,
    owner: EvolutionOwnerDep,
    world_id: str = Query(alias="worldId"),
    from_version: int = Query(alias="fromVersion", ge=0),
    to_version: int = Query(alias="toVersion", ge=0),
) -> ApiResponse[EvolutionCompareResponse]:
    try:
        data = service.compare(
            owner=owner, world_id=world_id,
            from_version=from_version, to_version=to_version,
        )
    except Exception as exc:
        raise _translate(exc) from exc
    return ApiResponse(data=data)


@router.get(
    "/version",
    response_model=ApiResponse[EvolutionVersionResponse],
    summary="世界当前演化版本",
)
def get_version(
    service: EvolutionServiceDep,
    owner: EvolutionOwnerDep,
    world_id: str = Query(alias="worldId"),
) -> ApiResponse[EvolutionVersionResponse]:
    version = service.current_version(owner=owner, world_id=world_id)
    return ApiResponse(data=EvolutionVersionResponse(
        owner=owner, world_id=world_id, version=version,
    ))


# ------------------------------------------------------------------ 变化检测
@router.post(
    "/detect/knowledge",
    response_model=ApiResponse[ChangeSet],
    summary="知识变化检测（只读快照，不写库）",
)
def detect_knowledge(
    body: KnowledgeDetectionRequest,
    service: EvolutionServiceDep,
    owner: EvolutionWriterDep,
) -> ApiResponse[ChangeSet]:
    change_set = service.detect_knowledge(
        owner=owner, world_id=body.world_id, graph_id=body.graph_id,
        before_graph=body.before_graph, after_graph=body.after_graph,
        before_layout=body.before_layout, after_layout=body.after_layout,
        base_version=body.base_version,
        base_graph_version=body.base_graph_version,
        target_graph_version=body.target_graph_version,
    )
    return ApiResponse(data=change_set)


@router.post(
    "/detect/learning",
    response_model=ApiResponse[ChangeSet],
    summary="学习状态变化检测（只产视觉态变化，不写库）",
)
def detect_learning(
    body: LearningDetectionRequest,
    service: EvolutionServiceDep,
    owner: EvolutionWriterDep,
) -> ApiResponse[ChangeSet]:
    change_set = service.detect_learning(
        owner=owner, world_id=body.world_id,
        before=body.before, after=body.after,
        trace_index=body.trace_index, base_version=body.base_version,
        graph_id=body.graph_id,
    )
    return ApiResponse(data=change_set)


# ------------------------------------------------------------ 规划 / 校验 / 执行
@router.post(
    "/prepare",
    response_model=ApiResponse[EvolutionRunDetail],
    summary="生成演化计划 + 校验 + 落 detected run（幂等）",
    responses={422: {"description": "计划校验失败"}},
)
def prepare_evolution(
    body: ChangeSet,
    service: EvolutionServiceDep,
    owner: EvolutionWriterDep,
) -> ApiResponse[EvolutionRunDetail]:
    # owner 由认证身份决定，body.owner 只作为「变更集来源」校验，绝不信任其归属。
    if body.owner != owner:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": 403, "message": "change set owner does not match authenticated identity",
                "errorCode": "EVOLUTION_FORBIDDEN",
            },
        )
    try:
        detail = service.prepare(body)
    except Exception as exc:
        raise _translate(exc) from exc
    return ApiResponse(data=detail)


@router.post(
    "/execute",
    response_model=ApiResponse[ExecuteEvolutionResponse],
    summary="执行演化计划（单事务 CAS）",
    responses={
        409: {"description": "版本冲突或状态非法"},
        422: {"description": "存储的计划校验失败"},
    },
)
def execute_evolution(
    body: ExecuteEvolutionRequest,
    service: EvolutionServiceDep,
    owner: EvolutionWriterDep,
) -> ApiResponse[ExecuteEvolutionResponse]:
    try:
        result = service.execute(
            body.run_slug, owner=owner, base_version=body.base_version,
        )
    except Exception as exc:
        raise _translate(exc) from exc
    return ApiResponse(data=result)


@router.post(
    "/rollback",
    response_model=ApiResponse[RollbackResponse],
    summary="回滚到历史版本（作为新版本追加，不删历史）",
)
def rollback_evolution(
    body: RollbackRequest,
    service: EvolutionServiceDep,
    owner: EvolutionWriterDep,
    world_id: str = Query(alias="worldId"),
) -> ApiResponse[RollbackResponse]:
    try:
        result = service.rollback(
            owner=owner, world_id=world_id,
            target_version=body.target_version, reason=body.reason,
        )
    except Exception as exc:
        raise _translate(exc) from exc
    return ApiResponse(data=result)


@router.post(
    "/visual-state",
    response_model=ApiResponse[VisualStateResponse],
    summary="学习进度 → 建筑视觉态投影（只读，不写回学习表）",
)
def visual_state(
    body: VisualStateRequest,
    service: EvolutionServiceDep,
    owner: EvolutionWriterDep,
) -> ApiResponse[VisualStateResponse]:
    result = service.visual_state(
        owner=owner, world_id=body.world_id,
        progress=body.progress, trace_index=body.trace_index,
    )
    return ApiResponse(data=result)


__all__ = ["router"]
