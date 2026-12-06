"""草稿持久化的数据访问层（M4.5.1）。

**为什么单独一层 Repository，而不是把 SQL 直接写进 Store**：M4.5 §3 要求
「保留 Repository 抽象与测试 Mock」。Store 负责的是*生命周期语义*（什么状态
能改、revision 怎么涨、版本什么时候记），Repository 只负责*行怎么读写*。
两者分开之后，换存储只需要换 Repository，生命周期规则只有一份。

**draft_id 与主键的关系**：对外暴露的 `draft_id` 一直是 `plan-<hex16>` 这种
字符串（M4.2 起就没变过，前端在用它），落库时它存进 `plan_drafts.slug`，
真正的 PK 是内部 UUID。查询两头都认：先按 slug 找，找不到再按 UUID 找。
好处是旧的业务 id 不用迁移，坏处是「一个字段可能是两种东西」——
所以 `find_by_any()` 是唯一的入口，别在别处自己拼条件。

**版本号为什么用 MAX+1 而不是 count+1**：count 依赖「版本号连续无空洞」这个
假设，一旦某次事务回滚留下空洞（或者将来手工删过一行），count+1 就会撞
`uq_plan_version_draft_no`。MAX+1 只依赖「单调」，不依赖「连续」。
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.knowledge_plans import PlanDraftModel, PlanVersionModel

# 并发「查重 + 创建」要用的咨询锁命名空间。选一个不会被别处误用的常数，
# 避免和 PostgreSQL 里其他 advisory lock 撞 key。
_ACQUIRE_LOCK_NAMESPACE = 0x9E3779B1


def _as_uuid(value: str) -> uuid.UUID | None:
    """只在字符串确实是 UUID 时才解析，不做模糊猜测。"""
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def lock_key(owner: str, dedupe_key: str) -> int:
    """把 (owner, dedupe_key) 映射成一个稳定的 32 位有符号整数。

    PostgreSQL 的 `pg_advisory_xact_lock(bigint)` 只吃整数，所以必须先散列。
    用 BLAKE2b 而不是内置 `hash()`：后者在每个进程里有随机盐（PYTHONHASHSEED），
    多 worker 部署时两个进程会算出不同的锁 key，锁就完全失效了。
    """
    raw = f"{owner}\x00{dedupe_key}".encode("utf-8")
    digest = hashlib.blake2b(raw, digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=True)


class PlanRepository:
    """`plan_drafts` / `plan_versions` 的读写。只 flush，事务归调用方。"""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------ 锁

    def acquire_lock(self, owner: str, dedupe_key: str) -> None:
        """在当前事务内取一把咨询锁，事务结束自动释放。

        用它而不是「先 SELECT 再 INSERT」的原因：两个请求并发到达时，
        后一个的 SELECT 看不到前一个尚未提交的 INSERT，于是两份草稿都建了出来。
        加锁后第二个请求会阻塞到第一个提交，再看就能看到那一行。
        """
        self.session.execute(
            text("SELECT pg_advisory_xact_lock(:key)"),
            {"key": lock_key(owner, dedupe_key)},
        )

    # ------------------------------------------------------------ 读取

    def find_by_any(self, draft_id: str, *, owner: str) -> PlanDraftModel | None:
        """按 slug 或 UUID 找，且必须属于 owner。

        `owner` 参与 WHERE 而不是取出来之后再比：后者会把「不属于我」的行
        装进内存，日志/异常里就多了一次数据泄漏的机会。
        """
        stmt = select(PlanDraftModel).where(PlanDraftModel.owner == owner)
        parsed = _as_uuid(draft_id)
        if parsed is not None:
            stmt = stmt.where(
                (PlanDraftModel.slug == draft_id) | (PlanDraftModel.id == parsed)
            )
        else:
            stmt = stmt.where(PlanDraftModel.slug == draft_id)
        return self.session.execute(stmt).scalars().first()

    def find_by_idempotency(self, *, owner: str, key: str) -> PlanDraftModel | None:
        stmt = select(PlanDraftModel).where(
            PlanDraftModel.owner == owner, PlanDraftModel.idempotency_key == key
        )
        return self.session.execute(stmt).scalars().first()

    def find_active(self, *, owner: str, dedupe_key: str) -> PlanDraftModel | None:
        """在途（generating）或已产出（draft）的同目标草稿。

        必须包含 generating：并发两个请求时先到的那份还停在 generating，
        只认 draft 会让后到者查不到并再建一份，用户最终看到两份计划。
        """
        stmt = (
            select(PlanDraftModel)
            .where(
                PlanDraftModel.owner == owner,
                PlanDraftModel.dedupe_key == dedupe_key,
                PlanDraftModel.status.in_(("generating", "draft")),
            )
            .order_by(PlanDraftModel.created_at.desc())
        )
        return self.session.execute(stmt).scalars().first()

    def list_for_owner(self, *, owner: str, limit: int = 50) -> list[PlanDraftModel]:
        stmt = (
            select(PlanDraftModel)
            .where(PlanDraftModel.owner == owner)
            .order_by(PlanDraftModel.created_at.desc())
            .limit(limit)
        )
        return list(self.session.execute(stmt).scalars().all())

    def versions(self, draft_pk: uuid.UUID) -> list[PlanVersionModel]:
        stmt = (
            select(PlanVersionModel)
            .where(PlanVersionModel.draft_id == draft_pk)
            .order_by(PlanVersionModel.version.asc())
        )
        return list(self.session.execute(stmt).scalars().all())

    def next_version_no(self, draft_pk: uuid.UUID) -> int:
        """MAX+1。理由见模块 docstring（不依赖连续性，只依赖单调）。"""
        current = self.session.execute(
            select(func.max(PlanVersionModel.version)).where(
                PlanVersionModel.draft_id == draft_pk
            )
        ).scalar()
        return int(current or 0) + 1

    # ------------------------------------------------------------ 写入

    def create_draft(
        self,
        *,
        owner: str,
        slug: str,
        goal: str,
        dedupe_key: str,
        idempotency_key: str | None,
        status: str,
        metadata: dict[str, Any],
    ) -> PlanDraftModel:
        model = PlanDraftModel(
            owner=owner,
            slug=slug,
            goal=goal,
            dedupe_key=dedupe_key,
            idempotency_key=idempotency_key,
            status=status,
            revision=1,
            metadata_json=metadata,
        )
        self.session.add(model)
        self.session.flush()
        return model

    def add_version(
        self,
        *,
        draft_pk: uuid.UUID,
        status: str,
        reason: str,
        revision: int,
        node_count: int,
        snapshot: dict[str, Any] | None,
    ) -> PlanVersionModel:
        model = PlanVersionModel(
            draft_id=draft_pk,
            version=self.next_version_no(draft_pk),
            status=status,
            reason=reason,
            revision=revision,
            node_count=node_count,
            snapshot=snapshot,
        )
        self.session.add(model)
        self.session.flush()
        return model

    def update_draft(self, model: PlanDraftModel, /, **fields: Any) -> PlanDraftModel:
        """按字段名更新。`metadata` 走 `metadata_json`（Declarative 保留字）。"""
        for key, value in fields.items():
            column = "metadata_json" if key == "metadata" else key
            setattr(model, column, value)
        self.session.flush()
        return model


__all__ = ["PlanRepository", "lock_key"]
