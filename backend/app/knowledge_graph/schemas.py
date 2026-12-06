"""M4.4 Knowledge Brain 的 Pydantic v2 DTO。

所有输出 DTO 继承 CamelModel，对外 camelCase；内部业务字段用 snake_case。
契约原则：模型只在 build 阶段提「建议」，正式落库字段全部经服务端校验。
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import Field, field_validator

from app.schemas._base import CamelModel


# ----------------------------------------------------------------- 枚举

class GraphDraftStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY_FOR_REVIEW = "ready_for_review"
    REJECTED = "rejected"
    COMMITTED = "committed"
    FAILED = "failed"


TERMINAL_DRAFT_STATUSES = frozenset(
    {GraphDraftStatus.COMMITTED, GraphDraftStatus.REJECTED}
)


class GraphRelationType(str, Enum):
    PREREQUISITE = "prerequisite"
    CONTAINS = "contains"
    DEPENDS_ON = "depends_on"
    RELATED_TO = "related_to"
    IMPLEMENTS = "implements"
    CONTRASTS_WITH = "contrasts_with"


# DAG 关系：必须无环；其余允许环。
DAG_RELATION_TYPES = frozenset(
    {GraphRelationType.PREREQUISITE, GraphRelationType.CONTAINS, GraphRelationType.DEPENDS_ON}
)


class EvidenceStatus(str, Enum):
    SUPPORTED = "supported"
    PARTIALLY_SUPPORTED = "partially_supported"
    UNSUPPORTED = "unsupported"
    CONFLICTING = "conflicting"


class ConflictType(str, Enum):
    DEFINITION = "definition_conflict"
    FACT = "fact_conflict"
    VERSION = "version_conflict"
    SCOPE = "scope_conflict"
    OUTDATED = "outdated_information"


class ConflictStatus(str, Enum):
    OPEN = "open"
    RESOLVING = "resolving"
    RESOLVED = "resolved"


class NodeCategory(str, Enum):
    CONCEPT = "concept"
    SKILL = "skill"
    FACT = "fact"
    PROCEDURE = "procedure"
    META = "meta"


class Difficulty(str, Enum):
    FOUNDATION = "foundation"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


# ----------------------------------------------------------------- 校验问题

class ValidationIssue(CamelModel):
    """结构化校验结果：错误代码 + 对象 ID + 可理解说明。"""

    code: str = Field(min_length=1, max_length=64)
    object_id: str = Field(default="", max_length=128)
    message: str = Field(min_length=1, max_length=512)
    severity: Severity = Severity.ERROR


class ValidationReport(CamelModel):
    valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    checked_at: str = ""

    @property
    def errors(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == Severity.ERROR]


# ----------------------------------------------------------------- 节点 / 关系建议

class CanonicalNode(CamelModel):
    """标准化后的知识节点建议（尚未落正式表）。"""

    source_ref: str = Field(min_length=1, max_length=128, description="来源节点引用（plan node id）")
    canonical_name: str = Field(min_length=1, max_length=256)
    aliases: list[str] = Field(default_factory=list, max_length=32)
    definition: str = Field(default="", max_length=4000)
    explanation: str = Field(default="", max_length=8000)
    category: NodeCategory = NodeCategory.CONCEPT
    difficulty: Difficulty = Difficulty.INTERMEDIATE
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("aliases")
    @classmethod
    def _dedupe_aliases(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for item in value:
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
        return out


class MergeSuggestion(CamelModel):
    """候选重复/合并建议——只建议，不自动执行。"""

    keep_ref: str = Field(min_length=1, max_length=128)
    merge_ref: str = Field(min_length=1, max_length=128)
    reason: str = Field(default="", max_length=1000)
    similarity: float = Field(default=0.0, ge=0.0, le=1.0)
    decision: Literal["pending", "accepted", "rejected"] = "pending"
    # 区分三类：same_entity / homonym / highly_related_not_mergeable
    relation_kind: Literal["same_entity", "homonym", "highly_related_not_mergeable"] = "same_entity"


class GraphRelationSuggestion(CamelModel):
    source_ref: str = Field(min_length=1, max_length=128)
    target_ref: str = Field(min_length=1, max_length=128)
    relation_type: GraphRelationType
    weight: float = Field(default=0.5, ge=0.0, le=1.0)
    reason: str = Field(default="", max_length=1000)


class EvidenceBindingSuggestion(CamelModel):
    node_ref: str = Field(min_length=1, max_length=128)
    evidence_id: str = Field(min_length=1, max_length=128)
    claim: str = Field(min_length=1, max_length=2000)
    evidence_status: EvidenceStatus = EvidenceStatus.UNSUPPORTED
    source_chunk_id: str = Field(default="", max_length=128)
    learning_source_id: str = Field(default="", max_length=128)
    # M4.5 §6：区分「必要证据」与「可选证据」。必要证据校验不过 → commit 失败；
    # 可选证据校验不过 → 跳过并在完整性报告里记 skippedOptional。
    # 默认 True：M4.4 的绑定都是 builder 从 grounded evidence 生成的，本来就该绑定成，
    # 静默降级成可选会让「关键证据悄悄消失」重新变成默认行为。
    is_required: bool = Field(
        default=True,
        description="必要证据缺失则整次提交失败；可选证据缺失只降级并在报告里列出",
    )



class ConflictRecord(CamelModel):
    node_ref: str = Field(min_length=1, max_length=128)
    conflict_type: ConflictType
    claim_a: str = Field(min_length=1, max_length=2000)
    claim_b: str = Field(min_length=1, max_length=2000)
    evidence_a: str = Field(default="", max_length=128)
    evidence_b: str = Field(default="", max_length=128)
    status: ConflictStatus = ConflictStatus.OPEN
    reason: str = Field(default="", max_length=2000)
    resolved_at: str = ""


# ----------------------------------------------------------------- 草稿

class GraphDraftContent(CamelModel):
    """草稿正文：全部是「建议」，commit 前不进正式知识表。"""

    nodes: list[CanonicalNode] = Field(default_factory=list, max_length=500)
    relations: list[GraphRelationSuggestion] = Field(default_factory=list, max_length=2000)
    evidence_bindings: list[EvidenceBindingSuggestion] = Field(default_factory=list, max_length=2000)
    merge_suggestions: list[MergeSuggestion] = Field(default_factory=list, max_length=200)
    conflicts: list[ConflictRecord] = Field(default_factory=list, max_length=500)
    rejections: list[str] = Field(default_factory=list, max_length=200)


class DraftChangeSummary(CamelModel):
    added_nodes: int = 0
    updated_nodes: int = 0
    merged_nodes: int = 0
    added_relations: int = 0
    removed_relations: int = 0
    added_evidence: int = 0
    conflicts: int = 0


class GenerationTrace(CamelModel):
    prompt_version: str = ""
    provider: str = ""
    model: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float | None = None


class GraphDraftDetail(CamelModel):
    draft_id: str
    owner: str
    graph_id: str
    status: GraphDraftStatus
    revision: int
    plan_id: str
    job_ids: list[str] = Field(default_factory=list)
    content: GraphDraftContent
    changes: DraftChangeSummary
    validation: ValidationReport | None = None
    trace: GenerationTrace
    committed_version: int | None = None
    created_at: str
    updated_at: str


class GraphDraftSummary(CamelModel):
    draft_id: str
    owner: str
    graph_id: str
    status: GraphDraftStatus
    revision: int
    plan_id: str
    changes: DraftChangeSummary
    created_at: str
    updated_at: str


# ----------------------------------------------------------------- 版本

class GraphVersionSummary(CamelModel):
    graph_id: str
    version_no: int
    change_summary: DraftChangeSummary
    created_by: str
    created_at: str
    snapshot_complete: bool = True


class GraphVersionDetail(CamelModel):
    graph_id: str
    version_no: int
    change_summary: DraftChangeSummary
    snapshot: dict[str, Any]
    created_by: str
    created_at: str
    snapshot_complete: bool = True
    # M4.5 §6：commit 的完整性报告。`complete=False` 表示有可选证据没绑上，
    # 不是「静默跳过」—— 明细逐条列出，调用方能看到跳了哪条、为什么。
    binding_report: dict[str, Any] | None = None


# ----------------------------------------------------------------- 请求 / 响应

class BuildGraphRequest(CamelModel):
    plan_id: str = Field(min_length=1, max_length=128)
    job_ids: list[str] = Field(default_factory=list, max_length=50)
    graph_id: str = Field(default="", max_length=128, description="留空则按 owner 生成默认图")
    use_ai_dedup: bool = Field(default=False, description="是否用 AI 做候选语义判断（默认关闭）")


class UpdateDraftRequest(CamelModel):
    expected_revision: int | None = Field(default=None, ge=1)
    nodes: list[CanonicalNode] | None = None
    relations: list[GraphRelationSuggestion] | None = None
    evidence_bindings: list[EvidenceBindingSuggestion] | None = None
    merge_suggestions: list[MergeSuggestion] | None = None
    rejections: list[str] | None = None
    conflict_resolutions: list[ConflictRecord] | None = None


class CommitRequest(CamelModel):
    expected_revision: int | None = Field(default=None, ge=1)
    actor: str = Field(default="", max_length=64, description="留空用 owner")


class ResolveConflictRequest(CamelModel):
    conflict_id: str = Field(min_length=1, max_length=128)
    status: ConflictStatus
    reason: str = Field(default="", max_length=2000)


class BuildGraphResponse(CamelModel):
    draft: GraphDraftDetail
    validation: ValidationReport
