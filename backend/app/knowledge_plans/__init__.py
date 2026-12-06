"""知识计划生成（M4.2）。

分层与 M4.1 一致，**不另造 AI Client**：

    schemas.py      Pydantic 契约（Draft / 五阶段输出 / 请求响应）
    prompts.py      Prompt 模板与 Prompt Version
    validation.py   业务校验（唯一性 / 引用 / 自环 / 环 / 阶段 / 工时）
    store.py        草稿状态机 + 版本记录（进程内真源）
    service.py      五阶段编排 + 组装 + 生命周期操作
    exceptions.py   领域异常（映射到 200/404/409/422/501）

模型交互一律经过 `app.ai.services.ai_service.AIService`，因此重试、超时、
JSON 模式降级、Token 统计、错误分类全部复用 M4.1 的实现。
"""
from __future__ import annotations

from app.knowledge_plans.exceptions import (
    PlanError,
    PlanGenerationError,
    PlanMaterializationUnavailable,
    PlanNotFoundError,
    PlanStateError,
    PlanValidationError,
)
from app.knowledge_plans.schemas import (
    ConfirmPlanRequest,
    ConfirmPlanResponse,
    Difficulty,
    DomainPriority,
    DraftStatus,
    GeneratePlanRequest,
    GeneratePlanResponse,
    GenerationMetadata,
    GoalAnalysis,
    KnowledgeDomain,
    KnowledgeNodeDraft,
    KnowledgePlanDraft,
    KnowledgeRelationDraft,
    LearningPhase,
    NodeCategory,
    PlanDetailResponse,
    PlanSummary,
    PlanVersionSummary,
    RelationKind,
    UpdatePlanRequest,
)
from app.knowledge_plans.service import GenerationOutcome, PlanService
from app.knowledge_plans.store import PlanDraft, PlanDraftStore, PlanVersion
from app.knowledge_plans.validation import ensure_editable, topological_order, validate_plan

__all__ = [
    "ConfirmPlanRequest",
    "ConfirmPlanResponse",
    "Difficulty",
    "DomainPriority",
    "DraftStatus",
    "GeneratePlanRequest",
    "GeneratePlanResponse",
    "GenerationMetadata",
    "GenerationOutcome",
    "GoalAnalysis",
    "KnowledgeDomain",
    "KnowledgeNodeDraft",
    "KnowledgePlanDraft",
    "KnowledgeRelationDraft",
    "LearningPhase",
    "NodeCategory",
    "PlanDetailResponse",
    "PlanDraft",
    "PlanDraftStore",
    "PlanError",
    "PlanGenerationError",
    "PlanMaterializationUnavailable",
    "PlanNotFoundError",
    "PlanService",
    "PlanStateError",
    "PlanSummary",
    "PlanValidationError",
    "PlanVersion",
    "PlanVersionSummary",
    "RelationKind",
    "UpdatePlanRequest",
    "ensure_editable",
    "topological_order",
    "validate_plan",
]
