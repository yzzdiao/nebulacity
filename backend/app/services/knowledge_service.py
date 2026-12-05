"""知识节点业务层：节点详情与列表查询，不含 SQL 与 HTTP 细节。"""
from __future__ import annotations

from app.repositories.base import KnowledgeRepository
from app.schemas.knowledge import KnowledgeNodeSchema
from app.services.exceptions import NotFoundError


class KnowledgeService:
    def __init__(self, repository: KnowledgeRepository) -> None:
        self._repository = repository

    def get_knowledge(self, knowledge_id: str) -> KnowledgeNodeSchema:
        node = self._repository.get_knowledge(knowledge_id)
        if node is None:
            raise NotFoundError("knowledge node", knowledge_id)
        return node

    def list_knowledge(
        self, district_id: str | None = None, city_id: str | None = None
    ) -> list[KnowledgeNodeSchema]:
        return self._repository.list_knowledge(district_id, city_id)

    def list_knowledge_by_ids(self, ids: list[str]) -> list[KnowledgeNodeSchema]:
        """批量取节点，保持入参顺序；供 WorldService 消除 N+1（M3.3）。"""
        return self._repository.list_knowledge_by_ids(ids)
