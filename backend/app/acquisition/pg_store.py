"""M4.5.2：采集链路的 PostgreSQL 实现。

与 `InMemoryAcquisitionStore` **实现同一份 `AcquisitionStorePort`**，签名一致、
异常一致（`AcquisitionNotFoundError` / `AcquisitionConflictError`），所以
`AcquisitionService` / `AcquisitionWorker` 完全不知道自己跑在哪种后端上。

### 每次调用一个短事务

Store 不做跨调用的长事务：worker 的流水线可能跑几分钟，把所有步骤裹进一个事务
意味着抓取超时会把整条链路锁死。这里的粒度是「一次状态变化一个事务」，与 §4
「状态更新必须持久化」一致 —— 进程在任意时刻被杀，已提交的状态就是真的状态。
需要多步原子性的地方（commit 图谱）在别处用显式 UoW。

### Session 从哪来

worker 跑在 `asyncio.create_task` 里，早就不在请求生命周期内，所以这里持
**session factory** 而不是 Session。默认取 `get_session_factory()`（与 M3 后端
同一套 Engine 缓存），测试可以注入 `get_test_session_factory()`。
"""
from __future__ import annotations

import uuid
from typing import Any, Callable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.acquisition.exceptions import AcquisitionNotFoundError
from app.acquisition.repository import (
    AcquisitionRepository,
    to_chunk,
    to_evidence,
    to_groundings,
    to_job,
    to_source,
)
from app.acquisition.schemas import (
    ChunkSchema,
    GroundingResultSchema,
    JobStatus,
    JobSummarySchema,
    SourceCandidateSchema,
    SourceDetailSchema,
)
from app.acquisition.store import StoredEvidence, StoredJob, StoredSource
from app.core.uow import unit_of_work
from app.models.acquisition import AcquisitionJobModel, KnowledgeEvidenceModel, SourceChunkModel
from app.models.entities import LearningSourceModel


