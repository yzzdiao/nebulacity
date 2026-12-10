"""布局结果的 PG 实现。每次调用一个短事务，理由与 M5.2 `PgPlanningStore` 相同：
一次布局可能跑几百毫秒到几秒，包着事务会占连接；编排在事务外，落库各成一段。

`ensure_run` 的咨询锁防止同 `(owner, dedupe_key)` 并发生成撞唯一约束。
输出对外一律 slug（`lay-...`），UUID 只在仓储内部。
"""
from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select

from app.core.uow import unit_of_work
from app.layout.exceptions import (
    LayoutNotFoundError,
    LayoutPersistenceError,
    LayoutVersionConflictError,
)
from app.layout.repository import LayoutRepository
from app.layout.schemas import SpatialLayoutResult
from app.layout.store import LayoutRunRecord, LayoutVersionRecord, run_slug_for
from app.models.layout import LayoutResultModel, LayoutRunModel
from app.world_planning.schemas import ValidationReport


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat(timespec="seconds")


def _to_version(row: LayoutResultModel) -> LayoutVersionRecord:
    return LayoutVersionRecord(
        version=row.version,
        layout_id=row.layout_id,
        checksum=row.checksum,
        reason=row.reason,
        input_fingerprint=row.input_fingerprint,
        config_signature=row.config_signature,
        algorithm_version=row.algorithm_version,
        created_at=_iso(row.created_at),
        layout=dict(row.layout or {}),
        validation=dict(row.validation) if row.validation else None,
        quality=dict(row.quality or {}),
    )


def _to_record(
    row: LayoutRunModel, versions: list[LayoutResultModel] | None = None
) -> LayoutRunRecord:
    return LayoutRunRecord(
        slug=row.slug,
        owner=row.owner,
        world_id=row.world_id,
        draft_id=row.draft_id,
        graph_id=row.graph_id,
        graph_version=row.graph_version,
        status=row.status,
        latest_version=row.latest_version,
        config_signature=row.config_signature,
        input_fingerprint=row.input_fingerprint,
        algorithm_version=row.algorithm_version,
        config=dict(row.config or {}),
        quality=dict(row.quality or {}),
        layout=dict(row.layout) if row.layout else None,
        validation=dict(row.validation) if row.validation else None,
        error_code=row.error_code,
        error_message=row.error_message,
        idempotency_key=row.idempotency_key,
        created_at=_iso(row.created_at),
        updated_at=_iso(row.updated_at),
        versions=[_to_version(v) for v in (versions or [])],
    )


