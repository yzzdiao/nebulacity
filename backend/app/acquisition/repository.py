"""M4.5.2：采集链路的 PG 仓储。

**这一层只做「行 ↔ 领域对象」的翻译，不做业务判断**。业务判断（状态机合法性、
幂等、重试上限）留在 `AcquisitionService`，与内存实现完全一致；这样两种后端
跑的是同一套规则，差异只在存储，测试才能拿同一批用例跑两遍。

### 为什么用 slug 而不是 UUID 作为业务键

M4.3 的 API 对外暴露的是 `job-00000001` / `src-00000002` / `evk-...` 这类 slug，
前端、测试、M4.4 的 `evidence_bindings` 全都按 slug 引用。DB 里有 UUID 主键，
但**对外一律用 slug**：UUID 是实现细节，换主键策略不该改调用方。仓储层负责
slug → 行 的定位，UUID 只在 FK 列里出现。

### `learning_sources` 的 owner 从哪来

M3.2 建这张表时只有「知识节点挂参考资料」的语义，没有归属概念（M4.5 §5 的
待修项）。M4.5 加了 `owner` / `job_id` 两列：采集产生的来源直接带 owner；
M3.2 的历史行 owner 落 `anonymous`、`job_id` 为 NULL，读时按「无归属」处理而
不是报错 —— 数据兼容优先于语义洁癖。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.acquisition.schemas import (
    ChunkSchema,
    GroundingResultSchema,
    JobStatus,
    SourceCandidateSchema,
)
from app.acquisition.store import StoredEvidence, StoredJob, StoredSource
from app.models.acquisition import (
    AcquisitionJobModel,
    KnowledgeEvidenceModel,
    SourceChunkModel,
)
from app.models.entities import LearningSourceModel


def _iso(value: datetime | str | None) -> str:
    """统一成 ISO 字符串 —— 领域 dataclass 用的是字符串时间（M4.3 如此）。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat(timespec="seconds")


def parse_node_id(value: str | None) -> uuid.UUID | None:
    """`knowledge_node_id` 在 API 是字符串、在 DB 是 UUID FK。

    非法值返回 None 而不是抛异常：M4.3 的请求体允许传任意 ≤96 字符的字符串，
    一个手写的节点标识不该让整个采集任务 500。关联不上就是关联不上，
    job 照跑 —— 这正是 §5 要求的「历史/非 UUID 标识要能兼容」。
    """
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


