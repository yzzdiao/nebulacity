"""规划草稿的 PG 实现。**每次调用一个短事务**（`unit_of_work`）。

生成一次规划要跑三到四次模型外呼，几十秒到几分钟。把一个长事务从「读图谱」一直
抱到「写完草稿」，会在这整段时间里占住一条数据库连接并持有行锁 —— 一个用户在等，
其他所有写请求排队。所以事务边界切在「每次读写一小下」：编排在事务外，落库各成一
段。这与 M4.2 的 `PgPlanDraftStore` 是同一取舍，不是新发明的规则。

**`ensure_draft` 里的咨询锁**：同一 `(owner, dedupe_key)` 的并发生成必须串行化，
否则两次生成会各自 `find → 没有 → create`，撞 `uq_world_plan_draft_owner_slug`。
用 `pg_advisory_xact_lock` 而不是显式行锁：它随事务结束自动释放，异常回滚也不留锁。

**为什么 `content` 出库要 `model_validate` 而不是直接暴露 dict**：调用方要能
`content.buildings[0].hub_ref` 这样访问。dict 会逼出 `["buildings"][0]["hubRef"]`
这种字符串键访问，一改字段名就静默返回 None（M4.5 踩过：`graph_relations` 写成
`source_id`，测试全绿但查询永远空）。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import delete, select

from app.core.uow import unit_of_work
from app.models.world_planning import (
    WorldPlanningDraftModel,
    WorldPlanningVersionModel,
)
from app.world_planning.exceptions import (
    PlanningNotFoundError,
    PlanningPersistenceError,
    PlanningStateError,
    PlanningValidationError,
)
from app.world_planning.repository import PlanningRepository
from app.world_planning.schemas import (
    TERMINAL_STATUSES,
    PlanningDraftContent,
    PlanningDraftStatus,
    PlanningGenerationMetadata,
    ValidationReport,
)
from app.world_planning.store import (
    PlanningDraftRecord,
    PlanningVersion,
)


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat(timespec="seconds")


def _load_content(raw: dict[str, Any] | None) -> PlanningDraftContent | None:
    if not raw:
        return None
    try:
        return PlanningDraftContent.model_validate(raw)
    except Exception as exc:  # noqa: BLE001 - 历史行可能是旧 schema 写的
        raise PlanningPersistenceError(
            "stored planning content no longer matches the current schema; "
            "regenerate the draft"
        ) from exc


def _load_validation(raw: dict[str, Any] | None) -> ValidationReport | None:
    if not raw:
        return None
    return ValidationReport.model_validate(raw)


def _load_metadata(raw: dict[str, Any] | None) -> PlanningGenerationMetadata:
    if not raw:
        return PlanningGenerationMetadata()
    return PlanningGenerationMetadata.model_validate(raw)


def _to_version(row: WorldPlanningVersionModel) -> PlanningVersion:
    return PlanningVersion(
        version=row.version,
        status=row.status,
        reason=row.reason,
        revision=row.revision,
        created_at=_iso(row.created_at),
        cluster_count=row.cluster_count,
        district_count=row.district_count,
        building_count=row.building_count,
        snapshot=row.snapshot,
    )


def _to_record(
    row: WorldPlanningDraftModel, versions: list[WorldPlanningVersionModel] | None = None
) -> PlanningDraftRecord:
    """行 → 领域记录。**对外一律用 slug 作为 `draft_id`**（UUID 不出仓库）。"""
    return PlanningDraftRecord(
        draft_id=row.slug,
        owner=row.owner,
        graph_id=row.graph_id,
        graph_version=row.graph_version,
        world_id=row.world_id,
        status=PlanningDraftStatus(row.status),
        revision=row.revision,
        dedupe_key=row.dedupe_key,
        config_signature=row.config_signature,
        idempotency_key=row.idempotency_key,
        content=_load_content(row.content),
        validation=_load_validation(row.validation),
        metadata=_load_metadata(row.metadata_json),
        preferences=dict(row.preferences or {}),
        generation_config=dict(row.generation_config or {}),
        committed_blueprint_version=row.committed_blueprint_version,
        error_code=row.error_code,
        error_message=row.error_message,
        confirmed_at=row.confirmed_at,
        created_at=_iso(row.created_at),
        updated_at=_iso(row.updated_at),
        versions=[_to_version(v) for v in (versions or [])],
    )


class PgPlanningStore:
    """PostgreSQL 后端。构造参数是 session 工厂，不是 session 本身。

    原因：本类的每个方法自己开事务。若持有一个外部 session，它的事务边界就被调用
    方决定了，「短事务」这个设计当场失效。
    """

    def __init__(self, session_factory: Callable[[], Any] | None = None) -> None:
        self._session_factory = session_factory

    @contextmanager
    def _tx(self) -> Iterator[Any]:
        """短事务上下文，`with` 里拿到的是 Session。

        `unit_of_work` 的产出是 `UnitOfWork` 包装器；这里只要 Session，所以解一层，
        免得每个方法都写 `uow.session`。
        """
        with unit_of_work(self._session_factory() if self._session_factory else None) as uow:  # type: ignore[arg-type]
            yield uow.session

    # ------------------------------------------------------------- 内部
    def _require(
        self, session: Any, draft_id: str, *, owner: str
    ) -> WorldPlanningDraftModel:
        repo = PlanningRepository(session)
        row = repo.find_by_any(draft_id, owner=owner)
        if row is None:
            # 与内存实现一致：越权对外表现为「不存在」，不泄漏存在性。
            raise PlanningNotFoundError(draft_id)
        return row

    def _append_version(
        self,
        session: Any,
        row: WorldPlanningDraftModel,
        *,
        repo: PlanningRepository,
        reason: str,
    ) -> None:
        content = _load_content(row.content)
        counts = content.object_counts() if content is not None else {}
        repo.add_version(
            row.id,
            version=repo.next_version_no(row.id),
            status=row.status,
            reason=reason,
            revision=row.revision,
            counts=counts,
            snapshot=content.model_dump(mode="json") if content is not None else None,
        )

    # ------------------------------------------------------------- 契约
    def ensure_draft(
        self,
        *,
        owner: str,
        graph_id: str,
        graph_version: int,
        world_id: str,
        config_signature: str,
        dedupe_key: str,
        idempotency_key: str | None,
        preferences: dict[str, Any],
        generation_config: dict[str, Any],
    ) -> tuple[PlanningDraftRecord, bool]:
        from app.world_planning.store import draft_slug_for

        with self._tx() as session:
            repo = PlanningRepository(session)
            repo.acquire_lock(owner, dedupe_key)
            if idempotency_key:
                existing = repo.find_by_idempotency(idempotency_key, owner=owner)
                if existing is not None:
                    return _to_record(existing), True
            slug = draft_slug_for(
                owner=owner, graph_id=graph_id, graph_version=graph_version
            )
            existing = repo.find_by_slug(slug, owner=owner)
            if existing is not None:
                # 完善 seq 里的 world/config：同一版图谱允许换配置重生成，但草稿行
                # 复用（slug 不含 config），所以要更新配置字段而不是新建一行。
                repo.update_draft(
                    existing,
                    world_id=world_id or existing.world_id,
                    config_signature=config_signature,
                    preferences=preferences or {},
                    generation_config=generation_config or {},
                )
                return _to_record(existing), True
            row = repo.create_draft(
                owner=owner,
                slug=slug,
                graph_id=graph_id,
                graph_version=graph_version,
                world_id=world_id,
                dedupe_key=dedupe_key,
                idempotency_key=idempotency_key,
                preferences=preferences,
                generation_config=generation_config,
                config_signature=config_signature,
            )
            return _to_record(row), False

    def get(self, draft_id: str, *, owner: str) -> PlanningDraftRecord:
        with self._tx() as session:
            row = self._require(session, draft_id, owner=owner)
            versions = PlanningRepository(session).versions(row.id)
            return _to_record(row, versions)

    def list_for_owner(
        self, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[PlanningDraftRecord]:
        with self._tx() as session:
            rows = PlanningRepository(session).list_for_owner(
                owner=owner, limit=limit, offset=offset
            )
            return [_to_record(row) for row in rows]

    def save_content(
        self,
        draft_id: str,
        *,
        owner: str,
        content: PlanningDraftContent,
        validation: ValidationReport,
        metadata: PlanningGenerationMetadata,
        reason: str,
    ) -> PlanningDraftRecord:
        with self._tx() as session:
            repo = PlanningRepository(session)
            row = self._require(session, draft_id, owner=owner)
            if row.status in {s.value for s in TERMINAL_STATUSES}:
                raise PlanningStateError(
                    f"draft {draft_id} is {row.status} and can no longer be edited",
                    current_status=row.status,
                    allowed=["pending_review"],
                )
            row.content = content.model_dump(mode="json")
            row.validation = validation.model_dump(mode="json")
            row.metadata_json = metadata.model_dump(mode="json")
            row.status = PlanningDraftStatus.PENDING_REVIEW.value
            row.revision = row.revision + 1
            row.error_code = None
            row.error_message = None
            repo.update_draft(row)
            self._append_version(session, row, repo=repo, reason=reason)
            return _to_record(row, repo.versions(row.id))

    def mark_failed(
        self,
        draft_id: str,
        *,
        owner: str,
        error_code: str,
        error_message: str,
        metadata: PlanningGenerationMetadata | None = None,
    ) -> PlanningDraftRecord:
        with self._tx() as session:
            repo = PlanningRepository(session)
            row = self._require(session, draft_id, owner=owner)
            row.status = PlanningDraftStatus.FAILED.value
            row.error_code = error_code
            row.error_message = error_message
            if metadata is not None:
                row.metadata_json = metadata.model_dump(mode="json")
            repo.update_draft(row)
            self._append_version(
                session, row, repo=repo, reason=f"generation_failed: {error_code}"
            )
            return _to_record(row, repo.versions(row.id))

    def confirm(
        self,
        draft_id: str,
        *,
        owner: str,
        expected_revision: int,
        blueprint_version: int,
        actor: str,
    ) -> PlanningDraftRecord:
        with self._tx() as session:
            repo = PlanningRepository(session)
            row = self._require(session, draft_id, owner=owner)
            if row.status == PlanningDraftStatus.CONFIRMED.value:
                return _to_record(row, repo.versions(row.id))
            if row.status != PlanningDraftStatus.PENDING_REVIEW.value:
                raise PlanningStateError(
                    f"draft {draft_id} is {row.status}; only pending_review drafts "
                    "can be confirmed",
                    current_status=row.status,
                    allowed=["pending_review"],
                )
            if expected_revision and expected_revision != row.revision:
                from app.world_planning.exceptions import PlanningRevisionConflictError

                raise PlanningRevisionConflictError(
                    f"draft {draft_id} is at revision {row.revision}, "
                    f"request expected {expected_revision}",
                    expected=expected_revision,
                    actual=row.revision,
                )
            report = _load_validation(row.validation)
            if report is None or not report.valid:
                raise PlanningValidationError(
                    "draft cannot be confirmed while its validation report is invalid",
                    issues=(
                        [i.model_dump(mode="json") for i in report.errors]
                        if report is not None
                        else []
                    ),
                )
            row.status = PlanningDraftStatus.CONFIRMED.value
            row.committed_blueprint_version = blueprint_version
            row.confirmed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            repo.update_draft(row)
            self._append_version(
                session, row, repo=repo, reason=f"confirmed by {actor or owner}"
            )
            return _to_record(row, repo.versions(row.id))

    def reject(
        self,
        draft_id: str,
        *,
        owner: str,
        expected_revision: int,
        reason: str,
        actor: str,
    ) -> PlanningDraftRecord:
        with self._tx() as session:
            repo = PlanningRepository(session)
            row = self._require(session, draft_id, owner=owner)
            if row.status == PlanningDraftStatus.REJECTED.value:
                return _to_record(row, repo.versions(row.id))
            if row.status != PlanningDraftStatus.PENDING_REVIEW.value:
                raise PlanningStateError(
                    f"draft {draft_id} is {row.status}; only pending_review drafts "
                    "can be rejected",
                    current_status=row.status,
                    allowed=["pending_review"],
                )
            if expected_revision and expected_revision != row.revision:
                from app.world_planning.exceptions import PlanningRevisionConflictError

                raise PlanningRevisionConflictError(
                    f"draft {draft_id} is at revision {row.revision}, "
                    f"request expected {expected_revision}",
                    expected=expected_revision,
                    actual=row.revision,
                )
            row.status = PlanningDraftStatus.REJECTED.value
            row.error_code = "planning_rejected"
            row.error_message = reason.strip() or "rejected"
            repo.update_draft(row)
            self._append_version(
                session, row, repo=repo, reason=f"rejected by {actor or owner}"
            )
            return _to_record(row, repo.versions(row.id))

    def versions(self, draft_id: str, *, owner: str) -> list[PlanningVersion]:
        with self._tx() as session:
            row = self._require(session, draft_id, owner=owner)
            return [_to_version(v) for v in PlanningRepository(session).versions(row.id)]

    def clear(self) -> None:
        with self._tx() as session:
            session.execute(delete(WorldPlanningVersionModel))
            session.execute(delete(WorldPlanningDraftModel))


__all__ = ["PgPlanningStore"]
