"""Pydantic v2 Schema 集合（M3.1B API 契约）。"""

from app.schemas.building import BuildingSpecSchema, FootprintSchema
from app.schemas.city import (
    CitySchema,
    CityStatsSchema,
    DistrictBundleSchema,
    DistrictMetaSchema,
    HealthSchema,
)
from app.schemas.common import ApiResponse, ErrorPayload, ErrorResponse, RootResponse
from app.schemas.knowledge import KnowledgeNodeSchema
from app.schemas.learning import LearningRecordSchema
from app.schemas.relation import KnowledgeRelationSchema, RelationType
from app.schemas.world import WorldDataSchema

__all__ = [
    "ApiResponse",
    "BuildingSpecSchema",
    "CitySchema",
    "CityStatsSchema",
    "DistrictBundleSchema",
    "DistrictMetaSchema",
    "ErrorPayload",
    "ErrorResponse",
    "FootprintSchema",
    "HealthSchema",
    "KnowledgeNodeSchema",
    "KnowledgeRelationSchema",
    "LearningRecordSchema",
    "RelationType",
    "RootResponse",
    "WorldDataSchema",
]
