"""布局 PG 仓储：只做行 ↔ 领域对象翻译，只 flush 不 commit。

事务边界在 `pg_store.py`。咨询锁键用 blake2b（禁内置 `hash()`，PYTHONHASHSEED
会让锁在两次进程里指向不同键）。
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.layout import LayoutResultModel, LayoutRunModel


def lock_key(owner: str, dedupe_key: str) -> int:
    digest = hashlib.blake2b(
        f"{owner}\x1f{dedupe_key}".encode("utf-8"), digest_size=8
    ).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


def _as_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


class LayoutRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------- 查询
    def find_by_any(self, slug: str, *, owner: str) -> LayoutRunModel | None:
        row = self._session.scalars(
            select(LayoutRunModel).where(
                LayoutRunModel.slug == slug, LayoutRunModel.owner == owner
            )
        ).first()
        if row is not None:
            return row
        pk = _as_uuid(slug)
        if pk is None:
            return None
        return self._session.scalars(
            select(LayoutRunModel).where(
                LayoutRunModel.id == pk, LayoutRunModel.owner == owner
            )
        ).first()

    def find_by_idempotency(
        self, key: str, *, owner: str
    ) -> LayoutRunModel | None:
        if not key:
            return None
        return self._session.scalars(
            select(LayoutRunModel).where(
                LayoutRunModel.owner == owner,
                LayoutRunModel.idempotency_key == key,
            )
        ).first()

    def list_for_owner(
        self, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[LayoutRunModel]:
        return list(
            self._session.scalars(
                select(LayoutRunModel)
                .where(LayoutRunModel.owner == owner)
                .order_by(LayoutRunModel.updated_at.desc(), LayoutRunModel.slug.asc())
                .limit(limit)
                .offset(offset)
            ).all()
        )

    def versions(self, run_pk: uuid.UUID) -> list[LayoutResultModel]:
        return list(
            self._session.scalars(
                select(LayoutResultModel)
                .where(LayoutResultModel.run_id == run_pk)
                .order_by(LayoutResultModel.version.asc())
            ).all()
        )

    def get_version(
        self, run_pk: uuid.UUID, version: int
    ) -> LayoutResultModel | None:
        return self._session.scalars(
            select(LayoutResultModel).where(
                LayoutResultModel.run_id == run_pk,
                LayoutResultModel.version == version,
            )
        ).first()

    def next_version_no(self, run_pk: uuid.UUID) -> int:
        return int(
            self._session.scalar(
                select(func.max(LayoutResultModel.version)).where(
                    LayoutResultModel.run_id == run_pk
                )
            )
            or 0
        ) + 1

    # ------------------------------------------------------------- 写入
    def acquire_lock(self, owner: str, dedupe_key: str) -> None:
        self._session.execute(
            select(func.pg_advisory_xact_lock(lock_key(owner, dedupe_key)))
        )

    def create_run(
        self,
        *,
        owner: str,
        slug: str,
        world_id: str,
        draft_id: str,
        graph_id: str,
        graph_version: int,
        config_signature: str,
        input_fingerprint: str,
        config: dict[str, Any],
        idempotency_key: str | None,
    ) -> LayoutRunModel:
        row = LayoutRunModel(
            owner=owner,
            slug=slug,
            world_id=world_id,
            draft_id=draft_id,
            graph_id=graph_id,
            graph_version=graph_version,
            status="generating",
            latest_version=0,
            config_signature=config_signature,
            input_fingerprint=input_fingerprint,
            algorithm_version="",
            config=config or {},
            idempotency_key=idempotency_key,
        )
        self._session.add(row)
        self._session.flush()
        return row

    def add_result(
        self,
        run_pk: uuid.UUID,
        *,
        version: int,
        layout_id: str,
        checksum: str,
        reason: str,
        input_fingerprint: str,
        config_signature: str,
        algorithm_version: str,
        layout: dict[str, Any],
        validation: dict[str, Any] | None,
        quality: dict[str, Any],
    ) -> LayoutResultModel:
        row = LayoutResultModel(
            run_id=run_pk,
            version=version,
            layout_id=layout_id,
            input_fingerprint=input_fingerprint,
            config_signature=config_signature,
            algorithm_version=algorithm_version,
            checksum=checksum,
            layout=layout,
            validation=validation,
            quality=quality or {},
            reason=reason,
        )
        self._session.add(row)
        self._session.flush()
        return row

    def update_run(self, row: LayoutRunModel, **fields: Any) -> LayoutRunModel:
        for key, value in fields.items():
            setattr(row, key, value)
        self._session.flush()
        return row


__all__ = ["LayoutRepository", "lock_key"]
