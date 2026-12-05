"""关系业务层：读写「知识之间的关系」，与节点服务分离。

为什么要跟 KnowledgeService 拆开：节点的 CRUD 和边的 CRUD 生命周期不同
（节点是内容生产，边可能来自人工标注、LLM 抽取、规则派生）。分层的意义
在于两者将来可以各自换实现——节点进 PG，边进图库，Service 签名不变。
"""
from __future__ import annotations

from app.repositories.base import KnowledgeRepository, RelationRepository
from app.schemas.relation import KnowledgeRelationSchema
from app.services.exceptions import NotFoundError


class RelationService:
    def __init__(
        self,
        relation_repository: RelationRepository,
        knowledge_repository: KnowledgeRepository,
    ) -> None:
        self._relations = relation_repository
        self._knowledge = knowledge_repository

    def get_relation(self, relation_id: str) -> KnowledgeRelationSchema:
        relation = self._relations.get_relation(relation_id)
        if relation is None:
            raise NotFoundError("relation", relation_id)
        return relation

    def list_relations_for_knowledge(
        self, knowledge_id: str
    ) -> list[KnowledgeRelationSchema]:
        """先校验节点存在，再返回它的全部边（出边 + 入边）。

        先校验的价值：当节点不存在时明确回 404 knowledge node，而不是
        悄悄返回空数组——空数组会让调用方误以为「这个知识点没有关联」。
        """
        node = self._knowledge.get_knowledge(knowledge_id)
        if node is None:
            raise NotFoundError("knowledge node", knowledge_id)
        return self._relations.list_relations(knowledge_id)
