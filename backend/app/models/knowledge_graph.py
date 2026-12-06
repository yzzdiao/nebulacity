"""M4.4 新增 6 个实体：KnowledgeGraphDraft / GraphVersion / GraphNode /
GraphRelation / GraphEvidenceBinding / GraphConflict。

设计要点（见 M4.4-PLAN.md D1-D4）：
- 关系六值放在独立 `graph_relations` 表，**不改** knowledge_relations 的 3 值 CHECK；
- 所有新表带 owner，隔离在 DB 与 Service 双层；
- 版本用完整快照 + 变更摘要，不做 Event Sourcing。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

from .entities import TIMESTAMP_NOW, _new_uuid


class GraphDraftModel(Base):
    """知识图谱草稿：与正式知识隔离，用户可查看/修改。"""

    __tablename__ = "graph_drafts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','processing','ready_for_review','rejected','committed','failed')",
            name="ck_graph_draft_status",
        ),
        CheckConstraint("revision >= 1", name="ck_graph_draft_revision"),
        UniqueConstraint("owner", "slug", name="uq_graph_draft_owner_slug"),
        Index("ix_graph_draft_owner_status", "owner", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(96), nullable=False)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    plan_id: Mapped[str] = mapped_column(String(128), nullable=False)
    job_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    content: Mapped[dict] = mapped_column("content", JSONB, nullable=False, default=dict)
    changes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    validation: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    trace: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    committed_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=TIMESTAMP_NOW)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=TIMESTAMP_NOW, onupdate=TIMESTAMP_NOW
    )


class GraphVersionModel(Base):
    """版本快照：snapshot 为该版本全量 nodes/relations/bindings/conflicts。"""

    __tablename__ = "graph_versions"
    __table_args__ = (
        UniqueConstraint("graph_id", "version_no", name="uq_graph_version_graph_no"),
        CheckConstraint("version_no >= 1", name="ck_graph_version_no"),
        Index("ix_graph_version_owner_graph", "owner", "graph_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    change_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=TIMESTAMP_NOW)


class GraphNodeModel(Base):
    """正式知识节点（commit 后可见）。"""

    __tablename__ = "graph_nodes"
    __table_args__ = (
        CheckConstraint(
            "category IN ('concept','skill','fact','procedure','meta')",
            name="ck_graph_node_category",
        ),
        CheckConstraint(
            "difficulty IN ('foundation','intermediate','advanced')",
            name="ck_graph_node_difficulty",
        ),
        UniqueConstraint("graph_id", "slug", name="uq_graph_node_graph_slug"),
        Index("ix_graph_node_owner_graph", "owner", "graph_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(128), nullable=False)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False)
    canonical_name: Mapped[str] = mapped_column(String(256), nullable=False)
    aliases: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    definition: Mapped[str] = mapped_column(Text, nullable=False, default="")
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="concept")
    difficulty: Mapped[str] = mapped_column(String(32), nullable=False, default="intermediate")
    # Python 属性不能叫 metadata（Declarative 保留字），DB 列名仍是 metadata。
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=TIMESTAMP_NOW)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=TIMESTAMP_NOW, onupdate=TIMESTAMP_NOW
    )


class GraphRelationModel(Base):
    """正式图谱关系：六值语义，DAG 类型在 Service 层校验。"""

    __tablename__ = "graph_relations"
    __table_args__ = (
        CheckConstraint(
            "relation_type IN ('prerequisite','contains','depends_on','related_to','implements','contrasts_with')",
            name="ck_graph_relation_type",
        ),
        CheckConstraint("source_node_id <> target_node_id", name="ck_graph_relation_no_self_loop"),
        CheckConstraint("weight >= 0 AND weight <= 1", name="ck_graph_relation_weight"),
        UniqueConstraint(
            "graph_id", "source_node_id", "target_node_id", "relation_type",
            name="uq_graph_relation_edge",
        ),
        Index("ix_graph_relation_owner_graph", "owner", "graph_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(160), nullable=False, unique=True, index=True)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source_node_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("graph_nodes.id", ondelete="CASCADE"), nullable=False
    )
    target_node_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("graph_nodes.id", ondelete="CASCADE"), nullable=False
    )
    relation_type: Mapped[str] = mapped_column(String(32), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    evidence_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unsupported")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=TIMESTAMP_NOW)


class GraphEvidenceBindingModel(Base):
    """节点—证据绑定：引用 M4.3 的真实 evidence/chunk/source。"""

    __tablename__ = "graph_evidence_bindings"
    __table_args__ = (
        CheckConstraint(
            "evidence_status IN ('supported','partially_supported','unsupported','conflicting')",
            name="ck_graph_evidence_status",
        ),
        UniqueConstraint("graph_id", "node_id", "evidence_id", name="uq_graph_evidence_binding"),
        Index("ix_graph_binding_owner_graph", "owner", "graph_id"),
        Index("ix_graph_binding_node", "node_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(160), nullable=False, unique=True, index=True)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False)
    node_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("graph_nodes.id", ondelete="CASCADE"), nullable=False
    )
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_evidence.id", ondelete="RESTRICT"), nullable=False
    )
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unsupported")
    source_chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("source_chunks.id", ondelete="RESTRICT"), nullable=True
    )
    learning_source_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("learning_sources.id", ondelete="RESTRICT"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=TIMESTAMP_NOW)


class GraphConflictModel(Base):
    """知识冲突：保留双方 claim 与 evidence，不静默删除。"""

    __tablename__ = "graph_conflicts"
    __table_args__ = (
        CheckConstraint(
            "conflict_type IN ('definition_conflict','fact_conflict','version_conflict',"
            "'scope_conflict','outdated_information')",
            name="ck_graph_conflict_type",
        ),
        CheckConstraint("status IN ('open','resolving','resolved')", name="ck_graph_conflict_status"),
        Index("ix_graph_conflict_owner_graph", "owner", "graph_id"),
        Index("ix_graph_conflict_node", "node_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(160), nullable=False, unique=True, index=True)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False)
    node_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("graph_nodes.id", ondelete="CASCADE"), nullable=False
    )
    conflict_type: Mapped[str] = mapped_column(String(32), nullable=False)
    claim_a: Mapped[str] = mapped_column(Text, nullable=False)
    claim_b: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_a: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    evidence_b: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=TIMESTAMP_NOW)
