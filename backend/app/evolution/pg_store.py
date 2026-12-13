"""演化引擎的 PostgreSQL Store：每个公开方法一个 UoW 短事务。

执行器需要「单事务内 acquire_lock + CAS 更新 + 写 operations + 写 history」的
原子语义，所以 EXECUTE 不走这里的短事务方法，而是直接经 `EvolutionRepository`
在 `unit_of_work()` 内完成；本文件提供检测/规划阶段的持久化与只读查询。
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Iterator

from sqlalchemy.orm import Session, sessionmaker

from app.core.uow import unit_of_work
from app.evolution.exceptions import EvolutionNotFoundError
from app.evolution.repository import EvolutionRepository
from app.evolution.store import (
    EvolutionStore, HistoryRecord, OperationRecord, RunRecord,
)


def _iso(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return value.isoformat(timespec="seconds") if hasattr(value, "isoformat") else str(value)


class PgEvolutionStore(EvolutionStore):
    def __init__(self, session_factory: sessionmaker | None = None) -> None:
        self._session_factory = session_factory

    @contextmanager
    def _tx(self) -> Iterator[tuple[Any, EvolutionRepository]]:
        with unit_of_work(
            self._session_factory() if self._session_factory else None
        ) as uow:
            yield uow.session, EvolutionRepository(uow.session)

    def _require(self, repo: EvolutionRepository, slug: str, *, owner: str):
        row = repo.find_run(slug, owner=owner)
        if row is None:
            raise EvolutionNotFoundError(f"evolution run {slug} not found")
        return row

    @staticmethod
    def _run_record(row: Any) -> RunRecord:
        return RunRecord(
            slug=row.slug, owner=row.owner, world_id=row.world_id,
            base_version=row.base_version, target_version=row.target_version,
            status=row.status, idempotency_key=row.idempotency_key or "",
            change_set=row.change_set or {}, plan=row.plan or {},
            checksum=row.checksum or "", error_code=row.error_code or "",
            error_message=row.error_message or "",
            applied_at=_iso(row.applied_at), created_at=_iso(row.created_at),
            updated_at=_iso(row.updated_at),
        )

    @staticmethod
    def _operation_record(row: Any) -> OperationRecord:
        return OperationRecord(
            run_slug=row.run_id, owner=row.owner, world_id=row.world_id,
            seq=row.seq, source=row.source or "knowledge",
            entity_type=row.entity_type, entity_id=row.entity_id,
            operation=row.operation, before=row.before, after=row.after,
            version=row.version, status=row.status,
            error_message=row.error_message or "", created_at=_iso(row.created_at),
        )

    @staticmethod
    def _history_record(row: Any) -> HistoryRecord:
        return HistoryRecord(
            owner=row.owner, world_id=row.world_id,
            previous_version=row.previous_version,
            current_version=row.current_version, run_slug=row.run_slug,
            action=row.action, executed_operations=row.executed_operations or [],
            snapshot_digest=row.snapshot_digest or "",
            execution_status=row.execution_status,
            created_at=_iso(row.created_at), reason=row.reason or "",
        )

    # ---------------------------------------------------- EvolutionStore
    def ensure_run(
        self, *, slug: str, owner: str, world_id: str, base_version: int,
        target_version: int, idempotency_key: str, change_set: dict, plan: dict,
        checksum: str,
    ) -> tuple[RunRecord, bool]:
        with self._tx() as (_, repo):
            existing = repo.find_by_idempotency(idempotency_key, owner=owner)
            if existing is not None:
                return self._run_record(existing), True
            row = repo.add_run(
                slug=slug, owner=owner, world_id=world_id,
                base_version=base_version, target_version=target_version,
                status="detected", idempotency_key=idempotency_key,
                change_set=change_set, plan=plan, checksum=checksum,
            )
            return self._run_record(row), False

    def get_run(self, slug: str, *, owner: str) -> RunRecord:
        with self._tx() as (session, repo):
            return self._run_record(self._require(repo, slug, owner=owner))

    def find_by_idempotency(
        self, key: str, *, owner: str
    ) -> RunRecord | None:
        with self._tx() as (_, repo):
            row = repo.find_by_idempotency(key, owner=owner)
            return self._run_record(row) if row is not None else None

    def list_runs(
        self, *, owner: str, world_id: str | None = None, limit: int = 50
    ) -> list[RunRecord]:
        with self._tx() as (_, repo):
            return [self._run_record(r) for r in repo.list_runs(
                owner=owner, world_id=world_id, limit=limit
            )]

    def save_run(self, record: RunRecord) -> RunRecord:
        with self._tx() as (_, repo):
            row = self._require(repo, record.slug, owner=record.owner)
            row = repo.update_run(
                row,
                status=record.status, base_version=record.base_version,
                target_version=record.target_version, change_set=record.change_set,
                plan=record.plan, checksum=record.checksum,
                error_code=record.error_code, error_message=record.error_message,
                applied_at=record.applied_at or None,
            )
            return self._run_record(row)

    def add_operations(self, records: list[OperationRecord]) -> None:
        rows = []
        for r in records:
            data = asdict(r)
            # OperationRecord 的 run_slug/reason 不是 ORM 列；reason 只存内存流水，
            # PG 侧以 before/after 的语义 diff 为准。
            data["run_id"] = data.pop("run_slug")
            data.pop("reason", None)
            # 内存记录用空串表示「未写入时间」，PG DateTime 列不接受 '' → 交给 server_default。
            if not data.get("created_at"):
                data.pop("created_at", None)
            rows.append(data)
        with self._tx() as (_, repo):
            repo.add_operations(rows)

    def list_operations(self, run_slug: str, *, owner: str) -> list[OperationRecord]:
        with self._tx() as (_, repo):
            return [self._operation_record(r) for r in repo.list_operations(
                run_slug, owner=owner
            )]

    def list_operations_for_world(
        self, *, owner: str, world_id: str, from_version: int = 0,
        to_version: int | None = None,
    ) -> list[OperationRecord]:
        upper = to_version if to_version is not None else 2**31 - 1
        with self._tx() as (_, repo):
            return [self._operation_record(r) for r in repo.list_operations_for_world(
                owner=owner, world_id=world_id,
                from_version=from_version, to_version=upper,
            )]

    def append_history(self, record: HistoryRecord) -> HistoryRecord:
        with self._tx() as (_, repo):
            row = repo.add_history(
                owner=record.owner, world_id=record.world_id,
                previous_version=record.previous_version,
                current_version=record.current_version,
                run_slug=record.run_slug, action=record.action,
                executed_operations=record.executed_operations,
                snapshot_digest=record.snapshot_digest,
                execution_status=record.execution_status,
                reason=record.reason,
            )
            return self._history_record(row)

    def list_history(
        self, *, owner: str, world_id: str, limit: int = 100
    ) -> list[HistoryRecord]:
        with self._tx() as (_, repo):
            rows = repo.list_history(owner=owner, world_id=world_id)
            return [self._history_record(r) for r in rows[-limit:]]

    def get_history_version(
        self, version: int, *, owner: str, world_id: str
    ) -> HistoryRecord | None:
        with self._tx() as (_, repo):
            row = repo.find_history_version(version, owner=owner, world_id=world_id)
            return self._history_record(row) if row is not None else None

    def current_version(self, *, owner: str, world_id: str) -> int:
        with self._tx() as (_, repo):
            return repo.current_version(owner=owner, world_id=world_id)

    def clear(self) -> None:
        with self._tx() as (_, repo):
            repo.clear()


__all__ = ["PgEvolutionStore"]
