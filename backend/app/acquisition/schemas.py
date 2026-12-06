"""M4.3 全部 DTO（camelCase 输出，与 M4.1/M4.2 同构）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from app.schemas._base import CamelModel

SourceType = Literal[
    "web_search", "official_docs", "academic", "user_upload", "manual_url", "mock"
]
JobStatus = Literal["pending", "running", "completed", "failed", "cancelled"]
EvidenceStatus = Literal["supported", "partially_supported", "unsupported", "conflicting"]
EvidenceType = Literal["direct", "paraphrase", "inference"]
ClaimConfidence = Literal["low", "medium", "high"]


class SourceCandidateSchema(CamelModel):
    """发现阶段产出。摘要只是线索，不是证据。"""

    title: str = Field(min_length=1, max_length=512)
    url: str = Field(min_length=1, max_length=2048)
    domain: str = Field(min_length=1, max_length=256)
    snippet: str = Field(default="", max_length=2000)
    published_at: datetime | None = None
    discovered_at: datetime | None = None
    source_type: SourceType = "web_search"
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("url")
    @classmethod
    def _url_scheme(cls, v: str) -> str:
        if not v.startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")
        return v


class FetchResultSchema(CamelModel):
    """抓取产出。失败时 content 为空、fetch_error 非空。"""

    url: str
    final_url: str
    http_status: int | None = None
    content_type: str = ""
    encoding: str = ""
    title: str = ""
    content: str = ""
    sections: list[dict[str, Any]] = Field(default_factory=list)
    published_at: datetime | None = None
    fetched_at: datetime
    fetch_error: str = ""
    fetch_error_code: str = ""
    bytes_read: int = 0


class ParsedDocumentSchema(CamelModel):
    """统一文档内容模型。网页与文件都归一到此形状。"""

    source_id: str = ""
    title: str = ""
    sections: list[dict[str, Any]] = Field(default_factory=list)
    plain_text: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChunkSchema(CamelModel):
    """切分产出。chunk_id 稳定，可被引擎按 ID 引用。"""

    chunk_id: str
    source_id: str
    ordinal: int = Field(ge=0)
    content: str
    content_hash: str
    section_path: list[str] = Field(default_factory=list)
    heading_level: int | None = None
    block_index: int = 0
    page: int | None = None
    char_start: int = 0
    char_end: int = 0
    token_estimate: int = 0
    processing_version: str


class EvidenceCandidateSchema(CamelModel):
    """模型产出（候选）。经 verifier 验证后才成为 KnowledgeEvidence。"""

    claim: str = Field(min_length=2, max_length=500)
    explanation: str = Field(default="", max_length=2000)
    evidence_quotes: list[str] = Field(default_factory=list, max_length=8)
    source_id: str
    chunk_id: str
    location: dict[str, Any] = Field(default_factory=dict)
    evidence_type: EvidenceType = "direct"


class VerificationIssueSchema(CamelModel):
    code: str
    path: str
    message: str


class VerifiedEvidenceSchema(CamelModel):
    candidate: EvidenceCandidateSchema
    source_trust: int
    trust_reason: str
    stance: Literal["support", "refute", "neutral"] = "neutral"
    verified_quotes: list[str] = Field(default_factory=list)


class GroundingResultSchema(CamelModel):
    claim: str
    evidence_status: EvidenceStatus
    claim_confidence: ClaimConfidence
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)
    conflicting_evidence_ids: list[str] = Field(default_factory=list)


class CreateAcquisitionRequest(CamelModel):
    goal: str = Field(min_length=2, max_length=1000)
    knowledge_node_id: str | None = Field(default=None, max_length=96)
    idempotency_key: str | None = Field(default=None, max_length=64)
    preferred_focus: str | None = Field(default=None, max_length=256)
    # 手动 URL：走 SSRF 防护；不填则用 Mock Discovery。
    manual_urls: list[str] = Field(default_factory=list, max_length=10)
    # 上传文件内容（json 传文本；PDF/DOCX 走文件端点扩展位）。
    uploaded_text: str | None = Field(default=None, max_length=5 * 1024 * 1024)
    uploaded_filename: str | None = Field(default=None, max_length=255)


class JobSummarySchema(CamelModel):
    job_id: str
    status: JobStatus
    stage: str
    goal: str
    attempt: int
    max_attempts: int
    error_code: str | None = None
    error_message: str | None = None
    discovery_mode: str
    created_at: datetime
    updated_at: datetime


class JobDetailSchema(JobSummarySchema):
    knowledge_node_id: str | None = None
    idempotency_key: str | None = None
    result_summary: dict[str, Any] = Field(default_factory=dict)
    owner: str
    processing_version: str


class CreateJobResponse(CamelModel):
    job_id: str
    status: JobStatus
    reused: bool
    discovery_mode: str


class PageParams(CamelModel):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class SourceDetailSchema(CamelModel):
    source_id: str
    job_id: str
    title: str
    url: str
    final_url: str
    domain: str
    source_type: str
    trust: int
    trust_reason: str
    fetch_error: str
    fetch_error_code: str
    created_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvidenceDetailSchema(CamelModel):
    evidence_id: str
    job_id: str
    claim: str
    explanation: str
    quotes: list[str]
    chunk_id: str
    source_id: str
    location: dict[str, Any]
    evidence_type: str
    evidence_status: str
    source_trust: int
    trust_reason: str
    stance: str
    claim_confidence: str
    created_at: datetime


__all__ = [
    "ChunkSchema",
    "ClaimConfidence",
    "CreateAcquisitionRequest",
    "CreateJobResponse",
    "EvidenceCandidateSchema",
    "EvidenceDetailSchema",
    "EvidenceStatus",
    "EvidenceType",
    "FetchResultSchema",
    "GroundingResultSchema",
    "JobDetailSchema",
    "JobStatus",
    "JobSummarySchema",
    "PageParams",
    "ParsedDocumentSchema",
    "SourceCandidateSchema",
    "SourceDetailSchema",
    "SourceType",
    "VerificationIssueSchema",
    "VerifiedEvidenceSchema",
]
