"""布局 Store 契约 + 进程内实现（Mock 后端 / 单测用）。

**内存实现不是假装有数据库**：幂等、版本递增、不可变版本快照、owner 隔离、
状态机、并发 version 冲突全部实现一遍，和 `PgLayoutStore` 共享同一份语义。
只有「不落盘」和「不校验 FK」不同。

**Store 不跑布局算法**：引擎在 Service 里算完结果，Store 只负责记住事实。
"""
from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable

from app.layout.exceptions import (
    LayoutNotFoundError,
    LayoutVersionConflictError,
)
from app.layout.schemas import ALGORITHM_VERSION, SpatialLayoutResult
from app.world_planning.schemas import ValidationReport


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run_slug_for(*, owner: str, draft_id: str, config_signature: str) -> str:
    digest = hashlib.sha256(
        "\x1f".join([owner, draft_id, config_signature]).encode("utf-8")
    ).hexdigest()
    return f"lay-{digest[:12]}"


def dedupe_key_for(
    *, owner: str, draft_id: str, config_signature: str, input_fingerprint: str
) -> str:
    digest = hashlib.sha256(
        "\x1f".join([owner, draft_id, config_signature, input_fingerprint]).encode("utf-8")
    ).hexdigest()
    return digest[:32]


@dataclass(slots=True)
class LayoutVersionRecord:
    version: int
    layout_id: str
    checksum: str
    reason: str
    input_fingerprint: str
    config_signature: str
    algorithm_version: str
    created_at: str
    layout: dict[str, Any]
    validation: dict[str, Any] | None = None
    quality: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class LayoutRunRecord:
    slug: str
    owner: str
    world_id: str
    draft_id: str
    graph_id: str
    graph_version: int
    status: str
    latest_version: int
    config_signature: str
    input_fingerprint: str
    algorithm_version: str
    config: dict[str, Any] = field(default_factory=dict)
    quality: dict[str, Any] = field(default_factory=dict)
    layout: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    idempotency_key: str | None = None
    created_at: str = ""
    updated_at: str = ""
    versions: list[LayoutVersionRecord] = field(default_factory=list)


