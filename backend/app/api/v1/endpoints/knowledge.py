"""知识节点端点：Controller 不写查询逻辑，仅翻译业务异常。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.v1.deps import get_knowledge_service, get_relation_service
from app.schemas.common import ApiResponse, ErrorPayload
from app.schemas.knowledge import KnowledgeNodeSchema
from app.schemas.relation import KnowledgeRelationSchema
from app.services import KnowledgeService, NotFoundError, RelationService

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get(
    "/{knowledge_id}/relations",
    response_model=ApiResponse[list[KnowledgeRelationSchema]],
    summary="知识节点的关联边（出边 + 入边）",
    responses={404: {"model": ErrorPayload}},
)
def list_knowledge_relations(
    knowledge_id: str,
    service: RelationService = Depends(get_relation_service),
) -> ApiResponse[list[KnowledgeRelationSchema]]:
    """返回以该节点为一端的全部关系。

    两个方向都要：只给出边会让调用方看不到「谁依赖我」，
    而面试考点恰恰常出现在入边方向（我是不是别人的前置）。
    """
    try:
        return ApiResponse(data=service.list_relations_for_knowledge(knowledge_id))
    except NotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ErrorPayload(code=404, message=str(exc)).model_dump(),
        ) from exc


@router.get(
    "/{knowledge_id}",
    response_model=ApiResponse[KnowledgeNodeSchema],
    summary="知识节点详情",
    responses={404: {"model": ErrorPayload}},
)
def get_knowledge(
    knowledge_id: str,
    service: KnowledgeService = Depends(get_knowledge_service),
) -> ApiResponse[KnowledgeNodeSchema]:
    try:
        return ApiResponse(data=service.get_knowledge(knowledge_id))
    except NotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ErrorPayload(code=404, message=str(exc)).model_dump(),
        ) from exc
