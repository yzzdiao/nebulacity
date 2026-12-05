"""知识关系 Schema：为 Knowledge Graph 预留的有向边契约。"""
from __future__ import annotations

from typing import Literal

from app.schemas._base import CamelModel

RelationType = Literal["prerequisite", "related", "extends"]


class KnowledgeRelationSchema(CamelModel):
    id: str
    source_id: str
    target_id: str
    relation_type: RelationType
    weight: float