class PgAcquisitionStore:
    """采集链路 PG 实现。所有查询带 owner，跨 owner 与不存在同响应。"""

    def __init__(self, session_factory: Callable[[], Session] | None = None) -> None:
        self._session_factory = session_factory or _default_factory()

    # ------------------------------------------------------------- 内部

    def _uow(self):
        return unit_of_work(self._session_factory())

    def _job_or_404(self, repo: AcquisitionRepository, slug: str, *, owner: str | None) -> AcquisitionJobModel:
        model = repo.find_job_by_slug(slug, owner=owner)
        if model is None:
            raise AcquisitionNotFoundError("acquisition job", slug)
        return model

    def _source_or_404(
        self, repo: AcquisitionRepository, slug: str, *, owner: str
    ) -> tuple[LearningSourceModel, AcquisitionJobModel]:
        """来源归属挂在 job 上（M3.2 的 learning_sources 自己没有 owner 语义）。"""
        source = repo.find_source_by_slug(slug)
        if source is None:
            raise AcquisitionNotFoundError("source", slug)
        job = self._job_by_uuid(repo, source.job_id)
        if job is None or job.owner != owner:
            raise AcquisitionNotFoundError("source", slug)
        return source, job

    @staticmethod
    def _job_by_uuid(repo: AcquisitionRepository, job_id: uuid.UUID | None) -> AcquisitionJobModel | None:
        if job_id is None:
            return None
        return repo.session.get(AcquisitionJobModel, job_id)

    # --------------------------------------------------------------- job

    def acquire_job(
        self,
        *,
        owner: str,
        goal: str,
        idempotency_key: str,
        knowledge_node_id: str | None,
        discovery_mode: str,
    ) -> tuple[StoredJob, bool]:
        """查幂等 + 创建在**同一事务**内。

        M4.2 内存版用 RLock 解决并发双建；PG 版靠 `(owner, idempotency_key)`
        UNIQUE 约束 —— 两个人同时插，一个成功一个撞约束回滚，然后再查一次
        就能拿到对方建的那行。这里是「先查后插」的乐观路径，撞了由
        `AcquisitionConflictError` 兜底（service 层会重试读）。
        """
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            existing = repo.find_job_by_idempotency(owner=owner, key=idempotency_key)
            if existing is not None:
                return to_job(existing), True
            model = repo.create_job(
                slug=repo.next_job_slug(),
                owner=owner,
                goal=goal,
                idempotency_key=idempotency_key,
                knowledge_node_id=knowledge_node_id,
                discovery_mode=discovery_mode,
            )
            job = to_job(model)
        return job, False

    def transition(
        self,
        job_id: str,
        *,
        status: JobStatus,
        stage: str = "",
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> StoredJob:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            model = self._job_or_404(repo, job_id, owner=None)
            model.status = status
            if stage:
                model.stage = stage
            model.error_code = error_code
            model.error_message = error_message
            uow.session.flush()
            job = to_job(model)
        return job

    def increment_attempt(self, job_id: str) -> StoredJob:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            model = self._job_or_404(repo, job_id, owner=None)
            model.attempt += 1
            uow.session.flush()
            job = to_job(model)
        return job

    def set_summary(self, job_id: str, summary: dict[str, Any]) -> None:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            model = self._job_or_404(repo, job_id, owner=None)
            model.result_summary = dict(summary)
            uow.session.flush()

    def get_job(self, job_id: str, *, owner: str) -> StoredJob:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            return to_job(self._job_or_404(repo, job_id, owner=owner))

    def job_owner(self, job_id: str) -> str:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            return self._job_or_404(repo, job_id, owner=None).owner

    def list_jobs(self, *, owner: str, limit: int, offset: int) -> list[JobSummarySchema]:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            rows = repo.list_jobs(owner=owner, limit=limit, offset=offset)
            return [to_job(row).summary() for row in rows]

    def list_orphan_jobs(self, *, limit: int = 200) -> list[StoredJob]:
        """启动恢复用：跨 owner 取 `pending` / `running`（§4 状态恢复策略）。

        恢复是系统级动作、不属于某个用户，因此这里不带 owner 过滤 —— 它只在
        lifespan 里调一次，不进任何请求路径。`completed` / `failed` / `cancelled`
        都是终态，恢复时一律不动。
        """
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            return [to_job(row) for row in repo.list_recoverable_jobs(limit=limit)]

    # ------------------------------------------------------------ source

    def add_source(
        self,
        job_id: str,
        *,
        candidate: SourceCandidateSchema,
        trust: int,
        trust_reason: str,
    ) -> StoredSource:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            job = self._job_or_404(repo, job_id, owner=None)
            model = repo.create_source(
                slug=repo.next_source_slug(),
                job=job,
                candidate=candidate,
                trust=trust,
                trust_reason=trust_reason,
            )
            source = to_source(model)
        return source

    def update_source_fetch(
        self,
        source_id: str,
        *,
        final_url: str,
        fetch_error: str,
        fetch_error_code: str,
        metadata: dict[str, Any],
    ) -> StoredSource:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            model = repo.find_source_by_slug(source_id)
            if model is None:
                raise AcquisitionNotFoundError("source", source_id)
            model.final_url = final_url or model.final_url
            model.fetch_error = fetch_error
            model.fetch_error_code = fetch_error_code
            merged = dict(model.metadata_json or {})
            merged.update(metadata)
            model.metadata_json = merged
            if http_status := metadata.get("http_status"):
                model.http_status = int(http_status)
            if content_type := metadata.get("content_type"):
                model.content_type = str(content_type)[:128]
            uow.session.flush()
            source = to_source(model)
        return source

    def get_source(self, source_id: str, *, owner: str) -> StoredSource:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            source, _job = self._source_or_404(repo, source_id, owner=owner)
            return to_source(source)

    def list_job_sources(
        self, job_id: str, *, owner: str, limit: int, offset: int
    ) -> list[SourceDetailSchema]:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            job = self._job_or_404(repo, job_id, owner=owner)
            rows = repo.list_job_sources(job.id, limit=limit, offset=offset)
            return [to_source(row).detail() for row in rows]

    # ------------------------------------------------------------- chunk

    def add_chunks(
        self, job_id: str, source_id: str, chunks: list[ChunkSchema]
    ) -> list[ChunkSchema]:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            job = self._job_or_404(repo, job_id, owner=None)
            source = repo.find_source_by_slug(source_id)
            if source is None:
                raise AcquisitionNotFoundError("source", source_id)
            for chunk in chunks:
                if chunk.source_id and chunk.source_id != source_id:
                    raise ValueError("chunk.source_id mismatch")
            saved = repo.create_chunks(job=job, source=source, chunks=chunks)
            return [ChunkSchema(**{**chunk.model_dump(), "source_id": source_id}) for chunk in saved]

    def list_source_chunks(
        self, source_id: str, *, owner: str, limit: int, offset: int
    ) -> list[ChunkSchema]:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            source, _job = self._source_or_404(repo, source_id, owner=owner)
            rows = repo.list_source_chunks(source.id, limit=limit, offset=offset)
            out: list[ChunkSchema] = []
            for row in rows:
                chunk = to_chunk(row)
                chunk.source_id = source_id
                out.append(chunk)
            return out

    # ---------------------------------------------------------- evidence

    def next_evidence_slug(self) -> str:
        with self._uow() as uow:
            return AcquisitionRepository(uow.session).next_evidence_slug()

    def add_evidence(self, job_id: str, evidence: StoredEvidence) -> StoredEvidence:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            job = self._job_or_404(repo, job_id, owner=None)
            chunk = repo.find_chunk(evidence.chunk_id)
            source = repo.find_source_by_slug(evidence.source_id)
            model = repo.create_evidence(job=job, stored=evidence, chunk=chunk, source=source)
            stored = to_evidence(model, source_slug=evidence.source_id, chunk_slug=evidence.chunk_id)
            stored.job_id = job_id
        return stored

    def get_evidence(self, evidence_id: str, *, owner: str) -> StoredEvidence:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            model = repo.find_evidence_by_slug(evidence_id)
            if model is None:
                raise AcquisitionNotFoundError("knowledge evidence", evidence_id)
            job = self._job_by_uuid(repo, model.job_id)
            if job is None or job.owner != owner:
                raise AcquisitionNotFoundError("knowledge evidence", evidence_id)
            return self._evidence_out(repo, model, job)

    def list_job_evidence(
        self, job_id: str, *, owner: str | None = None
    ) -> list[StoredEvidence]:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            job = self._job_or_404(repo, job_id, owner=owner)
            rows = repo.list_job_evidence(job.id)
            return [self._evidence_out(repo, row, job) for row in rows]

    @staticmethod
    def _evidence_out(
        repo: AcquisitionRepository, model: KnowledgeEvidenceModel, job: AcquisitionJobModel
    ) -> StoredEvidence:
        source = repo.session.get(LearningSourceModel, model.source_id)
        chunk = repo.session.get(SourceChunkModel, model.chunk_id)
        stored = to_evidence(
            model,
            source_slug=(source.slug if source and source.slug else "") or "",
            chunk_slug=(chunk.slug if chunk else ""),
        )
        stored.job_id = job.slug
        return stored

    def update_evidence_status(
        self, evidence_id: str, *, evidence_status: str, claim_confidence: str
    ) -> StoredEvidence:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            model = repo.find_evidence_by_slug(evidence_id)
            if model is None:
                raise AcquisitionNotFoundError("knowledge evidence", evidence_id)
            model.evidence_status = evidence_status
            model.claim_confidence = claim_confidence
            uow.session.flush()
            job = self._job_by_uuid(repo, model.job_id)
            if job is None:
                raise AcquisitionNotFoundError("knowledge evidence", evidence_id)
            return self._evidence_out(repo, model, job)

    # --------------------------------------------------------- grounding

    def set_groundings(self, job_id: str, groundings: list[GroundingResultSchema]) -> None:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            model = self._job_or_404(repo, job_id, owner=None)
            model.groundings = [item.model_dump(mode="json") for item in groundings]
            uow.session.flush()

    def get_groundings(self, job_id: str, *, owner: str) -> list[GroundingResultSchema]:
        with self._uow() as uow:
            repo = AcquisitionRepository(uow.session)
            model = self._job_or_404(repo, job_id, owner=owner)
            return to_groundings(model)

    # ------------------------------------------------------------- 运维

    def clear(self) -> None:
        """只在测试里用：清空四张采集相关表。生产不该调用。

        删的是「采集产生」的行：`learning_sources` 只删挂 job 的那批，
        M3.2 手工挂节点的历史来源保持不动。
        """
        from sqlalchemy import delete

        with self._uow() as uow:
            session = uow.session
            session.execute(delete(KnowledgeEvidenceModel))
            session.execute(delete(SourceChunkModel))
            session.execute(delete(LearningSourceModel).where(LearningSourceModel.job_id.is_not(None)))
            session.execute(delete(AcquisitionJobModel))
            session.flush()


def _default_factory() -> Callable[[], Session]:
    from app.core.database import get_session_factory

    return get_session_factory()


__all__ = ["PgAcquisitionStore"]
