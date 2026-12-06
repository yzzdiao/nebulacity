"""Acquisition Store：内存实现 + PG 实现共用同一 Protocol。

内存实现是**测试与本地 Mock 后端的主力**，进程级单例（与 M4.2 PlanDraftStore 同款），
跨请求存活。PG 实现走 UoW，保证任务状态与业务写入同一事务。

**M4.5 改动：为什么多了 `AcquisitionStorePort`**。M4.4 的 `GraphService` 直接
`from app.acquisition.store import InMemoryAcquisitionStore` 并把它写进构造签名，
这等于「图谱模块编译期依赖采集模块的具体实现」——换 PG 实现就得改 M4.4 的代码，
而 M4.5 §5 明确要求「模块间经 Service/Repository 边界，不许共享 Python 对象作
唯一传递方式」。Protocol 把这条边变成**结构化契约**：只要方法形状对，实现随便换。

**为什么新加三个方法（`job_owner` / `next_evidence_slug` / `update_evidence_status`）**：
M4.3 的 worker 曾经直接摸 `store._jobs[...]` 与 `store._evidences[...]`。私有字段
访问在内存实现里「碰巧能跑」，换成 PG 实现就彻底失效 —— 这是 M4.5.2 要求
「状态更新必须持久化」时暴露出来的真问题，补成公开方法而不是让 worker 拿到 PG
也能继续摸私有结构。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Iterable, Protocol, runtime_checkable

from app.acquisition.exceptions import AcquisitionConflictError, AcquisitionNotFoundError
from app.acquisition.schemas import (
    ChunkSchema,
    EvidenceDetailSchema,
    GroundingResultSchema,
    JobDetailSchema,
    JobStatus,
    JobSummarySchema,
    SourceDetailSchema,
)
from app.acquisition.schemas import SourceCandidateSchema


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class StoredJob:
    slug: str
    owner: str
    status: JobStatus
    goal: str
    stage: str = ""
    knowledge_node_id: str | None = None
    idempotency_key: str = ""
    attempt: int = 0
    max_attempts: int = 3
    error_code: str | None = None
    error_message: str | None = None
    result_summary: dict[str, Any] = field(default_factory=dict)
    processing_version: str = "m4.3.v1"
    discovery_mode: str = "mock"
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def summary(self) -> JobSummarySchema:
        return JobSummarySchema(
            job_id=self.slug, status=self.status, stage=self.stage, goal=self.goal,
            attempt=self.attempt, max_attempts=self.max_attempts,
            error_code=self.error_code, error_message=self.error_message,
            discovery_mode=self.discovery_mode,
            created_at=datetime.fromisoformat(self.created_at),
            updated_at=datetime.fromisoformat(self.updated_at),
        )

    def detail(self) -> JobDetailSchema:
        return JobDetailSchema(
            **self.summary().model_dump(),
            knowledge_node_id=self.knowledge_node_id,
            idempotency_key=self.idempotency_key,
            result_summary=self.result_summary,
            owner=self.owner,
            processing_version=self.processing_version,
        )


@dataclass(slots=True)
class StoredSource:
    slug: str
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
    created_at: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def detail(self) -> SourceDetailSchema:
        return SourceDetailSchema(
            source_id=self.slug, job_id=self.job_id, title=self.title, url=self.url,
            final_url=self.final_url, domain=self.domain, source_type=self.source_type,
            trust=self.trust, trust_reason=self.trust_reason, fetch_error=self.fetch_error,
            fetch_error_code=self.fetch_error_code,
            created_at=datetime.fromisoformat(self.created_at), metadata=self.metadata,
        )


@dataclass(slots=True)
class StoredEvidence:
    slug: str
    job_id: str
    source_id: str
    chunk_id: str
    claim: str
    explanation: str
    quotes: list[str]
    evidence_status: str
    evidence_type: str
    stance: str
    source_trust: int
    trust_reason: str
    claim_confidence: str
    location: dict[str, Any]
    source_version: str
    fetched_at: str | None
    created_at: str

    def detail(self) -> EvidenceDetailSchema:
        return EvidenceDetailSchema(
            evidence_id=self.slug, job_id=self.job_id, claim=self.claim,
            explanation=self.explanation, quotes=self.quotes, chunk_id=self.chunk_id,
            source_id=self.source_id, location=self.location, evidence_type=self.evidence_type,
            evidence_status=self.evidence_status, source_trust=self.source_trust,
            trust_reason=self.trust_reason, stance=self.stance,
            claim_confidence=self.claim_confidence,
            created_at=datetime.fromisoformat(self.created_at),
        )


@runtime_checkable
class AcquisitionStorePort(Protocol):
    """采集存储的结构化契约。

    只声明**跨模块会被用到**的方法：M4.4 需要读 job/证据，worker 需要写状态。
    内部的便捷方法（`_next` 之类）刻意不进 Protocol —— 进了就等于把实现细节
    写进契约，将来换实现还得改所有调用方。

    `runtime_checkable` 让它能被 `isinstance` 用来做装配期自检（我在这里不做
    鸭子类型盲信：PG 版漏实现一个方法，应该在启动时就报错，而不是等跑到
    某个分支才 AttributeError）。
    """

    def acquire_job(
        self,
        *,
        owner: str,
        goal: str,
        idempotency_key: str,
        knowledge_node_id: str | None,
        discovery_mode: str,
    ) -> tuple[StoredJob, bool]: ...

    def transition(
        self,
        job_id: str,
        *,
        status: JobStatus,
        stage: str = "",
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> StoredJob: ...

    def increment_attempt(self, job_id: str) -> StoredJob: ...

    def set_summary(self, job_id: str, summary: dict[str, Any]) -> None: ...

    def get_job(self, job_id: str, *, owner: str) -> StoredJob: ...

    def job_owner(self, job_id: str) -> str: ...

    def list_jobs(
        self, *, owner: str, limit: int, offset: int
    ) -> list[JobSummarySchema]: ...

    def list_orphan_jobs(self, *, limit: int = 200) -> list[StoredJob]: ...

    def add_source(
        self,
        job_id: str,
        *,
        candidate: SourceCandidateSchema,
        trust: int,
        trust_reason: str,
    ) -> StoredSource: ...

    def update_source_fetch(
        self,
        source_id: str,
        *,
        final_url: str,
        fetch_error: str,
        fetch_error_code: str,
        metadata: dict[str, Any],
    ) -> StoredSource: ...

    def get_source(self, source_id: str, *, owner: str) -> StoredSource: ...

    def list_job_sources(
        self, job_id: str, *, owner: str, limit: int, offset: int
    ) -> list[SourceDetailSchema]: ...

    def add_chunks(
        self, job_id: str, source_id: str, chunks: list[ChunkSchema]
    ) -> list[ChunkSchema]: ...

    def list_source_chunks(
        self, source_id: str, *, owner: str, limit: int, offset: int
    ) -> list[ChunkSchema]: ...

    def next_evidence_slug(self) -> str: ...

    def add_evidence(self, job_id: str, evidence: StoredEvidence) -> StoredEvidence: ...

    def get_evidence(self, evidence_id: str, *, owner: str) -> StoredEvidence: ...

    def list_job_evidence(
        self, job_id: str, *, owner: str | None = None
    ) -> list[StoredEvidence]: ...

    def update_evidence_status(
        self, evidence_id: str, *, evidence_status: str, claim_confidence: str
    ) -> StoredEvidence: ...

    def set_groundings(
        self, job_id: str, groundings: list[GroundingResultSchema]
    ) -> None: ...

    def get_groundings(
        self, job_id: str, *, owner: str
    ) -> list[GroundingResultSchema]: ...

    def clear(self) -> None: ...


class InMemoryAcquisitionStore:
    """线程安全内存存储。所有查询强制带 owner，跨 owner 与不存在同响应。"""

    def __init__(self) -> None:
        self._lock = RLock()
        self._jobs: dict[str, StoredJob] = {}
        self._sources: dict[str, StoredSource] = {}
        self._chunks: dict[str, ChunkSchema] = {}
        self._source_chunks: dict[str, list[str]] = {}
        self._job_sources: dict[str, list[str]] = {}
        self._evidences: dict[str, StoredEvidence] = {}
        self._job_evidence: dict[str, list[str]] = {}
        self._job_groundings: dict[str, list[GroundingResultSchema]] = {}
        self._counter = 0

    def _next(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}-{self._counter:08x}"

    def clear(self) -> None:
        with self._lock:
            self._jobs.clear()
            self._sources.clear()
            self._chunks.clear()
            self._source_chunks.clear()
            self._job_sources.clear()
            self._evidences.clear()
            self._job_evidence.clear()
            self._job_groundings.clear()

    def acquire_job(
        self,
        *,
        owner: str,
        goal: str,
        idempotency_key: str,
        knowledge_node_id: str | None,
        discovery_mode: str,
    ) -> tuple[StoredJob, bool]:
        """查幂等 + 创建在同一把锁内（M4.2 并发踩坑的教训）。"""
        with self._lock:
            for job in self._jobs.values():
                if job.owner == owner and job.idempotency_key == idempotency_key:
                    return job, True
            job = StoredJob(
                slug=self._next("job"),
                owner=owner,
                status="pending",
                goal=goal,
                idempotency_key=idempotency_key,
                knowledge_node_id=knowledge_node_id,
                discovery_mode=discovery_mode,
            )
            self._jobs[job.slug] = job
            return job, False

    def transition(self, job_id: str, *, status: JobStatus, stage: str = "", error_code: str | None = None, error_message: str | None = None) -> StoredJob:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise AcquisitionNotFoundError("acquisition job", job_id)
            job.status = status
            job.stage = stage or job.stage
            job.error_code = error_code
            job.error_message = error_message
            job.updated_at = _now()
            return job

    def increment_attempt(self, job_id: str) -> StoredJob:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise AcquisitionNotFoundError("acquisition job", job_id)
            job.attempt += 1
            job.updated_at = _now()
            return job

    def set_summary(self, job_id: str, summary: dict[str, Any]) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise AcquisitionNotFoundError("acquisition job", job_id)
            job.result_summary = summary
            job.updated_at = _now()

    def get_job(self, job_id: str, *, owner: str) -> StoredJob:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.owner != owner:
                raise AcquisitionNotFoundError("acquisition job", job_id)
            return job

    def list_jobs(self, *, owner: str, limit: int, offset: int) -> list[JobSummarySchema]:
        with self._lock:
            jobs = [j for j in self._jobs.values() if j.owner == owner]
            jobs.sort(key=lambda j: j.created_at, reverse=True)
            return [j.summary() for j in jobs[offset:offset + limit]]

    def list_orphan_jobs(self, *, limit: int = 200) -> list[StoredJob]:
        """启动恢复用：跨 owner 取 `pending` / `running` 两个非终态。

        恢复是系统级动作，不属于某个用户，所以这里刻意不带 owner 过滤；它只
        被 lifespan 调用一次，不进任何请求路径。
        """
        with self._lock:
            jobs = [j for j in self._jobs.values() if j.status in ("pending", "running")]
            jobs.sort(key=lambda j: j.created_at)
            return jobs[:limit]

    def add_source(self, job_id: str, *, candidate: SourceCandidateSchema, trust: int, trust_reason: str) -> StoredSource:
        with self._lock:
            source = StoredSource(
                slug=self._next("src"), job_id=job_id,
                title=candidate.title, url=candidate.url,
                final_url=candidate.url, domain=candidate.domain,
                source_type=candidate.source_type, trust=trust, trust_reason=trust_reason,
                fetch_error="", fetch_error_code="", created_at=_now(),
                metadata=dict(candidate.metadata),
            )
            self._sources[source.slug] = source
            self._job_sources.setdefault(job_id, []).append(source.slug)
            return source

    def update_source_fetch(self, source_id: str, *, final_url: str, fetch_error: str, fetch_error_code: str, metadata: dict[str, Any]) -> StoredSource:
        with self._lock:
            source = self._sources.get(source_id)
            if source is None:
                raise AcquisitionNotFoundError("source", source_id)
            source.final_url = final_url
            source.fetch_error = fetch_error
            source.fetch_error_code = fetch_error_code
            source.metadata.update(metadata)
            return source

    def get_source(self, source_id: str, *, owner: str) -> StoredSource:
        with self._lock:
            source = self._sources.get(source_id)
            if source is None:
                raise AcquisitionNotFoundError("source", source_id)
            job = self._jobs.get(source.job_id)
            if job is None or job.owner != owner:
                raise AcquisitionNotFoundError("source", source_id)
            return source

    def list_job_sources(self, job_id: str, *, owner: str, limit: int, offset: int) -> list[SourceDetailSchema]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.owner != owner:
                raise AcquisitionNotFoundError("acquisition job", job_id)
            ids = self._job_sources.get(job_id, [])[offset:offset + limit]
            return [self._sources[i].detail() for i in ids if i in self._sources]

    def add_chunks(self, job_id: str, source_id: str, chunks: list[ChunkSchema]) -> list[ChunkSchema]:
        with self._lock:
            saved: list[ChunkSchema] = []
            for chunk in chunks:
                if chunk.source_id != source_id:
                    raise ValueError("chunk.source_id mismatch")
                self._chunks[chunk.chunk_id] = chunk
                self._source_chunks.setdefault(source_id, []).append(chunk.chunk_id)
                saved.append(chunk)
            return saved

    def list_source_chunks(self, source_id: str, *, owner: str, limit: int, offset: int) -> list[ChunkSchema]:
        with self._lock:
            source = self._sources.get(source_id)
            if source is None:
                raise AcquisitionNotFoundError("source", source_id)
            job = self._jobs.get(source.job_id)
            if job is None or job.owner != owner:
                raise AcquisitionNotFoundError("source", source_id)
            ids = self._source_chunks.get(source_id, [])[offset:offset + limit]
            return [self._chunks[i] for i in ids if i in self._chunks]

    def add_evidence(self, job_id: str, evidence: StoredEvidence) -> StoredEvidence:
        with self._lock:
            self._evidences[evidence.slug] = evidence
            self._job_evidence.setdefault(job_id, []).append(evidence.slug)
            return evidence

    def get_evidence(self, evidence_id: str, *, owner: str) -> StoredEvidence:
        with self._lock:
            ev = self._evidences.get(evidence_id)
            if ev is None:
                raise AcquisitionNotFoundError("knowledge evidence", evidence_id)
            job = self._jobs.get(ev.job_id)
            if job is None or job.owner != owner:
                raise AcquisitionNotFoundError("knowledge evidence", evidence_id)
            return ev

    def list_job_evidence(self, job_id: str, *, owner: str | None = None) -> list[StoredEvidence]:
        """按 job 列证据。传 owner 时先校验该 job 归属。

        `owner` 默认 None 是为了不破坏 M4.3 已有调用点（worker 内部按 job 取，
        它刚查过 owner）。跨模块调用（M4.4）**必须**传 owner —— 否则拿到别人的
        证据批量引用是可能的。
        """
        with self._lock:
            if owner is not None:
                job = self._jobs.get(job_id)
                if job is None or job.owner != owner:
                    raise AcquisitionNotFoundError("acquisition job", job_id)
            return [self._evidences[i] for i in self._job_evidence.get(job_id, []) if i in self._evidences]

    # --------------------------------------------------- M4.5 边界方法

    def job_owner(self, job_id: str) -> str:
        """取 job 的 owner。worker 用它替代曾经的 `store._jobs[id].owner`。"""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise AcquisitionNotFoundError("acquisition job", job_id)
            return job.owner

    def next_evidence_slug(self) -> str:
        """预分配一个证据 slug。worker 用它替代曾经的 `store._next("evd")`。"""
        with self._lock:
            return self._next("evd")

    def update_evidence_status(
        self, evidence_id: str, *, evidence_status: str, claim_confidence: str
    ) -> StoredEvidence:
        """回填 grounding 结果。替代曾经的 `store._evidences[slug] = ...`。

        grounding 是在证据落库之后才算出来的（要拿到全部证据才能判断冲突），
        所以必须有这一步「先插后改」。PG 实现里它是一条 UPDATE。
        """
        with self._lock:
            ev = self._evidences.get(evidence_id)
            if ev is None:
                raise AcquisitionNotFoundError("knowledge evidence", evidence_id)
            ev.evidence_status = evidence_status
            ev.claim_confidence = claim_confidence
            return ev

    def set_groundings(self, job_id: str, groundings: list[GroundingResultSchema]) -> None:
        with self._lock:
            self._job_groundings[job_id] = groundings

    def get_groundings(self, job_id: str, *, owner: str) -> list[GroundingResultSchema]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.owner != owner:
                raise AcquisitionNotFoundError("acquisition job", job_id)
            return list(self._job_groundings.get(job_id, []))


__all__ = [
    "AcquisitionStorePort",
    "InMemoryAcquisitionStore",
    "StoredEvidence",
    "StoredJob",
    "StoredSource",
]
