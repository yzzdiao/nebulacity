"""ORM 模型包（M3.2）：9 实体定义，导入本包即让 Alembic 发现全部表。

Model 与 Schema 严格分离：本包里的类是数据库映射，不是 API Response。
"""
from __future__ import annotations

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
    "BuildingKnowledgeModel",
    "BuildingModel",
    "CityModel",
    "DistrictModel",
    "KnowledgeNodeModel",
    "KnowledgeRelationModel",
    "LearningRecordModel",
    "LearningSourceModel",
    "UserModel",
]
