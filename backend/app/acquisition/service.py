"""AcquisitionService：Job 生命周期与查询编排。

Service 只做三件事：
1. 状态机校验（非法转换 → AcquisitionStateError → 409）；
2. owner 隔离（所有查询强制带 owner，跨 owner 与不存在同 404）；
3. 把 worker 的异步执行挂到 job 上（create/retry 返回后任务在后台跑）。

真实的流水线在 `worker.py`；本层不含任何 HTTP、SSRF、模型细节。
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from app.acquisition.config import PROCESSING_VERSION
from app.acquisition.exceptions import (
    AcquisitionConflictError,
    AcquisitionNotFoundError,
    AcquisitionStateError,
    AcquisitionValidationError,
)
from app.acquisition.schemas import (
    ChunkSchema,
    CreateAcquisitionRequest,
    CreateJobResponse,
    EvidenceDetailSchema,
    GroundingResultSchema,
    JobDetailSchema,
    JobSummarySchema,
    SourceDetailSchema,
)
from app.acquisition.store import (
    InMemoryAcquisitionStore,
    StoredEvidence,
    StoredJob,
    StoredSource,
)
from app.acquisition.worker import AcquisitionWorker

logger = logging.getLogger("nebulacity.acquisition")

# 状态机：from_status -> 允许的 to_status 集合
_ALLOWED: dict[str, frozenset[str]] = {
    "pending": frozenset({"running", "cancelled"}),
    "running": frozenset({"completed", "failed", "cancelled"}),
    "failed": frozenset({"pending"}),  # retry 专用：退回 pending，由 worker 统一转 running
    "completed": frozenset(),
    "cancelled": frozenset(),
}
_TERMINAL = frozenset({"completed", "cancelled"})


@dataclass(slots=True)
class AcquisitionService:
    store: InMemoryAcquisitionStore
    worker: AcquisitionWorker | None = None

    # ------------------------------------------------------------ 生命周期

    def create_job(
        self,
        *,
        owner: str,
        request: CreateAcquisitionRequest,
    ) -> CreateJobResponse:
        """查幂等 + 创建在同一把锁内（M4.2 并发双草稿的教训）。"""
        key = (request.idempotency_key or "").strip() or self._derive_key(owner, request)
        mode = "mock" if not request.manual_urls else "manual"
        job, reused = self.store.acquire_job(
            owner=owner,
            goal=request.goal,
            idempotency_key=key,
            knowledge_node_id=request.knowledge_node_id,
            discovery_mode=mode,
        )
        return CreateJobResponse(
            job_id=job.slug, status=job.status, reused=reused, discovery_mode=mode
        )

    @staticmethod
    def _derive_key(owner: str, request: CreateAcquisitionRequest) -> str:
        """未提供幂等键时，用 (owner, goal, node) 生成稳定键——同目标重复提交不重复跑。"""
        import hashlib
        seed = f"{owner}|{request.goal.strip()}|{request.knowledge_node_id or ''}"
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]

    async def start_job(self, job_id: str, *, owner: str) -> None:
        """由端点在 create/retry 后调用：后台跑流水线，不阻塞响应。"""
        job = self.store.get_job(job_id, owner=owner)
        if self.worker is None:
            raise AcquisitionValidationError("acquisition worker is not configured")
        if job.status in _TERMINAL:
            raise AcquisitionStateError(
                f"job in terminal state {job.status!r} cannot be started",
                current_status=job.status,
            )
        task = asyncio.create_task(self.worker.run(job_id))
        task.add_done_callback(lambda t: self._log_task_result(job_id, t))

    @staticmethod
    def _log_task_result(job_id: str, task: asyncio.Task[None]) -> None:
        if task.cancelled():
            logger.info("acquisition job %s task cancelled", job_id)
        elif task.exception():  # pragma: no cover - worker 内部已落 failed
            logger.warning("acquisition job %s task error: %s", job_id, task.exception())

    def retry(self, *, owner: str, job_id: str) -> JobSummarySchema:
        """失败任务重试：attempt+1，超过 max_attempts 报 409。"""
        job = self.store.get_job(job_id, owner=owner)
        if job.status != "failed":
            raise AcquisitionStateError(
                f"only failed jobs can be retried, current status {job.status!r}",
                current_status=job.status,
            )
        if job.attempt >= job.max_attempts:
            raise AcquisitionConflictError(
                f"job attempt limit reached: {job.attempt}/{job.max_attempts}"
            )
        self._transition(job, "pending")
        self.store.transition(job.slug, status="pending", error_code="", error_message="")
        # attempt 由 worker.run() 统一 +1，这里不重复计数。
        return self.store.get_job(job_id, owner=owner).summary()

    def cancel(self, *, owner: str, job_id: str) -> JobSummarySchema:
        """pending/running → cancelled；已重试的 running 会协作式停止。"""
        job = self.store.get_job(job_id, owner=owner)
        if job.status not in {"pending", "running"}:
            raise AcquisitionStateError(
                f"job in status {job.status!r} cannot be cancelled",
                current_status=job.status,
            )
        self._transition(job, "cancelled")
        self.store.transition(job.slug, status="cancelled")
        if self.worker is not None:
            self.worker.cancel(job_id)
        return self.store.get_job(job_id, owner=owner).summary()

    @staticmethod
    def _transition(job: StoredJob, target: str) -> None:
        allowed = _ALLOWED.get(job.status, frozenset())
        if target not in allowed:
            raise AcquisitionStateError(
                f"illegal transition {job.status!r} -> {target!r}",
                current_status=job.status,
            )

    # ------------------------------------------------------------ 查询（全部带 owner）

    def list_jobs(self, *, owner: str, limit: int, offset: int) -> list[JobSummarySchema]:
        return self.store.list_jobs(owner=owner, limit=limit, offset=offset)

    def get_job(self, *, owner: str, job_id: str) -> JobDetailSchema:
        return self.store.get_job(job_id, owner=owner).detail()

    def list_sources(
        self, *, owner: str, job_id: str, limit: int, offset: int
    ) -> list[SourceDetailSchema]:
        return self.store.list_job_sources(job_id, owner=owner, limit=limit, offset=offset)

    def get_source(self, *, owner: str, source_id: str) -> SourceDetailSchema:
        return self.store.get_source(source_id, owner=owner).detail()

    def list_chunks(
        self, *, owner: str, source_id: str, limit: int, offset: int
    ) -> list[ChunkSchema]:
        return self.store.list_source_chunks(source_id, owner=owner, limit=limit, offset=offset)

    def get_evidence(self, *, owner: str, evidence_id: str) -> EvidenceDetailSchema:
        return self.store.get_evidence(evidence_id, owner=owner).detail()

    def get_grounding(self, *, owner: str, job_id: str) -> list[GroundingResultSchema]:
        return self.store.get_groundings(job_id, owner=owner)

    def job_summary(self, *, owner: str, job_id: str) -> dict[str, Any]:
        job = self.store.get_job(job_id, owner=owner)
        return {
            "processingVersion": job.result_summary.get("processingVersion", PROCESSING_VERSION),
            **job.result_summary,
        }


__all__ = ["AcquisitionService"]
