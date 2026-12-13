"""演化引擎 Store 契约 + 进程内实现（Mock 后端 / 单测用）。

与 layout/learning 的 store 同一设计：**内存版本把幂等、版本单调、owner 隔离、
CAS 全部实现一遍**，和 PgEvolutionStore 共享语义；只有「不落盘」「无真实
pg_advisory_xact_lock」不同。这样 Mock 路径下的单测能验证业务不变量，PG 路径
另测事务与锁。

四种记录的键约定不同，写夹具前逐一对齐：
- `_runs[(owner, slug)]`
- `_idempotency[(owner, idempotency_key)] -> slug`
- `_operations[(owner, run_slug, seq)]`
- `_history[(owner, world_id)] -> list[HistoryRecord]`（按 current_version 升序）
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from typing import Any, Protocol, runtime_checkable

from app.evolution.exceptions import (
    EvolutionNotFoundError,
    EvolutionStateError,
    EvolutionVersionConflictError,
)


def _stamp() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class RunRecord:
    slug: str
    owner: str
    world_id: str
    base_version: int
    target_version: int
    status: str = "detected"
    idempotency_key: str = ""
    change_set: dict[str, Any] = field(default_factory=dict)
    plan: dict[str, Any] = field(default_factory=dict)
    checksum: str = ""
    error_code: str | None = None
    error_message: str | None = None
    applied_at: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass(slots=True)
class OperationRecord:
    owner: str
    world_id: str
    run_slug: str
    seq: int
    entity_type: str
    entity_id: str
    operation: str
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    source: str = "knowledge"
    reason: str = ""
    version: int = 0
    status: str = "pending"
    error_message: str = ""
    created_at: str = ""


@dataclass(slots=True)
class HistoryRecord:
    owner: str
    world_id: str
    previous_version: int
    current_version: int
    run_slug: str
    action: str
    executed_operations: dict[str, Any] = field(default_factory=dict)
    snapshot_digest: str = ""
    execution_status: str = "success"
    reason: str = ""
    created_at: str = ""


@runtime_checkable
class EvolutionStore(Protocol):
    """演化引擎真正需要的全部持久化能力。"""

    def ensure_run(
        self, *, owner: str, world_id: str, slug: str, idempotency_key: str,
        base_version: int, target_version: int, change_set: dict[str, Any],
        plan: dict[str, Any], checksum: str,
    ) -> tuple[RunRecord, bool]: ...
    def get_run(self, slug: str, *, owner: str) -> RunRecord: ...
    def find_by_idempotency(self, idempotency_key: str, *, owner: str) -> RunRecord | None: ...
    def list_runs(self, *, owner: str, world_id: str | None = None, limit: int = 50) -> list[RunRecord]: ...
    def save_run(self, record: RunRecord) -> RunRecord: ...
    def add_operations(self, records: list[OperationRecord]) -> list[OperationRecord]: ...
    def list_operations(self, run_slug: str, *, owner: str) -> list[OperationRecord]: ...
    def list_operations_for_world(
        self, *, owner: str, world_id: str, from_version: int = 0,
        to_version: int | None = None,
    ) -> list[OperationRecord]: ...
    def append_history(self, record: HistoryRecord) -> HistoryRecord: ...
    def list_history(self, *, owner: str, world_id: str) -> list[HistoryRecord]: ...
    def get_history_version(self, version: int, *, owner: str, world_id: str) -> HistoryRecord | None: ...
    def current_version(self, *, owner: str, world_id: str) -> int: ...
    def clear(self) -> None: ...


class InMemoryEvolutionStore:
    """进程级内存实现。`_runs` 键 (owner, slug)，幂等独立映射。"""

    def __init__(self) -> None:
        self._runs: dict[tuple[str, str], RunRecord] = {}
        self._idempotency: dict[tuple[str, str], str] = {}
        self._operations: dict[tuple[str, str, int], OperationRecord] = {}
        self._history: dict[tuple[str, str], list[HistoryRecord]] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _key(owner: str, slug: str) -> tuple[str, str]:
        return (owner, slug)

    def _get(self, owner: str, slug: str) -> RunRecord:
        record = self._runs.get(self._key(owner, slug))
        if record is None:
            raise EvolutionNotFoundError(f"evolution run {slug} not found")
        return record

    def ensure_run(
        self, *, owner: str, world_id: str, slug: str, idempotency_key: str,
        base_version: int, target_version: int, change_set: dict[str, Any],
        plan: dict[str, Any], checksum: str,
    ) -> tuple[RunRecord, bool]:
        with self._lock:
            idem_key = (owner, idempotency_key)
            existing_slug = self._idempotency.get(idem_key)
            if existing_slug is not None:
                return replace(self._get(owner, existing_slug)), True
            now = _stamp()
            record = RunRecord(
                slug=slug, owner=owner, world_id=world_id,
                base_version=base_version, target_version=target_version,
                idempotency_key=idempotency_key, change_set=change_set, plan=plan,
                checksum=checksum, created_at=now, updated_at=now,
            )
            self._runs[self._key(owner, slug)] = record
            self._idempotency[idem_key] = slug
            return replace(record), False

    def get_run(self, slug: str, *, owner: str) -> RunRecord:
        with self._lock:
            return replace(self._get(owner, slug))

    def find_by_idempotency(self, idempotency_key: str, *, owner: str) -> RunRecord | None:
        with self._lock:
            slug = self._idempotency.get((owner, idempotency_key))
            return replace(self._get(owner, slug)) if slug else None

    def list_runs(self, *, owner: str, world_id: str | None = None, limit: int = 50) -> list[RunRecord]:
        with self._lock:
            records = [
                replace(r) for (o, _), r in self._runs.items()
                if o == owner and (world_id is None or r.world_id == world_id)
            ]
            records.sort(key=lambda r: (r.created_at, r.slug), reverse=True)
            return records[:limit]

    def save_run(self, record: RunRecord) -> RunRecord:
        with self._lock:
            key = self._key(record.owner, record.slug)
            if key not in self._runs:
                raise EvolutionNotFoundError(f"evolution run {record.slug} not found")
            stored = replace(record, updated_at=_stamp())
            self._runs[key] = stored
            return replace(stored)

    def add_operations(self, records: list[OperationRecord]) -> list[OperationRecord]:
        with self._lock:
            result: list[OperationRecord] = []
            for record in records:
                key = (record.owner, record.run_slug, record.seq)
                stored = replace(record, created_at=record.created_at or _stamp())
                self._operations[key] = stored
                result.append(replace(stored))
            return result

    def list_operations(self, run_slug: str, *, owner: str) -> list[OperationRecord]:
        with self._lock:
            items = [
                replace(op) for (o, slug, _), op in self._operations.items()
                if o == owner and slug == run_slug
            ]
            return sorted(items, key=lambda r: r.seq)

    def list_operations_for_world(
        self, *, owner: str, world_id: str, from_version: int = 0,
        to_version: int | None = None,
    ) -> list[OperationRecord]:
        with self._lock:
            items = [
                replace(op) for op in self._operations.values()
                if op.owner == owner and op.world_id == world_id
                and op.version > from_version
                and (to_version is None or op.version <= to_version)
            ]
            return sorted(items, key=lambda r: (r.version, r.seq))

    def append_history(self, record: HistoryRecord) -> HistoryRecord:
        with self._lock:
            key = (record.owner, record.world_id)
            ledger = self._history.setdefault(key, [])
            if any(item.current_version == record.current_version for item in ledger):
                raise EvolutionVersionConflictError(
                    f"version {record.current_version} of world {record.world_id} already exists"
                )
            stored = replace(record, created_at=record.created_at or _stamp())
            ledger.append(stored)
            ledger.sort(key=lambda item: item.current_version)
            return replace(stored)

    def list_history(self, *, owner: str, world_id: str) -> list[HistoryRecord]:
        with self._lock:
            return [replace(item) for item in self._history.get((owner, world_id), [])]

    def get_history_version(
        self, version: int, *, owner: str, world_id: str
    ) -> HistoryRecord | None:
        with self._lock:
            for item in self._history.get((owner, world_id), []):
                if item.current_version == version and item.execution_status != "failed":
                    return replace(item)
            return None

    def current_version(self, *, owner: str, world_id: str) -> int:
        with self._lock:
            history = self._history.get((owner, world_id), [])
            return max((h.current_version for h in history), default=0)

    def compare_versions(
        self, from_version: int, to_version: int, *, owner: str, world_id: str
    ) -> list[OperationRecord]:
        """两版本之间的操作差：取 to 账本里 executed_operations 之外的流水。"""
        with self._lock:
            result: list[OperationRecord] = []
            for (o, w, _), record in self._operations.items():
                if o == owner and w == world_id and from_version < record.version <= to_version:
                    result.append(replace(record))
            return sorted(result, key=lambda r: (r.version, r.seq))

    def clear(self) -> None:
        with self._lock:
            self._runs.clear()
            self._idempotency.clear()
            self._operations.clear()
            self._history.clear()


__all__ = [
    "RunRecord", "OperationRecord", "HistoryRecord", "EvolutionStore",
    "InMemoryEvolutionStore",
]
