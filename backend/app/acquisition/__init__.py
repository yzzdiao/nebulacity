"""M4.3 知识获取与证据引擎。

分层：discovery → fetching/files → chunking → evidence → grounding → worker/service。
所有外部内容按**不可信数据**处理；本包不直接写库（持久化在另层适配）。
"""
from __future__ import annotations

from app.acquisition.exceptions import (
    AcquisitionConflictError,
    AcquisitionError,
    AcquisitionNotFoundError,
    AcquisitionStateError,
    AcquisitionValidationError,
    FetchError,
    FailureKind,
    ParserUnavailableError,
    SSRFBlockedError,
)
from app.acquisition.schemas import (
    ChunkSchema,
    CreateAcquisitionRequest,
    CreateJobResponse,
    EvidenceDetailSchema,
    GroundingResultSchema,
    JobDetailSchema,
    JobStatus,
    JobSummarySchema,
    SourceDetailSchema,
)

__all__ = [
    "AcquisitionConflictError",
    "AcquisitionError",
    "AcquisitionNotFoundError",
    "AcquisitionStateError",
    "AcquisitionValidationError",
    "ChunkSchema",
    "CreateAcquisitionRequest",
    "CreateJobResponse",
    "EvidenceDetailSchema",
    "FailureKind",
    "FetchError",
    "GroundingResultSchema",
    "JobDetailSchema",
    "JobStatus",
    "JobSummarySchema",
    "ParserUnavailableError",
    "SSRFBlockedError",
    "SourceDetailSchema",
]
