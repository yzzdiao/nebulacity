"""知识图谱端点（M4.4 §3）。

九端点：
  POST   /knowledge-graphs/build
  GET    /knowledge-graphs/drafts/{draft_id}
  GET    /knowledge-graphs/drafts/{draft_id}/changes
  GET    /knowledge-graphs/drafts/{draft_id}/conflicts
  POST   /knowledge-graphs/drafts/{draft_id}/validate
  PATCH  /knowledge-graphs/drafts/{draft_id}
  POST   /knowledge-graphs/drafts/{draft_id}/commit
  GET    /knowledge-graphs/{graph_id}/versions
  GET    /knowledge-graphs/{graph_id}/versions/{version_id}

错误语义：404 不存在/跨 owner（不区分），409 非法状态或版本冲突，
422 草稿校验失败（带 issues 数组），403 归属冲突。Draft 与正式图严格隔离 ——
build 只产出建议，commit 才写正式节点/关系/绑定/版本。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.api.v1.deps_graph import GraphOwnerDep, GraphServiceDep
from app.core.errors import error_payload
from app.knowledge_graph.exceptions import (
    GraphConflictError,
    GraphNotFoundError,
    GraphOwnershipError,
    GraphStateError,
    GraphValidationError,
    GraphVersionConflictError,
)
from app.knowledge_graph.schemas import (
    BuildGraphResponse,
    BuildGraphRequest,
    CommitRequest,
    ConflictRecord,
    DraftChangeSummary,
    GraphDraftDetail,
    GraphVersionDetail,
    GraphVersionSummary,
    UpdateDraftRequest,
    ValidationReport,
)
from app.schemas.common import ApiResponse

router = APIRouter(prefix="/knowledge-graphs", tags=["knowledge-graph"])

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", None) or 422


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, GraphNotFoundError):
        return HTTPException(status_code=404, detail=error_payload(404, str(exc)))
    if isinstance(exc, GraphOwnershipError):
        return HTTPException(status_code=403, detail=error_payload(403, str(exc)))
    if isinstance(exc, GraphStateError):
        payload = error_payload(409, exc.message)
        payload.update(exc.details)
        return HTTPException(status_code=409, detail=payload)
    if isinstance(exc, GraphVersionConflictError):
        return HTTPException(status_code=409, detail=error_payload(409, str(exc)))
    if isinstance(exc, GraphConflictError):
        return HTTPException(status_code=409, detail=error_payload(409, str(exc)))
    if isinstance(exc, GraphValidationError):
        payload = error_payload(_HTTP_422, str(exc))
        payload["issues"] = exc.issues
        return HTTPException(status_code=_HTTP_422, detail=payload)
    return HTTPException(status_code=500, detail=error_payload(500, "knowledge graph operation failed"))


@router.post("/build", response_model=ApiResponse[BuildGraphResponse])
async def build_graph(
    body: BuildGraphRequest,
    owner: GraphOwnerDep,
    service: GraphServiceDep,
) -> ApiResponse[BuildGraphResponse]:
    try:
        return ApiResponse(data=await service.build(owner=owner, request=body))
    except Exception as exc:
        raise _translate(exc) from exc


# ---- drafts 子路径先注册，避免被 /{graph_id}/versions 抢占 ----

@router.get("/drafts/{draft_id}", response_model=ApiResponse[GraphDraftDetail])
def get_draft(draft_id: str, owner: GraphOwnerDep, service: GraphServiceDep) -> ApiResponse[GraphDraftDetail]:
    try:
        return ApiResponse(data=service.get_draft(draft_id, owner=owner))
    except Exception as exc:
        raise _translate(exc) from exc


@router.get("/drafts/{draft_id}/changes", response_model=ApiResponse[DraftChangeSummary])
def get_changes(draft_id: str, owner: GraphOwnerDep, service: GraphServiceDep) -> ApiResponse[DraftChangeSummary]:
    try:
        return ApiResponse(data=service.get_changes(draft_id, owner=owner))
    except Exception as exc:
        raise _translate(exc) from exc


@router.get("/drafts/{draft_id}/conflicts", response_model=ApiResponse[list[ConflictRecord]])
def get_conflicts(draft_id: str, owner: GraphOwnerDep, service: GraphServiceDep) -> ApiResponse[list[ConflictRecord]]:
    try:
        return ApiResponse(data=service.get_conflicts(draft_id, owner=owner))
    except Exception as exc:
        raise _translate(exc) from exc


@router.post("/drafts/{draft_id}/validate", response_model=ApiResponse[ValidationReport])
def validate_draft(draft_id: str, owner: GraphOwnerDep, service: GraphServiceDep) -> ApiResponse[ValidationReport]:
    try:
        return ApiResponse(data=service.validate(draft_id, owner=owner))
    except Exception as exc:
        raise _translate(exc) from exc


@router.patch("/drafts/{draft_id}", response_model=ApiResponse[GraphDraftDetail])
def update_draft(
    draft_id: str,
    body: UpdateDraftRequest,
    owner: GraphOwnerDep,
    service: GraphServiceDep,
) -> ApiResponse[GraphDraftDetail]:
    try:
        return ApiResponse(data=service.update_draft(draft_id, owner=owner, request=body))
    except Exception as exc:
        raise _translate(exc) from exc


@router.post("/drafts/{draft_id}/commit", response_model=ApiResponse[GraphVersionDetail])
def commit_draft(
    draft_id: str,
    body: CommitRequest,
    owner: GraphOwnerDep,
    service: GraphServiceDep,
) -> ApiResponse[GraphVersionDetail]:
    try:
        return ApiResponse(data=service.commit(draft_id, owner=owner, request=body))
    except Exception as exc:
        raise _translate(exc) from exc


@router.get("/{graph_id}/versions", response_model=ApiResponse[list[GraphVersionSummary]])
def list_versions(graph_id: str, owner: GraphOwnerDep, service: GraphServiceDep) -> ApiResponse[list[GraphVersionSummary]]:
    try:
        return ApiResponse(data=service.list_versions(graph_id, owner=owner))
    except Exception as exc:
        raise _translate(exc) from exc


@router.get("/{graph_id}/versions/{version_id}", response_model=ApiResponse[GraphVersionDetail])
def get_version(
    graph_id: str,
    version_id: int,
    owner: GraphOwnerDep,
    service: GraphServiceDep,
) -> ApiResponse[GraphVersionDetail]:
    try:
        return ApiResponse(data=service.get_version(graph_id, version_id, owner=owner))
    except Exception as exc:
        raise _translate(exc) from exc
