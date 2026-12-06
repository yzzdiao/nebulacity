"""草稿存储的 PostgreSQL 实现（M4.5.1）。

**为什么保留 `PlanDraftStore`（内存版）而不是直接改掉它**：M4.5 §3 要求
「保留 Repository 抽象与测试 Mock」。单元测试需要毫秒级、无外部依赖的存储，
集成测试与生产需要重启后可恢复的存储。两个实现共用同一组公开方法，
Service 只依赖接口形状，不依赖具体实现。

**每个方法自己开事务，而不是让 Service 持有一个长事务**：生成一次计划要
5 次模型外呼、几十秒。把这段时间包在一个数据库事务里会长期占住连接和行锁，
并发一上来就排队。所以这里的粒度是「一次状态变更一个短事务」，跨请求的
连续性靠 `plan_drafts.status` 而不是靠事务。

**返回值仍是 `PlanDraft` dataclass**：Service 与端点都在用它的字段
（`draft.plan`、`draft.versions`、`draft.revision`）。把它换成 ORM 对象会让
ORM 的生命周期（session 关闭后属性过期）泄漏到业务层，所以这里做一次显式
转换：**出库即脱管**，出了这个方法就与 session 无关。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_session_factory
from app.core.uow import unit_of_work
from app.knowledge_plans.exceptions import PlanNotFoundError, PlanStateError
from app.knowledge_plans.repository import PlanRepository
from app.knowledge_plans.schemas import (
    TERMINAL_STATUSES,
    DraftStatus,
    GenerationMetadata,
    KnowledgePlanDraft,
)
from app.knowledge_plans.store import PlanDraft, PlanVersion
from app.models.knowledge_plans import PlanDraftModel, PlanVersionModel


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str:
    """落库是 DateTime，对外是 ISO8601 字符串 —— 与内存版格式保持一致。"""
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat(timespec="seconds")


def _dump_plan(plan: KnowledgePlanDraft | None) -> dict[str, Any] | None:
    return plan.model_dump(mode="json") if plan is not None else None


def _load_plan(raw: Any) -> KnowledgePlanDraft | None:
    if not raw:
        return None
    return KnowledgePlanDraft.model_validate(raw)


def _to_version(model: PlanVersionModel) -> PlanVersion:
    return PlanVersion(
        version=model.version,
        status=DraftStatus(model.status),
        reason=model.reason,
        revision=model.revision,
        created_at=_iso(model.created_at),
        node_count=model.node_count,
        plan=_load_plan(model.snapshot),
    )


def _to_draft(
    model: PlanDraftModel, versions: list[PlanVersionModel] | None = None
) -> PlanDraft:
    """ORM 行 → 业务 dataclass。versions 为空时不额外查库（列表场景不需要）。"""
    return PlanDraft(
        draft_id=model.slug,
        owner=model.owner,
        status=DraftStatus(model.status),
        revision=model.revision,
        goal=model.goal,
        plan=_load_plan(model.plan),
        metadata=GenerationMetadata.model_validate(model.metadata_json or {}),
        dedupe_key=model.dedupe_key,
        created_at=_iso(model.created_at),
        updated_at=_iso(model.updated_at),
        confirmed_at=model.confirmed_at,
        idempotency_key=model.idempotency_key,
        versions=[_to_version(v) for v in (versions or [])],
    )


class PgPlanDraftStore:
    """`PlanDraftStore` 的 PG 版：方法签名与语义完全一致。"""

    def __init__(self, session_factory=None) -> None:
        # 允许注入 factory：集成测试用 test 库，生产用默认库，同一份代码。
        self._factory = session_factory or get_session_factory()

    # ------------------------------------------------------------ 内部

    def _session(self) -> Session:
        return self._factory()

    def _require(self, session: Session, draft_id: str, *, owner: str) -> PlanDraftModel:
        model = PlanRepository(session).find_by_any(draft_id, owner=owner)
        if model is None:
            # 与「不存在」同码：403 会泄漏「这个 id 存在但不是你的」。
            raise PlanNotFoundError(draft_id)
        return model

    # ------------------------------------------------------------ 写入

    def create(
        self,
        *,
        owner: str,
        goal: str,
        dedupe_key: str,
        idempotency_key: str | None = None,
    ) -> PlanDraft:
        return self._create_draft(
            owner=owner,
            goal=goal,
            dedupe_key=dedupe_key,
            idempotency_key=idempotency_key,
        )

    def _create_draft(
        self,
        *,
        owner: str,
        goal: str,
        dedupe_key: str,
        idempotency_key: str | None,
        session: Session | None = None,
    ) -> PlanDraft:
        """新建草稿 + 版本 1。可复用一个已开事务（acquire 需要）。"""
        def _run(sess: Session) -> PlanDraft:
            repo = PlanRepository(sess)
            model = repo.create_draft(
                owner=owner,
                slug=f"plan-{uuid.uuid4().hex[:16]}",
                goal=goal,
                dedupe_key=dedupe_key,
                idempotency_key=idempotency_key,
                status=DraftStatus.GENERATING.value,
                metadata={},
            )
            version = repo.add_version(
                draft_pk=model.id,
                status=DraftStatus.GENERATING.value,
                reason="created",
                revision=1,
                node_count=0,
                snapshot=None,
            )
            return _to_draft(model, [version])

        if session is not None:
            return _run(session)
        with unit_of_work() as uow:
            return _run(uow.session)

    def acquire(
        self,
        *,
        owner: str,
        goal: str,
        dedupe_key: str,
        idempotency_key: str | None = None,
    ) -> tuple[PlanDraft, bool]:
        """原子地「查复用 → 否则新建」。

        并发正确性靠 `pg_advisory_xact_lock`：先在事务内按 (owner, dedupe_key)
        取锁，再做两次查询。后到的请求会阻塞到先到者提交，随后就能查到那一行，
        于是返回同一份草稿。没有这把锁时，两边都在对方 INSERT 提交前完成查询，
        会各建一份 —— 用户看到两份互不相关的计划。
        """
        with unit_of_work() as uow:
            sess = uow.session
            repo = PlanRepository(sess)
            repo.acquire_lock(owner, dedupe_key)

            if idempotency_key:
                existing = repo.find_by_idempotency(owner=owner, key=idempotency_key)
                if existing is not None:
                    return _to_draft(existing, repo.versions(existing.id)), True

            active = repo.find_active(owner=owner, dedupe_key=dedupe_key)
            if active is not None:
                return _to_draft(active, repo.versions(active.id)), True

            draft = self._create_draft(
                owner=owner,
                goal=goal,
                dedupe_key=dedupe_key,
                idempotency_key=idempotency_key,
                session=sess,
            )
            return draft, False

    def complete_generation(
        self,
        draft_id: str,
        *,
        plan: KnowledgePlanDraft,
        metadata: GenerationMetadata,
    ) -> PlanDraft:
        with unit_of_work() as uow:
            sess = uow.session
            repo = PlanRepository(sess)
            model = self._require_unowned(sess, draft_id)
            model.plan = _dump_plan(plan)
            model.metadata_json = metadata.model_dump(mode="json")
            model.status = DraftStatus.DRAFT.value
            model.updated_at = _now()
            version = repo.add_version(
                draft_pk=model.id,
                status=model.status,
                reason="generated",
                revision=model.revision,
                node_count=len(plan.nodes),
                snapshot=_dump_plan(plan),
            )
            sess.flush()
            return _to_draft(model, [version])

    def fail_generation(
        self,
        draft_id: str,
        *,
        metadata: GenerationMetadata,
        reason: str,
    ) -> PlanDraft:
        with unit_of_work() as uow:
            sess = uow.session
            repo = PlanRepository(sess)
            model = self._require_unowned(sess, draft_id)
            model.metadata_json = metadata.model_dump(mode="json")
            model.status = DraftStatus.FAILED.value
            model.updated_at = _now()
            version = repo.add_version(
                draft_pk=model.id,
                status=model.status,
                reason=f"generation_failed: {reason}"[:64],
                revision=model.revision,
                node_count=len(model.plan.get("nodes", [])) if model.plan else 0,
                snapshot=model.plan,
            )
            sess.flush()
            return _to_draft(model, [version])

    def replace_plan(
        self,
        draft_id: str,
        *,
        owner: str,
        plan: KnowledgePlanDraft,
        reason: str = "user_edit",
    ) -> PlanDraft:
        with unit_of_work() as uow:
            sess = uow.session
            repo = PlanRepository(sess)
            model = self._require(sess, draft_id, owner=owner)
            status = DraftStatus(model.status)
            if status in TERMINAL_STATUSES:
                raise PlanStateError(
                    f"draft in status '{status.value}' can no longer be modified",
                    current_status=status.value,
                )
            model.plan = _dump_plan(plan)
            model.revision += 1
            model.status = DraftStatus.DRAFT.value
            model.updated_at = _now()
            version = repo.add_version(
                draft_pk=model.id,
                status=model.status,
                reason=reason[:64],
                revision=model.revision,
                node_count=len(plan.nodes),
                snapshot=_dump_plan(plan),
            )
            sess.flush()
            return _to_draft(model, [version])

    def confirm(self, draft_id: str, *, owner: str) -> PlanDraft:
        with unit_of_work() as uow:
            sess = uow.session
            repo = PlanRepository(sess)
            model = self._require(sess, draft_id, owner=owner)
            status = DraftStatus(model.status)
            if status is DraftStatus.CONFIRMED:
                # 幂等：重复确认不改数据也不新增版本，否则版本表被点击污染。
                return _to_draft(model, repo.versions(model.id))
            if status in TERMINAL_STATUSES:
                raise PlanStateError(
                    f"draft in status '{status.value}' cannot be confirmed",
                    current_status=status.value,
                )
            stamp = _iso(_now())
            model.status = DraftStatus.CONFIRMED.value
            model.confirmed_at = stamp
            model.updated_at = _now()
            version = repo.add_version(
                draft_pk=model.id,
                status=model.status,
                reason="confirmed",
                revision=model.revision,
                node_count=len(model.plan.get("nodes", [])) if model.plan else 0,
                snapshot=model.plan,
            )
            sess.flush()
            return _to_draft(model, [version])

    def reject(self, draft_id: str, *, owner: str) -> PlanDraft:
        with unit_of_work() as uow:
            sess = uow.session
            repo = PlanRepository(sess)
            model = self._require(sess, draft_id, owner=owner)
            status = DraftStatus(model.status)
            if status is DraftStatus.REJECTED:
                return _to_draft(model, repo.versions(model.id))
            if status in TERMINAL_STATUSES:
                raise PlanStateError(
                    f"draft in status '{status.value}' cannot be rejected",
                    current_status=status.value,
                )
            model.status = DraftStatus.REJECTED.value
            model.updated_at = _now()
            version = repo.add_version(
                draft_pk=model.id,
                status=model.status,
                reason="rejected",
                revision=model.revision,
                node_count=len(model.plan.get("nodes", [])) if model.plan else 0,
                snapshot=model.plan,
            )
            sess.flush()
            return _to_draft(model, [version])

    def remember_materialization(
        self, draft_id: str, *, node_count: int, relation_count: int
    ) -> None:
        with unit_of_work() as uow:
            sess = uow.session
            repo = PlanRepository(sess)
            model = self._require_unowned(sess, draft_id)
            repo.add_version(
                draft_pk=model.id,
                status=model.status,
                reason=f"materialized nodes={node_count} relations={relation_count}"[:64],
                revision=model.revision,
                node_count=node_count,
                snapshot=model.plan,
            )

    # ------------------------------------------------------------ 读取

    def get(self, draft_id: str, *, owner: str) -> PlanDraft:
        with unit_of_work() as uow:
            sess = uow.session
            repo = PlanRepository(sess)
            model = self._require(sess, draft_id, owner=owner)
            return _to_draft(model, repo.versions(model.id))

    def find_active(self, *, owner: str, dedupe_key: str) -> PlanDraft | None:
        with unit_of_work() as uow:
            model = PlanRepository(uow.session).find_active(
                owner=owner, dedupe_key=dedupe_key
            )
            return _to_draft(model) if model else None

    def find_reusable(self, *, owner: str, dedupe_key: str) -> PlanDraft | None:
        with unit_of_work() as uow:
            stmt = (
                select(PlanDraftModel)
                .where(
                    PlanDraftModel.owner == owner,
                    PlanDraftModel.dedupe_key == dedupe_key,
                    PlanDraftModel.status == DraftStatus.DRAFT.value,
                    PlanDraftModel.plan.is_not(None),
                )
                .order_by(PlanDraftModel.created_at.desc())
            )
            model = uow.session.execute(stmt).scalars().first()
            return _to_draft(model) if model else None

    def find_by_idempotency(self, *, owner: str, key: str) -> PlanDraft | None:
        with unit_of_work() as uow:
            model = PlanRepository(uow.session).find_by_idempotency(owner=owner, key=key)
            return _to_draft(model) if model else None

    def list_for_owner(self, *, owner: str, limit: int = 50) -> list[PlanDraft]:
        with unit_of_work() as uow:
            models = PlanRepository(uow.session).list_for_owner(owner=owner, limit=limit)
            return [_to_draft(m) for m in models]

    def versions(self, draft_id: str, *, owner: str) -> list[PlanVersion]:
        with unit_of_work() as uow:
            sess = uow.session
            repo = PlanRepository(sess)
            model = self._require(sess, draft_id, owner=owner)
            return [_to_version(v) for v in repo.versions(model.id)]

    def clear(self) -> None:
        """测试钩子：删本表全部行。只给测试用，生产不调用。"""
        with unit_of_work() as uow:
            uow.session.query(PlanVersionModel).delete()
            uow.session.query(PlanDraftModel).delete()

    # ------------------------------------------------------------ 内部

    def _require_unowned(self, session: Session, draft_id: str) -> PlanDraftModel:
        """内部路径用：调用方已经在事务内，且还没有 owner 上下文。

        只给 `complete_generation` / `fail_generation` / `remember_materialization`
        用 —— 这三个由后台生成任务调用，任务启动时草稿已经过 owner 校验。
        """
        stmt = select(PlanDraftModel)
        parsed = _as_uuid(draft_id)
        if parsed is not None:
            stmt = stmt.where(
                (PlanDraftModel.slug == draft_id) | (PlanDraftModel.id == parsed)
            )
        else:
            stmt = stmt.where(PlanDraftModel.slug == draft_id)
        model = session.execute(stmt).scalars().first()
        if model is None:
            raise PlanNotFoundError(draft_id)
        return model


def _as_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


__all__ = ["PgPlanDraftStore"]
