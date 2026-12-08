"""M5.2 世界规划包：KnowledgeGraph → World Planning Draft → M5.1 WorldBlueprint。

分层边界（与 `app.world` 一致）：
- 本包只产出**可审核的规划意图**（PlanningDraftContent），坐标/几何仍由 `app.world.layout` 决定。
- AI 只出建议层（clustering / district 命名 / building 组织），结构由 Python 校验与组装。
- 唯一对外编排入口是 `PlanningService`；唯一与 M5.1 的接缝是 `assembler.semantic_plan_from`。
"""

from app.world_planning.schemas import (
    PLANNING_SCHEMA_VERSION,
    PROMPT_VERSION,
    GeneratePlanningRequest,
    PlanningDraftContent,
    PlanningDraftStatus,
    ValidationReport,
)

__all__ = [
    "PLANNING_SCHEMA_VERSION",
    "PROMPT_VERSION",
    "GeneratePlanningRequest",
    "PlanningDraftContent",
    "PlanningDraftStatus",
    "ValidationReport",
]
