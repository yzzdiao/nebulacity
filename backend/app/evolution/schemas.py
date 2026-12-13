"""M5.6 演化引擎的契约层：变化集、操作、计划、执行结果。

为什么要单独定义一套 schema 而不是复用 M5.3 LayoutDiff + M5.5 ProgressDTO：
- LayoutDiff 只表达**几何位置变化**，无法表达 RELINK / VISUAL_STATE_UPDATE；
- ProgressDTO 是**学习状态的投影**，不是世界结构的操作；
- 演化计划是一次性的、可校验的指令序列，必须能独立序列化进 JSONB 并按序重放。

所有出站模型继承 `CamelModel`（camelCase 别名），与前端类型契约逐字段对齐。
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from app.schemas._base import CamelModel

EVOLUTION_SCHEMA_VERSION = "m5.6.0"
DETECTOR_VERSION = "m5.6.detector.v1"
LEARNING_DETECTOR_VERSION = "m5.6.learning.v1"
PLANNER_VERSION = "m5.6.planner.v1"
EXECUTOR_VERSION = "m5.6.executor.v1"
ROLLBACK_VERSION = "m5.6.rollback.v1"

EntityType = Literal["district", "building", "room", "anchor", "route", "visual"]
OperationKind = Literal[
    "CREATE", "UPDATE", "DELETE", "RELINK", "REPOSITION", "VISUAL_STATE_UPDATE"
]
RunStatus = Literal[
    "detected", "planned", "validated", "running", "applied", "rolled_back", "failed"
]
HistoryAction = Literal["evolve", "rollback"]
ChangeSource = Literal["knowledge", "learning"]

VISUAL_LEARNING_STATES = ("not-started", "learning", "mastered", "weak", "due")


def evolution_id(prefix: str, *parts: object) -> str:
    """与 M5.1/M5.3/M5.5 同源的稳定 ID 算法。"""
    digest = hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return f"{prefix}-{digest[:12]}"


def run_slug_for(*, owner: str, world_id: str, idempotency_key: str) -> str:
    return evolution_id("evo", owner, world_id, idempotency_key)


def rollback_slug_for(*, owner: str, world_id: str, target_version: int) -> str:
    return evolution_id("evo-rb", owner, world_id, str(target_version))


def idempotency_key_for(
    *, owner: str, world_id: str, base_version: int, change_checksum: str
) -> str:
    """幂等键纳入 base_version：同一变更在旧版本上重放不得复用新版本结果。"""
    return evolution_id("idem", owner, world_id, str(base_version), change_checksum)


class ChangeItem(CamelModel):
    """一个实体的一条语义变化。"""

    source: ChangeSource
    entity_type: EntityType
    entity_id: str
    operation: OperationKind
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    reason: str = ""
    evidence: list[str] = Field(default_factory=list)


class ChangeSet(CamelModel):
    """一次检测的完整变化集。"""

    owner: str
    world_id: str
    base_version: int
    graph_id: str = ""
    base_graph_version: int = 0
    target_graph_version: int = 0
    changes: list[ChangeItem] = Field(default_factory=list)
    checksum: str = ""
    detector_version: str = DETECTOR_VERSION
    learning_detector_version: str = LEARNING_DETECTOR_VERSION
    generated_at: str = ""

    @model_validator(mode="after")
    def _checksum_default(self) -> "ChangeSet":
        if not self.checksum:
            self.checksum = self.compute_checksum()
        return self

    def compute_checksum(self) -> str:
        parts = [
            self.owner, self.world_id, str(self.base_version), self.graph_id,
            str(self.base_graph_version), str(self.target_graph_version),
        ]
        for change in sorted(
            self.changes,
            key=lambda c: (c.source, c.entity_type, c.entity_id, c.operation),
        ):
            parts.append(
                "\x1f".join(
                    [
                        change.source, change.entity_type, change.entity_id,
                        change.operation, change.reason,
                        _canonical(change.before), _canonical(change.after),
                    ]
                )
            )
        return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _canonical(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        return "|".join(f"{k}={_canonical(value[k])}" for k in sorted(value))
    if isinstance(value, (list, tuple)):
        return "[%s]" % ";".join(_canonical(item) for item in value)
    return str(value)


class EvolutionOperation(CamelModel):
    """演化计划中的一条指令。seq 从 1 开始，按序执行。"""

    seq: int = Field(ge=1)
    entity_type: EntityType
    entity_id: str
    operation: OperationKind
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    source: ChangeSource
    reason: str = ""


class EvolutionPlan(CamelModel):
    """可校验、可序列化的演化计划。"""

    owner: str
    world_id: str
    base_version: int
    target_version: int
    operations: list[EvolutionOperation] = Field(default_factory=list)
    change_checksum: str = ""
    planner_version: str = PLANNER_VERSION
    generated_at: str = ""

    @model_validator(mode="after")
    def _seq_and_checksum(self) -> "EvolutionPlan":
        for index, operation in enumerate(self.operations, start=1):
            if operation.seq != index:
                raise ValueError(f"operation seq must be contiguous from 1, got {operation.seq} at index {index}")
        if not self.change_checksum and self.operations:
            parts = [
                f"{op.seq}|{op.operation}|{op.entity_type}|{op.entity_id}|{_canonical(op.after)}"
                for op in self.operations
            ]
            self.change_checksum = hashlib.sha256(
                "\x1f".join(parts).encode("utf-8")
            ).hexdigest()
        return self


class PlanValidationIssue(CamelModel):
    severity: Literal["error", "warning"]
    code: str
    message: str
    seq: int | None = None


class PlanValidationReport(CamelModel):
    valid: bool
    issues: list[PlanValidationIssue] = Field(default_factory=list)


class EvolutionRunSummary(CamelModel):
    run_slug: str
    owner: str
    world_id: str
    base_version: int
    target_version: int
    status: RunStatus
    idempotency_key: str
    operation_count: int = 0
    error_code: str | None = None
    error_message: str | None = None
    created_at: str = ""
    updated_at: str = ""


class EvolutionRunDetail(CamelModel):
    run: EvolutionRunSummary
    change_set: ChangeSet | None = None
    plan: EvolutionPlan | None = None
    operations: list[EvolutionOperation] = Field(default_factory=list)


class EvolutionHistoryItem(CamelModel):
    owner: str
    world_id: str
    previous_version: int
    current_version: int
    run_slug: str
    action: HistoryAction
    executed_operation_count: int = 0
    snapshot_digest: str = ""
    execution_status: str
    reason: str = ""
    created_at: str = ""


class EvolutionHistoryResponse(CamelModel):
    items: list[EvolutionHistoryItem] = Field(default_factory=list)
    total: int = 0
    world_id: str = ""


class EvolutionCompareItem(CamelModel):
    entity_type: EntityType
    entity_id: str
    operation: OperationKind
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None


class EvolutionCompareResponse(CamelModel):
    owner: str
    world_id: str
    from_version: int
    to_version: int
    items: list[EvolutionCompareItem] = Field(default_factory=list)
    total: int = 0


class ExecuteEvolutionRequest(CamelModel):
    run_slug: str
    base_version: int = Field(ge=0)


class ExecuteEvolutionResponse(CamelModel):
    run: EvolutionRunSummary
    applied_operations: int = 0
    target_version: int = 0
    replayed: bool = False


class RollbackRequest(CamelModel):
    target_version: int = Field(ge=0)
    reason: str = ""


class RollbackResponse(CamelModel):
    run: EvolutionRunSummary
    from_version: int
    to_version: int
    restored_operations: int = 0
    replayed: bool = False


class VisualStateItem(CamelModel):
    """可视化投影：学习状态 → 建筑视觉态。不写回 learning 表。"""

    node_ref: str
    building_id: str
    learning_status: str
    visual_state: str
    mastery_score: float = 0.0
    due: bool = False


class VisualStateResponse(CamelModel):
    owner: str
    world_id: str
    version: int
    items: list[VisualStateItem] = Field(default_factory=list)
    schema_version: str = EVOLUTION_SCHEMA_VERSION


class KnowledgeDetectionRequest(CamelModel):
    """知识变化检测入参：before/after 都是调用方取好的快照，端点只读不写。"""

    world_id: str
    graph_id: str = ""
    before_graph: dict[str, Any] | None = None
    after_graph: dict[str, Any] | None = None
    before_layout: dict[str, Any] | None = None
    after_layout: dict[str, Any] | None = None
    base_version: int = Field(default=0, ge=0)
    base_graph_version: int = Field(default=0, ge=0)
    target_graph_version: int = Field(default=0, ge=0)


class LearningDetectionRequest(CamelModel):
    """学习状态变化检测入参：只产视觉态变化，不改结构。"""

    world_id: str
    before: list[dict[str, Any]] = Field(default_factory=list)
    after: list[dict[str, Any]] = Field(default_factory=list)
    trace_index: dict[str, str] = Field(default_factory=dict)
    base_version: int = Field(default=0, ge=0)
    graph_id: str = ""


class VisualStateRequest(CamelModel):
    """视觉投影入参：progress 是当前 owner 的全量进度快照（由调用方从 learning 读后传入）。

    演化引擎只读这份快照做投影，不回写学习表——这是「学习状态只驱动表现」的硬边界。
    """

    world_id: str
    trace_index: dict[str, str] = Field(default_factory=dict)
    progress: list[dict[str, Any]] = Field(default_factory=list)


class EvolutionVersionResponse(CamelModel):
    world_id: str
    version: int
    owner: str


__all__ = [
    "EVOLUTION_SCHEMA_VERSION", "DETECTOR_VERSION", "LEARNING_DETECTOR_VERSION",
    "PLANNER_VERSION", "EXECUTOR_VERSION", "ROLLBACK_VERSION",
    "VISUAL_LEARNING_STATES", "EntityType", "OperationKind", "RunStatus",
    "HistoryAction", "ChangeSource", "ChangeItem", "ChangeSet",
    "EvolutionOperation", "EvolutionPlan", "PlanValidationIssue",
    "PlanValidationReport", "EvolutionRunSummary", "EvolutionRunDetail",
    "EvolutionHistoryItem", "EvolutionHistoryResponse", "EvolutionCompareItem",
    "EvolutionCompareResponse", "ExecuteEvolutionRequest", "ExecuteEvolutionResponse",
    "RollbackRequest", "RollbackResponse", "VisualStateItem", "VisualStateResponse",
    "KnowledgeDetectionRequest", "LearningDetectionRequest", "VisualStateRequest",
    "EvolutionVersionResponse",
    "evolution_id", "run_slug_for", "rollback_slug_for", "idempotency_key_for",
]
