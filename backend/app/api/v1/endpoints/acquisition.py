"""知识获取与证据引擎端点（M4.3 §11）。

    POST   /acquisition-jobs                 创建任务
    GET    /acquisition-jobs                 列表（owner 隔离 + 分页）
    GET    /acquisition-jobs/{job_id}        状态/阶段/失败原因/结果摘要
    GET    /acquisition-jobs/{job_id}/sources
    GET    /acquisition-jobs/{job_id}/grounding
    POST   /acquisition-jobs/{job_id}/retry
    POST   /acquisition-jobs/{job_id}/cancel
    GET    /sources/{source_id}
    GET    /sources/{source_id}/chunks
    GET    /knowledge-evidence/{evidence_id}

错误语义继承 M4.2：404 不存在或跨 owner（不区分）、409 非法状态、422 校验、501 能力未实现。
创建任务返回 202 Accepted：任务后台执行，用 GET 轮询状态。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from app.acquisition.exceptions import (
    AcquisitionConflictError,
    AcquisitionNotFoundError,
    AcquisitionStateError,
)
from app.acquisition.schemas import (
    ChunkSchema,
    CreateAcquisitionRequest,
    CreateJobResponse,
    EvidenceDetailSchema,
    GroundingResultSchema,
    JobDetailSchema,
    JobSummarySchema,
    SourceDetailSchema,
)
from app.api.v1.deps_acquisition import AcquisitionOwnerDep, AcquisitionServiceDep
from app.core.errors import error_payload
from app.schemas.common import ApiResponse

router = APIRouter(prefix="/acquisition-jobs", tags=["acquisition"])

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", None) or 422


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, AcquisitionNotFoundError):
        return HTTPException(status_code=404, detail=error_payload(404, str(exc)))
    if isinstance(exc, AcquisitionStateError):
        payload = error_payload(409, exc.message)
        payload["currentStatus"] = exc.current_status
        return HTTPException(status_code=409, detail=payload)
    if isinstance(exc, AcquisitionConflictError):
        return HTTPException(status_code=409, detail=error_payload(409, exc.message))
    return HTTPException(status_code=500, detail=error_payload(500, "acquisition operation failed"))


@router.post("", status_code=status.HTTP_202_ACCEPTED, response_model=ApiResponse[CreateJobResponse])
async def create_job(
    body: CreateAcquisitionRequest,
    owner: AcquisitionOwnerDep,
    service: AcquisitionServiceDep,
) -> ApiResponse[CreateJobResponse]:
    result = service.create_job(owner=owner, request=body)
    if not result.reused:
        await service.start_job(result.job_id, owner=owner)
    return ApiResponse(data=result)


@router.get("", response_model=ApiResponse[list[JobSummarySchema]])
def list_jobs(
    owner: AcquisitionOwnerDep,
    service: AcquisitionServiceDep,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[list[JobSummarySchema]]:
    return ApiResponse(data=service.list_jobs(owner=owner, limit=limit, offset=offset))


@router.get("/{job_id}", response_model=ApiResponse[JobDetailSchema])
def get_job(job_id: str, owner: AcquisitionOwnerDep, service: AcquisitionServiceDep) -> ApiResponse[JobDetailSchema]:
    try:
        return ApiResponse(data=service.get_job(owner=owner, job_id=job_id))
    except Exception as exc:
        raise _translate(exc) from exc


@router.get("/{job_id}/sources", response_model=ApiResponse[list[SourceDetailSchema]])
def list_sources(
    job_id: str,
    owner: AcquisitionOwnerDep,
    service: AcquisitionServiceDep,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[list[SourceDetailSchema]]:
    try:
        return ApiResponse(data=service.list_sources(owner=owner, job_id=job_id, limit=limit, offset=offset))
    except Exception as exc:
        raise _translate(exc) from exc


@router.get("/{job_id}/grounding", response_model=ApiResponse[list[GroundingResultSchema]])
def get_grounding(job_id: str, owner: AcquisitionOwnerDep, service: AcquisitionServiceDep) -> ApiResponse[list[GroundingResultSchema]]:
    try:
        return ApiResponse(data=service.get_grounding(owner=owner, job_id=job_id))
    except Exception as exc:
        raise _translate(exc) from exc


@router.post("/{job_id}/retry", response_model=ApiResponse[JobSummarySchema])
async def retry_job(job_id: str, owner: AcquisitionOwnerDep, service: AcquisitionServiceDep) -> ApiResponse[JobSummarySchema]:
    try:
        result = service.retry(owner=owner, job_id=job_id)
        await service.start_job(job_id, owner=owner)
        return ApiResponse(data=result)
    except Exception as exc:
        raise _translate(exc) from exc


@router.post("/{job_id}/cancel", response_model=ApiResponse[JobSummarySchema])
def cancel_job(job_id: str, owner: AcquisitionOwnerDep, service: AcquisitionServiceDep) -> ApiResponse[JobSummarySchema]:
    try:
        return ApiResponse(data=service.cancel(owner=owner, job_id=job_id))
    except Exception as exc:
        raise _translate(exc) from exc


# ---- 独立资源端点（拆成单独 router 以免 /{job_id} 抢占路径） ----

sources_router = APIRouter(tags=["acquisition"])


@sources_router.get("/sources/{source_id}", response_model=ApiResponse[SourceDetailSchema])
def get_source(source_id: str, owner: AcquisitionOwnerDep, service: AcquisitionServiceDep) -> ApiResponse[SourceDetailSchema]:
    try:
        return ApiResponse(data=service.get_source(owner=owner, source_id=source_id))
    except Exception as exc:
        raise _translate(exc) from exc


@sources_router.get("/sources/{source_id}/chunks", response_model=ApiResponse[list[ChunkSchema]])
def list_chunks(
    source_id: str,
    owner: AcquisitionOwnerDep,
    service: AcquisitionServiceDep,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[list[ChunkSchema]]:
    try:
        return ApiResponse(data=service.list_chunks(owner=owner, source_id=source_id, limit=limit, offset=offset))
    except Exception as exc:
        raise _translate(exc) from exc


@sources_router.get("/knowledge-evidence/{evidence_id}", response_model=ApiResponse[EvidenceDetailSchema])
def get_evidence(evidence_id: str, owner: AcquisitionOwnerDep, service: AcquisitionServiceDep) -> ApiResponse[EvidenceDetailSchema]:
    try:
        return ApiResponse(data=service.get_evidence(owner=owner, evidence_id=evidence_id))
    except Exception as exc:
        raise _translate(exc) from exc
