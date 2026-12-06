"""AcquisitionWorker：7 阶段任务执行 + 状态机 + 超时/取消/重试。

设计要点：
- 每一步的失败都落到 job 的 stage/error_code/error_message，不吞异常。
- 抓取失败是**数据**（Source.fetch_error），不终止整个 job。
- 只有模型/验证层致命错误才把 job 置 failed。
- 取消用 asyncio.Event 协作式检查；每阶段之间 await 一个检查点。
"""
from __future__ import annotations

import asyncio
import hashlib
from typing import Any

from app.acquisition.chunking.splitter import ParsedDocument, StructuredChunker
from app.acquisition.config import PROCESSING_VERSION
from app.acquisition.discovery.registry import DiscoveryRegistry
from app.acquisition.evidence.extractor import EvidenceExtractor
from app.acquisition.evidence.verifier import verify_candidates
from app.acquisition.files.parsers import ParsedDocumentSchema
from app.acquisition.fetching.fetcher import SourceFetcher
from app.acquisition.grounding.evaluator import evaluate_grounding
from app.acquisition.schemas import (
    ChunkSchema,
    EvidenceCandidateSchema,
    GroundingResultSchema,
    SourceCandidateSchema,
)
from app.acquisition.store import (
    AcquisitionStorePort,
    StoredEvidence,
    StoredJob,
    StoredSource,
)

_STAGE_ORDER = ("discover", "fetch", "parse", "chunk", "extract", "verify", "grounding")


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _claim_hash(claim: str) -> str:
    return hashlib.sha256(claim.strip().lower().encode("utf-8")).hexdigest()[:32]


