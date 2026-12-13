"""ORM 模型包：34 实体定义（M3.2 的 9 + M4.3 的 3 + M4.4 的 6 + M4.5 的 2 +
M5.1 的 3 + M5.2 的 2 + M5.3 的 2 + M5.5 的 4 + M5.6 的 3），导入本包即让
Alembic 发现全部表。

Model 与 Schema 严格分离：本包里的类是数据库映射，不是 API Response。
"""
from __future__ import annotations

from app.models.acquisition import (
    AcquisitionJobModel,
    KnowledgeEvidenceModel,
    SourceChunkModel,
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
from app.models.evolution import (
    EvolutionHistoryModel,
    EvolutionOperationModel,
    EvolutionRunModel,
)
from app.models.knowledge_graph import (
    GraphConflictModel,
    GraphDraftModel,
    GraphEvidenceBindingModel,
    GraphNodeModel,
    GraphRelationModel,
    GraphVersionModel,
)
from app.models.knowledge_plans import PlanDraftModel, PlanVersionModel
from app.models.layout import LayoutResultModel, LayoutRunModel
from app.models.learning import (
    LearningProgressModel,
    MemoryCueModel,
    RecallAttemptModel,
    RecallQuestionModel,
)
from app.models.world import WorldBlueprintModel, WorldModel, WorldObjectModel
from app.models.world_planning import (
    WorldPlanningDraftModel,
    WorldPlanningVersionModel,
)

__all__ = [
    "AcquisitionJobModel",
    "BuildingKnowledgeModel",
    "BuildingModel",
    "CityModel",
    "DistrictModel",
    "EvolutionHistoryModel",
    "EvolutionOperationModel",
    "EvolutionRunModel",
    "GraphConflictModel",
    "GraphDraftModel",
    "GraphEvidenceBindingModel",
    "GraphNodeModel",
    "GraphRelationModel",
    "GraphVersionModel",
    "KnowledgeEvidenceModel",
    "KnowledgeNodeModel",
    "KnowledgeRelationModel",
    "LayoutResultModel",
    "LayoutRunModel",
    "LearningProgressModel",
    "LearningRecordModel",
    "LearningSourceModel",
    "MemoryCueModel",
    "PlanDraftModel",
    "PlanVersionModel",
    "RecallAttemptModel",
    "RecallQuestionModel",
    "SourceChunkModel",
    "UserModel",
    "WorldBlueprintModel",
    "WorldModel",
    "WorldObjectModel",
    "WorldPlanningDraftModel",
    "WorldPlanningVersionModel",
]
