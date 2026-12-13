"""演化 PG 仓储：行 ↔ 领域对象翻译，只 flush 不 commit。

lock_key 用 blake2b（禁内置 hash()），分隔符 \\x1f 与 layout/world_planning
一致。演化执行器在单事务内先取锁再做 CAS，锁空间按 (owner, world_id) 派生，
与布局/规划的锁空间天然隔离。
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.evolution import (
    EvolutionHistoryModel,
    EvolutionOperationModel,
    EvolutionRunModel,
)


def lock_key(owner: str, world_id: str) -> int:
    digest = hashlib.blake2b(
        f"{owner}\x1f{world_id}".encode("utf-8"), digest_size=8
    ).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


def _as_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def _iso(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return value.isoformat(timespec="seconds") if hasattr(value, "isoformat") else str(value)


class EvolutionRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def acquire_lock(self, owner: str, world_id: str) -> None:
        key = lock_key(owner, world_id)
        self._session.execute(select(func.pg_advisory_xact_lock(key)))

    # --------------------------------------------------------------- runs
    def find_run(self, slug: str, *, owner: str) -> EvolutionRunModel | None:
        row = self._session.scalars(
            select(EvolutionRunModel).where(
                EvolutionRunModel.slug == slug, EvolutionRunModel.owner == owner
            )
        ).first()
        if row is not None:
            return row
        pk = _as_uuid(slug)
        if pk is None:
            return None
        return self._session.scalars(
            select(EvolutionRunModel).where(
                EvolutionRunModel.id == pk, EvolutionRunModel.owner == owner
            )
        ).first()

    def find_by_idempotency(self, key: str, *, owner: str) -> EvolutionRunModel | None:
        if not key:
            return None
        return self._session.scalars(
            select(EvolutionRunModel).where(
                EvolutionRunModel.idempotency_key == key,
                EvolutionRunModel.owner == owner,
            )
        ).first()

    def list_runs(
        self, *, owner: str, world_id: str | None = None, limit: int = 50
    ) -> list[EvolutionRunModel]:
        query = select(EvolutionRunModel).where(EvolutionRunModel.owner == owner)
        if world_id:
            query = query.where(EvolutionRunModel.world_id == world_id)
        query = query.order_by(EvolutionRunModel.updated_at.desc(), EvolutionRunModel.slug.asc())
        return list(self._session.scalars(query.limit(limit)).all())

    def add_run(self, **fields: Any) -> EvolutionRunModel:
        row = EvolutionRunModel(**fields)
        self._session.add(row)
        self._session.flush()
        return row

    def update_run(self, row: EvolutionRunModel, **fields: Any) -> EvolutionRunModel:
        for key, value in fields.items():
            setattr(row, key, value)
        self._session.flush()
        return row

    # --------------------------------------------------------- operations
    def list_operations(self, run_slug: str, *, owner: str) -> list[EvolutionOperationModel]:
        return list(self._session.scalars(
            select(EvolutionOperationModel).where(
                EvolutionOperationModel.run_id == run_slug,
                EvolutionOperationModel.owner == owner,
            ).order_by(EvolutionOperationModel.seq.asc())
        ).all())

    def add_operations(self, records: list[dict[str, Any]]) -> None:
        for record in records:
            self._session.add(EvolutionOperationModel(**record))
        self._session.flush()

    def delete_operations_for_run(self, run_slug: str, *, owner: str) -> None:
        """对齐 InMemoryStore 的同键覆盖语义：执行态流水覆盖 prepare 期规划流水。"""
        self._session.query(EvolutionOperationModel).where(
            EvolutionOperationModel.run_id == run_slug,
            EvolutionOperationModel.owner == owner,
        ).delete(synchronize_session=False)
        self._session.flush()

    def list_operations_for_world(
        self, *, owner: str, world_id: str, from_version: int, to_version: int
    ) -> list[EvolutionOperationModel]:
        return list(self._session.scalars(
            select(EvolutionOperationModel).where(
                EvolutionOperationModel.owner == owner,
                EvolutionOperationModel.world_id == world_id,
                EvolutionOperationModel.version > from_version,
                EvolutionOperationModel.version <= to_version,
            ).order_by(EvolutionOperationModel.version.asc(), EvolutionOperationModel.seq.asc())
        ).all())

    # ------------------------------------------------------------ history
    def list_history(self, *, owner: str, world_id: str) -> list[EvolutionHistoryModel]:
        return list(self._session.scalars(
            select(EvolutionHistoryModel).where(
                EvolutionHistoryModel.owner == owner,
                EvolutionHistoryModel.world_id == world_id,
            ).order_by(EvolutionHistoryModel.current_version.asc())
        ).all())

    def find_history_version(
        self, version: int, *, owner: str, world_id: str
    ) -> EvolutionHistoryModel | None:
        return self._session.scalars(
            select(EvolutionHistoryModel).where(
                EvolutionHistoryModel.owner == owner,
                EvolutionHistoryModel.world_id == world_id,
                EvolutionHistoryModel.current_version == version,
            )
        ).first()

    def current_version(self, *, owner: str, world_id: str) -> int:
        row = self._session.scalars(
            select(func.max(EvolutionHistoryModel.current_version)).where(
                EvolutionHistoryModel.owner == owner,
                EvolutionHistoryModel.world_id == world_id,
            )
        ).first()
        return int(row or 0)

    def add_history(self, **fields: Any) -> EvolutionHistoryModel:
        row = EvolutionHistoryModel(**fields)
        self._session.add(row)
        self._session.flush()
        return row

    # --------------------------------------------------------------- world
    def get_world(self, *, slug: str, owner: str):
        from app.models.world import WorldModel
        return self._session.scalars(
            select(WorldModel).where(
                WorldModel.slug == slug, WorldModel.owner == owner
            )
        ).first()

    def clear(self) -> None:
        for model in (
            EvolutionHistoryModel, EvolutionOperationModel, EvolutionRunModel,
        ):
            self._session.query(model).delete()
        self._session.flush()


__all__ = ["EvolutionRepository", "lock_key"]
