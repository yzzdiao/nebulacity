"""ORM 模型包：18 实体定义（M3.2 的 9 + M4.3 的 3 + M4.4 的 6），
导入本包即让 Alembic 发现全部表。

Model 与 Schema 严格分离：本包里的类是数据库映射，不是 API Response。
"""
from __future__ import annotations

from app.models.acquisition import (
    AcquisitionJobModel,
    KnowledgeEvidenceModel,
    SourceChunkModel,
)
from app.models.knowledge_graph import (
    GraphConflictModel,
    GraphDraftModel,
    GraphEvidenceBindingModel,
    GraphNodeModel,
    GraphRelationModel,
    GraphVersionModel,
)
from app.models.entities import (
    BuildingKnowledgeModel,
    BuildingModel,
    CityModel,
    DistrictModel,
    KnowledgeNodeModel,
    KnowledgeRelationModel,
    LearningRecordModel,
    LearningSourceModel,
    UserModel,
)

__all__ = [
    "AcquisitionJobModel",
    "GraphConflictModel",
    "GraphDraftModel",
    "GraphEvidenceBindingModel",
    "GraphNodeModel",
    "GraphRelationModel",
    "GraphVersionModel",
    "BuildingKnowledgeModel",
    "BuildingModel",
    "CityModel",
    "DistrictModel",
    "KnowledgeEvidenceModel",
    "KnowledgeNodeModel",
    "KnowledgeRelationModel",
    "LearningRecordModel",
    "LearningSourceModel",
    "SourceChunkModel",
    "UserModel",
]