class AcquisitionRepository:
    """单 session 的采集仓储。事务边界归调用方的 UoW，这里只 flush。"""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------ job

    def find_job_by_slug(self, slug: str, *, owner: str | None = None) -> AcquisitionJobModel | None:
        stmt = select(AcquisitionJobModel).where(AcquisitionJobModel.slug == slug)
        if owner is not None:
            stmt = stmt.where(AcquisitionJobModel.owner == owner)
        return self.session.execute(stmt).scalar_one_or_none()

    def find_job_by_idempotency(self, *, owner: str, key: str) -> AcquisitionJobModel | None:
        stmt = select(AcquisitionJobModel).where(
            AcquisitionJobModel.owner == owner,
            AcquisitionJobModel.idempotency_key == key,
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def next_job_slug(self) -> str:
        """`job-{n:08x}`。取当前最大序号 + 1，不依赖连续性。

        `acquisition_jobs.slug` 有 UNIQUE 约束兜底：并发抢同一个号会撞约束而不是
        悄悄覆盖 —— 宁可让一个请求失败重试，也不能两行同 slug。
        """
        rows = self.session.execute(select(AcquisitionJobModel.slug)).scalars().all()
        return f"job-{_next_seq(rows):08x}"

    def create_job(
        self,
        *,
        slug: str,
        owner: str,
        goal: str,
        idempotency_key: str,
        knowledge_node_id: str | None,
        discovery_mode: str,
        processing_version: str = "m4.3.v1",
        max_attempts: int = 3,
    ) -> AcquisitionJobModel:
        model = AcquisitionJobModel(
            slug=slug,
            owner=owner,
            status="pending",
            goal=goal,
            idempotency_key=idempotency_key,
            knowledge_node_id=parse_node_id(knowledge_node_id),
            discovery_mode=discovery_mode,
            processing_version=processing_version,
            max_attempts=max_attempts,
            attempt=0,
            stage="",
            result_summary={},
            groundings=[],
        )
        self.session.add(model)
        self.session.flush()
        return model

    def list_jobs(self, *, owner: str, limit: int, offset: int) -> list[AcquisitionJobModel]:
        stmt = (
            select(AcquisitionJobModel)
            .where(AcquisitionJobModel.owner == owner)
            .order_by(AcquisitionJobModel.created_at.desc(), AcquisitionJobModel.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.execute(stmt).scalars().all())

    def list_recoverable_jobs(self, *, limit: int = 200) -> list[AcquisitionJobModel]:
        """启动恢复用：只取「进程死掉时没走完」的两个态。

        `pending` 是还没开始（可以重调度），`running` 是开始后进程没了（必须判定
        为中断）。`completed` / `failed` / `cancelled` 都是终态，重启时不该动 ——
        §4 明确要求「completed 不得无故重跑、cancelled 不继续」。
        """
        stmt = (
            select(AcquisitionJobModel)
            .where(AcquisitionJobModel.status.in_(("pending", "running")))
            .order_by(AcquisitionJobModel.created_at.asc())
            .limit(limit)
        )
        return list(self.session.execute(stmt).scalars().all())

    # --------------------------------------------------------- source

    def next_source_slug(self) -> str:
        rows = self.session.execute(
            select(LearningSourceModel.slug).where(LearningSourceModel.slug.is_not(None))
        ).scalars().all()
        return f"src-{_next_seq(rows):08x}"

    def create_source(
        self,
        *,
        slug: str,
        job: AcquisitionJobModel,
        candidate: SourceCandidateSchema,
        trust: int,
        trust_reason: str,
    ) -> LearningSourceModel:
        model = LearningSourceModel(
            knowledge_node_id=None,  # 采集来源不挂知识节点，挂 job
            owner=job.owner,
            job_id=job.id,
            slug=slug,
            source_type=candidate.source_type,
            title=candidate.title[:256] or candidate.url[:256],
            uri=candidate.url,
            final_url=candidate.url,
            domain=candidate.domain[:255],
            trust=trust,
            trust_reason=trust_reason[:255],
            fetch_error="",
            fetch_error_code="",
            processing_version=job.processing_version,
            metadata_json=dict(candidate.metadata),
        )
        self.session.add(model)
        self.session.flush()
        return model

    def find_source_by_slug(self, slug: str) -> LearningSourceModel | None:
        stmt = select(LearningSourceModel).where(LearningSourceModel.slug == slug)
        return self.session.execute(stmt).scalar_one_or_none()

    def list_job_sources(self, job_id: uuid.UUID, *, limit: int, offset: int) -> list[LearningSourceModel]:
        stmt = (
            select(LearningSourceModel)
            .where(LearningSourceModel.job_id == job_id)
            .order_by(LearningSourceModel.created_at.asc(), LearningSourceModel.id.asc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.execute(stmt).scalars().all())

    # ---------------------------------------------------------- chunk

    def create_chunks(
        self,
        *,
        job: AcquisitionJobModel,
        source: LearningSourceModel,
        chunks: Sequence[ChunkSchema],
    ) -> list[ChunkSchema]:
        """落 chunk。`(source_id, content_hash)` 与 `(source_id, ordinal)` 双唯一约束。

        重复 chunk 用「先查后插」处理而不是靠捕获 IntegrityError：一次 job 里
        chunk 数量在几十到几百，一次 SELECT 比几百次异常回滚便宜，也不会把
        整个事务打脏。
        """
        existing_hashes = set(
            self.session.execute(
                select(SourceChunkModel.content_hash).where(SourceChunkModel.source_id == source.id)
            ).scalars().all()
        )
        saved: list[ChunkSchema] = []
        for chunk in chunks:
            if chunk.content_hash in existing_hashes:
                continue
            model = SourceChunkModel(
                slug=chunk.chunk_id,
                job_id=job.id,
                source_id=source.id,
                ordinal=chunk.ordinal,
                content=chunk.content,
                content_hash=chunk.content_hash,
                section_path=list(chunk.section_path),
                heading_level=chunk.heading_level,
                block_index=chunk.block_index,
                page=chunk.page,
                char_start=chunk.char_start,
                char_end=chunk.char_end,
                token_estimate=chunk.token_estimate,
                processing_version=chunk.processing_version,
            )
            self.session.add(model)
            existing_hashes.add(chunk.content_hash)
            saved.append(chunk)
        self.session.flush()
        return saved

    def list_source_chunks(self, source_id: uuid.UUID, *, limit: int, offset: int) -> list[SourceChunkModel]:
        stmt = (
            select(SourceChunkModel)
            .where(SourceChunkModel.source_id == source_id)
            .order_by(SourceChunkModel.ordinal.asc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.execute(stmt).scalars().all())

    def find_chunk(self, slug: str) -> SourceChunkModel | None:
        stmt = select(SourceChunkModel).where(SourceChunkModel.slug == slug)
        return self.session.execute(stmt).scalar_one_or_none()

    # ------------------------------------------------------- evidence

    def next_evidence_slug(self) -> str:
        rows = self.session.execute(select(KnowledgeEvidenceModel.slug)).scalars().all()
        return f"evd-{_next_seq(rows):08x}"

    def find_evidence_by_slug(self, slug: str) -> KnowledgeEvidenceModel | None:
        stmt = select(KnowledgeEvidenceModel).where(KnowledgeEvidenceModel.slug == slug)
        return self.session.execute(stmt).scalar_one_or_none()

    def create_evidence(
        self,
        *,
        job: AcquisitionJobModel,
        stored: StoredEvidence,
        chunk: SourceChunkModel | None,
        source: LearningSourceModel | None,
    ) -> KnowledgeEvidenceModel:
        """写一条证据。`chunk_id` / `source_id` 是 NOT NULL 的 FK。

        找不到对应 chunk/source 时**不是静默丢弃**：这里返回的 model 仍然落库，
        但 `claim_hash` 与 `chunk_id` 的取值会让上层 `update_evidence_status`
        前的 grounding 阶段看到「无定位证据」。真正的拒绝在 verifier 阶段
        （M4.3 已有），到这里还没定位说明上游有 bug —— 让它以 IntegrityError
        的形式炸出来，比伪造一个 chunk 引用安全。
        """
        if chunk is None or source is None:
            raise ValueError(f"evidence {stored.slug} references unknown chunk/source")
        model = KnowledgeEvidenceModel(
            slug=stored.slug,
            job_id=job.id,
            source_id=source.id,
            chunk_id=chunk.id,
            claim=stored.claim,
            claim_hash=_claim_hash(stored.claim),
            explanation=stored.explanation,
            quotes=list(stored.quotes),
            evidence_status=stored.evidence_status or "unsupported",
            evidence_type=stored.evidence_type,
            stance=stored.stance,
            source_trust=stored.source_trust,
            trust_reason=stored.trust_reason,
            claim_confidence=stored.claim_confidence,
            location=dict(stored.location),
            source_version=stored.source_version,
            fetched_at=_parse_dt(stored.fetched_at),
        )
        self.session.add(model)
        self.session.flush()
        return model

    def list_job_evidence(self, job_id: uuid.UUID) -> list[KnowledgeEvidenceModel]:
        stmt = (
            select(KnowledgeEvidenceModel)
            .where(KnowledgeEvidenceModel.job_id == job_id)
            .order_by(KnowledgeEvidenceModel.created_at.asc(), KnowledgeEvidenceModel.id.asc())
        )
        return list(self.session.execute(stmt).scalars().all())


def _next_seq(slugs: Sequence[str | None]) -> int:
    """从一批 `prefix-{hex}` slug 里推出下一个序号。

    解析失败的行（历史脏数据、手工插入）直接跳过 —— 编号来源不该因为一行怪
    slug 就整体崩掉。真正撞号由 UNIQUE 约束兜底。
    """
    best = 0
    for slug in slugs:
        if not slug or "-" not in slug:
            continue
        tail = slug.rsplit("-", 1)[-1]
        try:
            best = max(best, int(tail, 16))
        except ValueError:
            continue
    return best + 1


def _claim_hash(claim: str) -> str:
    import hashlib

    return hashlib.sha256(claim.strip().lower().encode("utf-8")).hexdigest()


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def to_job(model: AcquisitionJobModel) -> StoredJob:
    """ORM 行 → 领域 dataclass。**出库即脱管**，业务层拿不到 session。"""
    return StoredJob(
        slug=model.slug,
        owner=model.owner,
        status=model.status,  # type: ignore[arg-type]
        goal=model.goal,
        stage=model.stage,
        knowledge_node_id=str(model.knowledge_node_id) if model.knowledge_node_id else None,
        idempotency_key=model.idempotency_key,
        attempt=model.attempt,
        max_attempts=model.max_attempts,
        error_code=model.error_code,
        error_message=model.error_message,
        result_summary=dict(model.result_summary or {}),
        processing_version=model.processing_version,
        discovery_mode=model.discovery_mode,
        created_at=_iso(model.created_at),
        updated_at=_iso(model.updated_at),
    )


def to_source(model: LearningSourceModel) -> StoredSource:
    metadata = dict(model.metadata_json or {})
    return StoredSource(
        slug=model.slug or "",
        job_id=str(model.job_id) if model.job_id else "",
        title=model.title,
        url=model.uri or "",
        final_url=model.final_url or model.uri or "",
        domain=model.domain or "",
        source_type=model.source_type,
        trust=model.trust,
        trust_reason=model.trust_reason or "",
        fetch_error=model.fetch_error or "",
        fetch_error_code=model.fetch_error_code or "",
        created_at=_iso(model.created_at),
        metadata=metadata,
    )


def to_chunk(model: SourceChunkModel) -> ChunkSchema:
    return ChunkSchema(
        chunk_id=model.slug,
        source_id="",  # 由调用方按需回填 source slug
        ordinal=model.ordinal,
        content=model.content,
        content_hash=model.content_hash,
        section_path=list(model.section_path or []),
        heading_level=model.heading_level,
        block_index=model.block_index or 0,
        page=model.page,
        char_start=model.char_start or 0,
        char_end=model.char_end or 0,
        token_estimate=model.token_estimate or 0,
        processing_version=model.processing_version,
    )


def to_evidence(model: KnowledgeEvidenceModel, *, source_slug: str, chunk_slug: str) -> StoredEvidence:
    return StoredEvidence(
        slug=model.slug,
        job_id="",
        source_id=source_slug,
        chunk_id=chunk_slug,
        claim=model.claim,
        explanation=model.explanation,
        quotes=list(model.quotes or []),
        evidence_status=model.evidence_status,
        evidence_type=model.evidence_type,
        stance=model.stance,
        source_trust=model.source_trust,
        trust_reason=model.trust_reason or "",
        claim_confidence=model.claim_confidence,
        location=dict(model.location or {}),
        source_version=model.source_version,
        fetched_at=_iso(model.fetched_at) or None,
        created_at=_iso(model.created_at),
    )


def to_groundings(model: AcquisitionJobModel) -> list[GroundingResultSchema]:
    return [GroundingResultSchema.model_validate(item) for item in (model.groundings or [])]


__all__ = [
    "AcquisitionRepository",
    "parse_node_id",
    "to_chunk",
    "to_evidence",
    "to_groundings",
    "to_job",
    "to_source",
]