class PgLayoutStore:
    def __init__(self, session_factory: Callable[[], Any] | None = None) -> None:
        self._session_factory = session_factory

    @contextmanager
    def _tx(self) -> Iterator[Any]:
        with unit_of_work(
            self._session_factory() if self._session_factory else None  # type: ignore[arg-type]
        ) as uow:
            yield uow.session

    def _require(self, session: Any, slug: str, *, owner: str) -> LayoutRunModel:
        row = LayoutRepository(session).find_by_any(slug, owner=owner)
        if row is None:
            raise LayoutNotFoundError(f"layout {slug} not found")
        return row

    # ------------------------------------------------------------- 契约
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
        from app.layout.store import dedupe_key_for

        with self._tx() as session:
            repo = LayoutRepository(session)
            dedupe = dedupe_key_for(
                owner=owner,
                draft_id=draft_id,
                config_signature=config_signature,
                input_fingerprint=input_fingerprint,
            )
            repo.acquire_lock(owner, dedupe)
            if idempotency_key:
                existing = repo.find_by_idempotency(idempotency_key, owner=owner)
                if existing is not None:
                    return _to_record(existing, repo.versions(existing.id)), True
            slug = run_slug_for(
                owner=owner, draft_id=draft_id, config_signature=config_signature
            )
            existing = repo.find_by_any(slug, owner=owner)
            if existing is not None:
                repo.update_run(
                    existing,
                    world_id=world_id or existing.world_id,
                    graph_id=graph_id,
                    graph_version=graph_version,
                    config=config or {},
                )
                return _to_record(existing, repo.versions(existing.id)), True
            row = repo.create_run(
                owner=owner,
                slug=slug,
                world_id=world_id,
                draft_id=draft_id,
                graph_id=graph_id,
                graph_version=graph_version,
                config_signature=config_signature,
                input_fingerprint=input_fingerprint,
                config=config,
                idempotency_key=idempotency_key,
            )
            return _to_record(row), False

    def get(self, slug: str, *, owner: str) -> LayoutRunRecord:
        with self._tx() as session:
            row = self._require(session, slug, owner=owner)
            return _to_record(row, LayoutRepository(session).versions(row.id))

    def list_for_owner(
        self, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[LayoutRunRecord]:
        with self._tx() as session:
            return [
                _to_record(row)
                for row in LayoutRepository(session).list_for_owner(
                    owner=owner, limit=limit, offset=offset
                )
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
        with self._tx() as session:
            repo = LayoutRepository(session)
            row = self._require(session, slug, owner=owner)
            if expected_version and row.latest_version != expected_version:
                raise LayoutVersionConflictError(
                    f"layout version conflict: expected {expected_version}, "
                    f"actual {row.latest_version}"
                )
            version = repo.next_version_no(row.id)
            raw = result.model_dump(mode="json")
            raw_validation = validation.model_dump(mode="json")
            raw_quality = result.quality.model_dump(mode="json")
            repo.add_result(
                row.id,
                version=version,
                layout_id=result.layout_id,
                checksum=result.compute_checksum(),
                reason=reason,
                input_fingerprint=result.metadata.input_fingerprint,
                config_signature=result.metadata.config_signature,
                algorithm_version=result.metadata.algorithm_version,
                layout=raw,
                validation=raw_validation,
                quality=raw_quality,
            )
            repo.update_run(
                row,
                latest_version=version,
                status="ready" if validation.valid else "failed",
                layout=raw,
                validation=raw_validation,
                quality=raw_quality,
                input_fingerprint=result.metadata.input_fingerprint,
                algorithm_version=result.metadata.algorithm_version,
                error_code=None,
                error_message=None,
            )
            return _to_record(row, repo.versions(row.id))

    def mark_stale(self, slug: str, *, owner: str, reason: str) -> LayoutRunRecord:
        with self._tx() as session:
            repo = LayoutRepository(session)
            row = self._require(session, slug, owner=owner)
            if row.status == "ready":
                row.status = "stale"
            row.error_message = reason
            repo.update_run(row)
            return _to_record(row, repo.versions(row.id))

    def mark_failed(
        self, slug: str, *, owner: str, error_code: str, error_message: str
    ) -> LayoutRunRecord:
        with self._tx() as session:
            repo = LayoutRepository(session)
            row = self._require(session, slug, owner=owner)
            repo.update_run(
                row,
                status="failed",
                error_code=error_code,
                error_message=error_message,
            )
            return _to_record(row, repo.versions(row.id))

    def get_version(
        self, slug: str, version: int, *, owner: str
    ) -> LayoutVersionRecord:
        with self._tx() as session:
            repo = LayoutRepository(session)
            row = self._require(session, slug, owner=owner)
            found = repo.get_version(row.id, version)
            if found is None:
                raise LayoutNotFoundError(f"layout {slug} version {version} not found")
            return _to_version(found)

    def list_versions(
        self, slug: str, *, owner: str
    ) -> list[LayoutVersionRecord]:
        with self._tx() as session:
            repo = LayoutRepository(session)
            row = self._require(session, slug, owner=owner)
            return [_to_version(v) for v in repo.versions(row.id)]

    def clear(self) -> None:
        with self._tx() as session:
            session.execute(delete(LayoutResultModel))
            session.execute(delete(LayoutRunModel))


__all__ = ["PgLayoutStore"]