class AcquisitionWorker:
    """执行单个 job。所有外部依赖通过构造函数注入，测试用假实现。"""

    def __init__(
        self,
        store: AcquisitionStorePort,
        *,
        discovery: DiscoveryRegistry,
        fetcher: SourceFetcher,
        extractor: EvidenceExtractor,
        chunker: StructuredChunker | None = None,
    ) -> None:
        self._store = store
        self._discovery = discovery
        self._fetcher = fetcher
        self._extractor = extractor
        self._chunker = chunker or StructuredChunker()
        self._cancel_events: dict[str, asyncio.Event] = {}

    def cancel(self, job_id: str) -> bool:
        event = self._cancel_events.get(job_id)
        if event is None:
            return False
        event.set()
        return True

    async def _checkpoint(self, job_id: str, stage: str) -> None:
        event = self._cancel_events.get(job_id)
        if event is not None and event.is_set():
            from app.acquisition.exceptions import AcquisitionStateError
            self._store.transition(job_id, status="cancelled", stage=stage)
            raise AcquisitionStateError("job cancelled", current_status="cancelled")
        await asyncio.sleep(0)

    async def run(self, job_id: str) -> None:
        """同步执行整条流水线；失败落 failed 状态并保留 stage/error。"""
        event = asyncio.Event()
        self._cancel_events[job_id] = event
        job = self._store.get_job(job_id, owner=self._store.job_owner(job_id))
        try:
            # pending → running（重试时允许 failed → running）
            self._store.transition(job_id, status="running", stage="discover")
            self._store.increment_attempt(job_id)
            await self._checkpoint(job_id, "discover")

            # 1) Discover
            candidates = self._discovery.discover(
                goal=job.goal,
                knowledge_node_id=job.knowledge_node_id,
                preferred_focus=None,
            )
            await self._checkpoint(job_id, "fetch")

            # 2) Fetch + 3) Parse + 4) Chunk
            all_chunks: list[ChunkSchema] = []
            valid_sources: set[str] = set()
            source_trust: dict[str, tuple[int, str]] = {}
            for candidate in candidates:
                source = self._store.add_source(
                    job_id,
                    candidate=candidate,
                    trust=self._trust_for(candidate),
                    trust_reason=self._trust_reason_for(candidate),
                )
                valid_sources.add(source.slug)
                source_trust[source.slug] = (source.trust, source.trust_reason)
                fetch = await asyncio.to_thread(self._fetcher.fetch, candidate.url)
                self._store.update_source_fetch(
                    source.slug,
                    final_url=fetch.final_url,
                    fetch_error=fetch.fetch_error,
                    fetch_error_code=fetch.fetch_error_code,
                    metadata={"http_status": fetch.http_status, "content_type": fetch.content_type},
                )
                if fetch.fetch_error or not fetch.content:
                    continue  # 失败是数据，不终止 job

                doc = ParsedDocumentSchema(
                    source_id=source.slug,
                    title=fetch.title or candidate.title,
                    sections=fetch.sections,
                    plain_text=fetch.content,
                    metadata={"final_url": fetch.final_url},
                )
                chunks, _deduplicated = self._chunker.chunk(ParsedDocument.from_schema(doc))
                all_chunks.extend(self._store.add_chunks(job_id, source.slug, chunks))
                await self._checkpoint(job_id, "fetch")

            await self._checkpoint(job_id, "extract")

            # 5) Extract（模型只产候选）
            candidates_evidence: list[EvidenceCandidateSchema] = []
            extraction_error = ""
            if all_chunks:
                chunk_dicts = [
                    {
                        "chunk_id": c.chunk_id,
                        "source_id": c.source_id,
                        "content": c.content,
                        "section_path": "/".join(c.section_path),
                        "page": str(c.page or ""),
                    }
                    for c in all_chunks
                ]
                extractor_source = next(iter(valid_sources)) if valid_sources else ""
                items, extraction_error = await self._extractor.extract(
                    goal=job.goal,
                    source_id=extractor_source,
                    chunks=chunk_dicts,
                )
                for item in items:
                    # Mock provider 支持 {sid}/{cid} 占位符；生产模型不写占位符，替换是 no-op。
                    sid = item.source_id.replace("{sid}", extractor_source)
                    cid = item.chunk_id.replace("{cid}", all_chunks[0].chunk_id if all_chunks else "")
                    item.source_id = sid
                    item.chunk_id = cid
                    candidates_evidence.append(
                        EvidenceCandidateSchema(
                            claim=item.claim,
                            explanation=item.explanation,
                            evidence_quotes=item.evidence_quotes,
                            source_id=item.source_id,
                            chunk_id=item.chunk_id,
                            location=item.location,
                            evidence_type=item.evidence_type
                            if item.evidence_type in {"direct", "paraphrase", "inference"}
                            else "direct",
                        )
                    )

            await self._checkpoint(job_id, "verify")

            # 6) Verify（服务端四项校验）
            chunks_by_id = {
                c.chunk_id: {
                    "source_id": c.source_id,
                    "content": c.content,
                    "section_path": c.section_path,
                    "page": c.page,
                }
                for c in all_chunks
            }
            accepted, issues = verify_candidates(
                candidates=candidates_evidence,
                chunks_by_id=chunks_by_id,
                valid_source_ids=valid_sources,
                source_trust=source_trust,
            )

            # 7) Grounding + 落证据
            by_claim: dict[str, list[Any]] = {}
            for ev in accepted:
                by_claim.setdefault(ev.candidate.claim.strip().lower(), []).append(ev)

            groundings: list[GroundingResultSchema] = []
            for claim_key, evs in by_claim.items():
                evidence_ids: dict[int, str] = {}
                for ev in evs:
                    stored = StoredEvidence(
                        slug=self._store.next_evidence_slug(),
                        job_id=job_id,
                        source_id=ev.candidate.source_id,
                        chunk_id=ev.candidate.chunk_id,
                        claim=ev.candidate.claim,
                        explanation=ev.candidate.explanation,
                        quotes=ev.verified_quotes,
                        evidence_status="",
                        evidence_type=ev.candidate.evidence_type,
                        stance=ev.stance,
                        source_trust=ev.source_trust,
                        trust_reason=ev.trust_reason,
                        claim_confidence="low",
                        location=ev.candidate.location,
                        source_version=PROCESSING_VERSION,
                        fetched_at=_now_iso(),
                        created_at=_now_iso(),
                    )
                    self._store.add_evidence(job_id, stored)
                    evidence_ids[id(ev)] = stored.slug
                groundings.append(
                    evaluate_grounding(claim=evs[0].candidate.claim, evidences=evs, evidence_ids=evidence_ids)
                )
                # 回填证据状态与置信度。走公开方法而不是摸 `_evidences` 私有字典：
                # 内存实现里后者「碰巧能跑」，换 PG 实现就彻底失效（M4.5.2）。
                for ev in evs:
                    self._store.update_evidence_status(
                        evidence_ids[id(ev)],
                        evidence_status=groundings[-1].evidence_status,
                        claim_confidence=groundings[-1].claim_confidence,
                    )

            self._store.set_groundings(job_id, groundings)
            self._store.set_summary(
                job_id,
                {
                    "sources": len(valid_sources),
                    "chunks": len(all_chunks),
                    "evidence": len(accepted),
                    "rejected": len(candidates_evidence) - len(accepted),
                    "claims": len(groundings),
                    "verificationIssues": len(issues),
                    "extractionError": extraction_error,
                    "stages": list(_STAGE_ORDER),
                    "processingVersion": PROCESSING_VERSION,
                },
            )
            self._store.transition(job_id, status="completed", stage="grounding")
        except Exception as exc:
            code = getattr(exc, "code", None) or exc.__class__.__name__
            if getattr(exc, "current_status", None) != "cancelled":
                self._store.transition(
                    job_id,
                    status="failed",
                    stage=self._store.get_job(job_id, owner=job.owner).stage or "",
                    error_code=code,
                    error_message=str(exc)[:500],
                )
        finally:
            self._cancel_events.pop(job_id, None)

    @staticmethod
    def _trust_for(candidate: SourceCandidateSchema) -> int:
        from app.acquisition.config import (
            ACADEMIC_DOMAINS, OFFICIAL_DOMAINS, REPUTABLE_DOMAINS,
            TRUST_ACADEMIC, TRUST_COMMUNITY, TRUST_OFFICIAL, TRUST_REPUTABLE, TRUST_UNKNOWN,
        )
        host = candidate.domain.lower()
        if any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS):
            return TRUST_OFFICIAL
        if any(host == d or host.endswith("." + d) for d in ACADEMIC_DOMAINS):
            return TRUST_ACADEMIC
        if any(host == d or host.endswith("." + d) for d in REPUTABLE_DOMAINS):
            return TRUST_REPUTABLE
        if candidate.source_type == "mock":
            return TRUST_UNKNOWN
        return TRUST_COMMUNITY

    @staticmethod
    def _trust_reason_for(candidate: SourceCandidateSchema) -> str:
        return f"classified as {candidate.source_type} for domain {candidate.domain}"


__all__ = ["AcquisitionWorker"]
