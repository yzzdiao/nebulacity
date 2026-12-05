"""知识节点 Schema：对应前端 types/city.ts 的 KnowledgeNode。

M3.1 明确区分：这里是 API Response Schema，与 Repository 的内部模型、
未来可能的 ORM Model 是三种不同的对象，不混用。
"""
from __future__ import annotations

from typing import Literal

from app.schemas._base import CamelModel

KnowledgeDifficulty = Literal["foundation", "intermediate", "advanced"]
DistrictId = Literal[
    "agent-architecture",
    "rag-research",
    "model-engineering",
    "python-backend",
]
DistrictScope = DistrictId | Literal["core"]


class KnowledgeNodeSchema(CamelModel):
    id: str
    title: str
    category: str
    district_id: DistrictScope
    summary: str
    key_points: list[str]
    difficulty: KnowledgeDifficulty
