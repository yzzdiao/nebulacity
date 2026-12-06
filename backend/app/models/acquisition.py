"""M4.3 新增 3 个实体：AcquisitionJob / SourceChunk / KnowledgeEvidence。

复用既有 `LearningSourceModel`（learning_sources）作为来源真源，不建重复表。
级联策略见 M4.3-PLAN.md §7；所有 CHECK 在 DB 层锁取值域。
约束命名规划：
- uq_acq_job_owner_idem (owner, idempotency_key)
- ck_acq_job_status / ck_acq_job_attempt
- uq_source_chunk_source_hash (source_id, content_hash)
- uq_source_chunk_source_ordinal (source_id, ordinal)
- ck_source_chunk_ordinal
- uq_evidence_job_claim_chunk (job_id, claim_hash, chunk_id)
- ck_evidence_status / ck_evidence_trust / ck_evidence_confidence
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

from .entities import TIMESTAMP_NOW, _new_uuid  # 复用 UUID 生成与 TIMESTAMP_NOW


class AcquisitionJobModel(Base):
    """知识获取任务：轻量 DB 任务状态（不引入 Celery/Redis）。"""

    __tablename__ = "acquisition_jobs"
    __table_args__ = (
        UniqueConstraint("owner", "idempotency_key", name="uq_acq_job_owner_idem"),
        CheckConstraint(
            "status IN ('pending','running','completed','failed','cancelled')",
            name="ck_acq_job_status",
        ),
        CheckConstraint("attempt >= 0 AND max_attempts >= 1", name="ck_acq_job_attempt"),
        Index("ix_acq_job_owner_status", "owner", "status"),
        Index("ix_acq_job_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    knowledge_node_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("knowledge_nodes.id", ondelete="RESTRICT"), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # M4.5：grounding 结果（每个 claim 一条）是 job 级派生数据 —— 它由全部证据
    # 共同算出，不属于任何单条 Evidence，也不该拆成一张只增不改的表。
    # 存 JSONB 而不是新表：它只在 job 完成时写一次、按 job 整体读，
    # 没有独立查询需求，单列比一张 5 列的关联表更省事也更好回滚。
    groundings: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    processing_version: Mapped[str] = mapped_column(String(32), nullable=False, default="m4.3.v1")
    discovery_mode: Mapped[str] = mapped_column(String(64), nullable=False, default="mock")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW, onupdate=TIMESTAMP_NOW
    )


class SourceChunkModel(Base):
    """切分后的内容块：稳定 ID（slug）+ 内容 Hash 去重 + 定位信息。"""

    __tablename__ = "source_chunks"
    __table_args__ = (
        UniqueConstraint("source_id", "content_hash", name="uq_source_chunk_source_hash"),
        UniqueConstraint("source_id", "ordinal", name="uq_source_chunk_source_ordinal"),
        CheckConstraint("ordinal >= 0", name="ck_source_chunk_ordinal"),
        Index("ix_source_chunk_job", "job_id"),
        Index("ix_source_chunk_source", "source_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("acquisition_jobs.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("learning_sources.id", ondelete="CASCADE"), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    section_path: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    heading_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    block_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    token_estimate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processing_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


class KnowledgeEvidenceModel(Base):
    """已验证证据。Source 用 RESTRICT：来源删除前必须先删证据。"""

    __tablename__ = "knowledge_evidence"
    __table_args__ = (
        UniqueConstraint("job_id", "claim_hash", "chunk_id", name="uq_evidence_job_claim_chunk"),
        CheckConstraint(
            "evidence_status IN ('supported','partially_supported','unsupported','conflicting')",
            name="ck_evidence_status",
        ),
        CheckConstraint("source_trust >= 0 AND source_trust <= 4", name="ck_evidence_trust"),
        CheckConstraint(
            "claim_confidence IN ('low','medium','high')", name="ck_evidence_confidence"
        ),
        CheckConstraint("stance IN ('support','refute','neutral')", name="ck_evidence_stance"),
        Index("ix_evidence_job", "job_id"),
        Index("ix_evidence_source", "source_id"),
        Index("ix_evidence_status", "evidence_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(96), nullable=False, unique=True, index=True)
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("acquisition_jobs.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("learning_sources.id", ondelete="RESTRICT"), nullable=False
    )
    chunk_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("source_chunks.id", ondelete="CASCADE"), nullable=False
    )
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    claim_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    quotes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    evidence_status: Mapped[str] = mapped_column(String(24), nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(24), nullable=False, default="direct")
    stance: Mapped[str] = mapped_column(String(16), nullable=False, default="neutral")
    source_trust: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    trust_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    claim_confidence: Mapped[str] = mapped_column(String(16), nullable=False, default="low")
    location: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    source_version: Mapped[str] = mapped_column(String(32), nullable=False, default="m4.3.v1")
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


__all__ = ["AcquisitionJobModel", "KnowledgeEvidenceModel", "SourceChunkModel"]