@runtime_checkable
class LayoutStore(Protocol):
    """编排器真正需要的全部持久化能力。方法少而完整（M4.5 契约收紧经验）。"""

    def ensure_run(
        self,
        *,
        owner: str,
        draft_id: str,
        world_id: str,
        graph_id: str,
        graph_version: int,
        config_signature: str,
        input_fingerprint: str,
        config: dict[str, Any],
        idempotency_key: str | None,
    ) -> tuple[LayoutRunRecord, bool]:
        """返回 (run, 是否复用)。同 owner+草稿+配置+指纹 → 同一 run。"""
        ...

    def get(self, slug: str, *, owner: str) -> LayoutRunRecord: ...

    def list_for_owner(
        self, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[LayoutRunRecord]: ...

    def save_result(
        self,
        slug: str,
        *,
        owner: str,
        result: SpatialLayoutResult,
        validation: ValidationReport,
        reason: str,
        expected_version: int = 0,
    ) -> LayoutRunRecord: ...

    def mark_stale(self, slug: str, *, owner: str, reason: str) -> LayoutRunRecord: ...

    def mark_failed(
        self, slug: str, *, owner: str, error_code: str, error_message: str
    ) -> LayoutRunRecord: ...

    def get_version(
        self, slug: str, version: int, *, owner: str
    ) -> LayoutVersionRecord: ...

    def list_versions(
        self, slug: str, *, owner: str
    ) -> list[LayoutVersionRecord]: ...

    def clear(self) -> None: ...


class InMemoryLayoutStore:
    """进程级内存实现。`_runs` 键是 `(owner, slug)`。"""

    def __init__(self) -> None:
        self._runs: dict[tuple[str, str], LayoutRunRecord] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _key(owner: str, slug: str) -> tuple[str, str]:
        return (owner, slug)

    def _get(self, owner: str, slug: str) -> LayoutRunRecord:
        key = self._key(owner, slug)
        record = self._runs.get(key)
        if record is None:
            raise LayoutNotFoundError(f"layout {slug} not found")
        return record

    def ensure_run(
        self,
        *,
        owner: str,
        draft_id: str,
        world_id: str,
        graph_id: str,
        graph_version: int,
        config_signature: str,
        input_fingerprint: str,
        config: dict[str, Any],
        idempotency_key: str | None,
    ) -> tuple[LayoutRunRecord, bool]:
        slug = run_slug_for(
            owner=owner, draft_id=draft_id, config_signature=config_signature
        )
        with self._lock:
            record = self._runs.get(self._key(owner, slug))
            if record is not None:
                # 复用时更新游标，但不重置已有结果（幂等的关键）。
                record.graph_version = graph_version
                record.world_id = world_id or record.world_id
                record.updated_at = _now()
                return record, True
            record = LayoutRunRecord(
                slug=slug,
                owner=owner,
                world_id=world_id,
                draft_id=draft_id,
                graph_id=graph_id,
                graph_version=graph_version,
                status="generating",
                latest_version=0,
                config_signature=config_signature,
                input_fingerprint=input_fingerprint,
                algorithm_version=ALGORITHM_VERSION,
                config=dict(config),
                idempotency_key=idempotency_key,
                created_at=_now(),
                updated_at=_now(),
            )
            self._runs[self._key(owner, slug)] = record
            return record, False

    def get(self, slug: str, *, owner: str) -> LayoutRunRecord:
        with self._lock:
            record = self._get(owner, slug)
            # `@dataclass(slots=True)` 没有 __dict__：用 dataclasses.replace 做
            # 「出库即脱管」的浅拷贝，再单独复制可变的 versions 列表。
            return replace(record, versions=list(record.versions))

    def list_for_owner(
        self, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[LayoutRunRecord]:
        with self._lock:
            rows = sorted(
                (r for (o, _), r in self._runs.items() if o == owner),
                key=lambda r: r.created_at,
                reverse=True,
            )
            return [
                replace(r, versions=list(r.versions))
                for r in rows[offset : offset + limit]
            ]

    def save_result(
        self,
        slug: str,
        *,
        owner: str,
        result: SpatialLayoutResult,
        validation: ValidationReport,
        reason: str,
        expected_version: int = 0,
    ) -> LayoutRunRecord:
        with self._lock:
            record = self._get(owner, slug)
            if expected_version and record.latest_version != expected_version:
                raise LayoutVersionConflictError(
                    f"layout version conflict: expected {expected_version}, "
                    f"actual {record.latest_version}"
                )
            version = record.latest_version + 1
            raw = result.model_dump(mode="json")
            raw_validation = validation.model_dump(mode="json")
            record.versions.append(
                LayoutVersionRecord(
                    version=version,
                    layout_id=result.layout_id,
                    checksum=result.compute_checksum(),
                    reason=reason,
                    input_fingerprint=result.metadata.input_fingerprint,
                    config_signature=result.metadata.config_signature,
                    algorithm_version=result.metadata.algorithm_version,
                    created_at=_now(),
                    layout=raw,
                    validation=raw_validation,
                    quality=result.quality.model_dump(mode="json"),
                )
            )
            record.latest_version = version
            record.status = "ready" if validation.valid else "failed"
            record.layout = raw
            record.validation = raw_validation
            record.quality = result.quality.model_dump(mode="json")
            record.input_fingerprint = result.metadata.input_fingerprint
            record.algorithm_version = result.metadata.algorithm_version
            record.error_code = None
            record.error_message = None
            record.updated_at = _now()
            # `@dataclass(slots=True)` 没有 __dict__：用 dataclasses.replace 做
            # 「出库即脱管」的浅拷贝，再单独复制可变的 versions 列表。
            return replace(record, versions=list(record.versions))

    def mark_stale(self, slug: str, *, owner: str, reason: str) -> LayoutRunRecord:
        with self._lock:
            record = self._get(owner, slug)
            if record.status == "ready":
                record.status = "stale"
            record.error_message = reason
            record.updated_at = _now()
            # `@dataclass(slots=True)` 没有 __dict__：用 dataclasses.replace 做
            # 「出库即脱管」的浅拷贝，再单独复制可变的 versions 列表。
            return replace(record, versions=list(record.versions))

    def mark_failed(
        self, slug: str, *, owner: str, error_code: str, error_message: str
    ) -> LayoutRunRecord:
        with self._lock:
            record = self._get(owner, slug)
            record.status = "failed"
            record.error_code = error_code
            record.error_message = error_message
            record.updated_at = _now()
            # `@dataclass(slots=True)` 没有 __dict__：用 dataclasses.replace 做
            # 「出库即脱管」的浅拷贝，再单独复制可变的 versions 列表。
            return replace(record, versions=list(record.versions))

    def get_version(
        self, slug: str, version: int, *, owner: str
    ) -> LayoutVersionRecord:
        with self._lock:
            record = self._get(owner, slug)
            for item in record.versions:
                if item.version == version:
                    return item
            raise LayoutNotFoundError(f"layout {slug} version {version} not found")

    def list_versions(
        self, slug: str, *, owner: str
    ) -> list[LayoutVersionRecord]:
        with self._lock:
            record = self._get(owner, slug)
            return sorted(record.versions, key=lambda v: v.version)

    def clear(self) -> None:
        with self._lock:
            self._runs.clear()


__all__ = [
    "InMemoryLayoutStore",
    "LayoutRunRecord",
    "LayoutStore",
    "LayoutVersionRecord",
    "dedupe_key_for",
    "run_slug_for",
]
