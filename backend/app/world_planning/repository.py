"""规划草稿的 PG 仓储：**只做行 ↔ 领域对象翻译，只 flush 不 commit。**

事务边界在 `pg_store.py`（每次调用一个 `unit_of_work`）。这里如果自己 commit，
一次「生成草稿」会拆成若干个独立事务，中途失败就会留下「草稿状态改了但版本没写」
这种半截状态。

**`_as_uuid` 为什么先试 slug 再试 UUID**：`world_plan_drafts.slug` 是 `wp-<12hex>`，
`id` 是 UUID。对外暴露的是 slug（M4.5 规则 R2），但内部 FK 要 UUID。两者都能进
这一个函数，先按 slug 查（更常见），失败再按 UUID 查（内部调用）。非法 UUID 字符串
在这里被吞成 None，而不是抛 `ValueError` —— 查询「不存在的东西」应该返回空，
不该让调用方去处理格式异常。
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.world_planning import (
    WorldPlanningDraftModel,
    WorldPlanningVersionModel,
)

#: 乐观锁用 `pg_advisory_xact_lock`。键必须是 64 位有符号整数，且**不能用内置
#: `hash()`** —— PYTHONHASHSEED 会让同一 owner 在两次进程里拿到不同键，锁形同虚设。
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


class PlanningRepository:
    """一张表 + 两张表的一次性封装。所有方法都要求传 `owner`。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------- 查询
    def find_by_any(self, draft_id: str, *, owner: str) -> WorldPlanningDraftModel | None:
        """slug 或 UUID 都认。跨 owner 返回 None（由 Store 转成 NotFound）。"""
        stmt = select(WorldPlanningDraftModel).where(
            WorldPlanningDraftModel.slug == draft_id,
            WorldPlanningDraftModel.owner == owner,
        )
        row = self._session.scalars(stmt).first()
        if row is not None:
            return row
        pk = _as_uuid(draft_id)
        if pk is None:
            return None
        stmt = select(WorldPlanningDraftModel).where(
            WorldPlanningDraftModel.id == pk,
            WorldPlanningDraftModel.owner == owner,
        )
        return self._session.scalars(stmt).first()

    def find_by_idempotency(
        self, idempotency_key: str, *, owner: str
    ) -> WorldPlanningDraftModel | None:
        if not idempotency_key:
            return None
        stmt = select(WorldPlanningDraftModel).where(
            WorldPlanningDraftModel.owner == owner,
            WorldPlanningDraftModel.idempotency_key == idempotency_key,
        )
        return self._session.scalars(stmt).first()

    def find_by_slug(self, slug: str, *, owner: str) -> WorldPlanningDraftModel | None:
        stmt = select(WorldPlanningDraftModel).where(
            WorldPlanningDraftModel.owner == owner,
            WorldPlanningDraftModel.slug == slug,
        )
        return self._session.scalars(stmt).first()

    def list_for_owner(
        self, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[WorldPlanningDraftModel]:
        stmt = (
            select(WorldPlanningDraftModel)
            .where(WorldPlanningDraftModel.owner == owner)
            .order_by(
                WorldPlanningDraftModel.updated_at.desc(),
                WorldPlanningDraftModel.slug.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        return list(self._session.scalars(stmt).all())

    def versions(self, draft_pk: uuid.UUID) -> list[WorldPlanningVersionModel]:
        stmt = (
            select(WorldPlanningVersionModel)
            .where(WorldPlanningVersionModel.draft_id == draft_pk)
            .order_by(WorldPlanningVersionModel.version.asc())
        )
        return list(self._session.scalars(stmt).all())

    def next_version_no(self, draft_pk: uuid.UUID) -> int:
        stmt = select(func.max(WorldPlanningVersionModel.version)).where(
            WorldPlanningVersionModel.draft_id == draft_pk
        )
        current = self._session.scalar(stmt) or 0
        return int(current) + 1

    # ------------------------------------------------------------- 写入
    def acquire_lock(self, owner: str, dedupe_key: str) -> None:
        """事务级咨询锁：同一 (owner, dedupe_key) 的并发生成串行化。

        `pg_advisory_xact_lock` 在事务结束时自动释放，不需要 finally 解锁；
        也不需要 `try/finally` 包裹 —— 事务上下文管理器会回滚时一起放掉。
        """
        self._session.execute(
            select(func.pg_advisory_xact_lock(lock_key(owner, dedupe_key)))
        )

    def create_draft(
        self,
        *,
        owner: str,
        slug: str,
        graph_id: str,
        graph_version: int,
        world_id: str,
        dedupe_key: str,
        idempotency_key: str | None,
        preferences: dict[str, Any],
        generation_config: dict[str, Any],
        config_signature: str,
    ) -> WorldPlanningDraftModel:
        row = WorldPlanningDraftModel(
            owner=owner,
            slug=slug,
            graph_id=graph_id,
            graph_version=graph_version,
            world_id=world_id,
            status="generating",
            revision=1,
            dedupe_key=dedupe_key,
            idempotency_key=idempotency_key,
            preferences=preferences or {},
            generation_config=generation_config or {},
            config_signature=config_signature,
        )
        self._session.add(row)
        self._session.flush()
        return row

    def add_version(
        self,
        draft_pk: uuid.UUID,
        *,
        version: int,
        status: str,
        reason: str,
        revision: int,
        counts: dict[str, int],
        snapshot: dict[str, Any] | None,
    ) -> WorldPlanningVersionModel:
        row = WorldPlanningVersionModel(
            draft_id=draft_pk,
            version=version,
            status=status,
            reason=reason,
            revision=revision,
            cluster_count=int(counts.get("clusters", 0)),
            district_count=int(counts.get("districts", 0)),
            building_count=int(counts.get("buildings", 0)),
            snapshot=snapshot,
        )
        self._session.add(row)
        self._session.flush()
        return row

    def update_draft(
        self, row: WorldPlanningDraftModel, **fields: Any
    ) -> WorldPlanningDraftModel:
        for key, value in fields.items():
            setattr(row, key, value)
        self._session.flush()
        return row


__all__ = ["PlanningRepository", "lock_key"]
