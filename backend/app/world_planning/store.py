"""规划草稿 Store 契约 + 进程内实现（供单测与 Mock 联调）。

**这里的内存实现不是「假装有数据库」**：三件事都完整实现了一遍 ——
1. 状态机（`generating → pending_review → confirmed | rejected | failed`）与终态保护；
2. `revision` 乐观锁（`expected_revision` 不符就抛 `PlanningRevisionConflictError`）；
3. 每次内容变更追加一条不可变版本快照（`versions`）。

所以 `InMemoryPlanningStore` 与 `PgPlanningStore` 有同一份可测语义，唯一的差异是
「不落盘」和「不校验 FK」。这一点与 M4.5 的 `InMemoryGraphStore` 一致。

**为什么 Store 里没有 AI**：Store 的职责是「记住事实」，AI 的职责是「提出建议」。
两者混在一起后，测试要么需要 Provider 才能跑持久化，要么需要数据库才能测 AI 分支 ——
这正是 M4.5 之前 `InMemoryAcquisitionStore` 被 M4.4 直接 import 造成的耦合。
"""
from __future__ import annotations

import hashlib
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable

from app.world_planning.exceptions import (
    PlanningNotFoundError,
    PlanningOwnershipError,
    PlanningRevisionConflictError,
)
from app.world_planning.schemas import (
    TERMINAL_STATUSES,
    PlanningDraftContent,
    PlanningDraftStatus,
    PlanningGenerationMetadata,
    ValidationReport,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def draft_slug_for(*, owner: str, graph_id: str, graph_version: int) -> str:
    """草稿 slug：`wp-{sha256(owner|graph|version)[:12]}`。

    **不含序号、不含时间**：同一 owner 同一图谱同一版本重复生成应该落到同一份草稿
    （`ensure_draft` 幂等），而不是每点一次「生成」就多一条记录。换版本才换 slug。
    """
    digest = hashlib.sha256(
        "\x1f".join([owner, graph_id, str(graph_version)]).encode("utf-8")
    ).hexdigest()
    return f"wp-{digest[:12]}"


def dedupe_key_for(
    *, owner: str, graph_id: str, graph_version: int, config_signature: str
) -> str:
    digest = hashlib.sha256(
        "\x1f".join([owner, graph_id, str(graph_version), config_signature]).encode("utf-8")
    ).hexdigest()
    return digest[:32]


@dataclass(slots=True)
class PlanningVersion:
    """一次快照。`snapshot` 是当次 `PlanningDraftContent` 的 dict。"""

    version: int
    status: str
    reason: str
    revision: int
    created_at: str
    cluster_count: int = 0
    district_count: int = 0
    building_count: int = 0
    snapshot: dict[str, Any] | None = None


@dataclass(slots=True)
class PlanningDraftRecord:
    """一份规划草稿的完整状态。出库即脱管（`content` 是 Pydantic 实例的新副本）。"""

    draft_id: str
    owner: str
    graph_id: str
    graph_version: int
    world_id: str
    status: PlanningDraftStatus
    revision: int
    dedupe_key: str
    config_signature: str = ""
    idempotency_key: str | None = None
    content: PlanningDraftContent | None = None
    validation: ValidationReport | None = None
    metadata: PlanningGenerationMetadata = field(
        default_factory=PlanningGenerationMetadata
    )
    preferences: dict[str, Any] = field(default_factory=dict)
    generation_config: dict[str, Any] = field(default_factory=dict)
    committed_blueprint_version: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    confirmed_at: str | None = None
    created_at: str = ""
    updated_at: str = ""
    versions: list[PlanningVersion] = field(default_factory=list)

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    @property
    def confirmable(self) -> bool:
        return self.status == PlanningDraftStatus.PENDING_REVIEW

    def next_version_no(self) -> int:
        return (max((v.version for v in self.versions), default=0) or 0) + 1


@runtime_checkable
class PlanningStore(Protocol):
    """跨模块可见的全部能力。**只声明编排真正需要的方法**：契约面越大，越容易被
    「顺手多拿一个方法」慢慢侵蚀成隐式耦合（M4.5 的结论）。"""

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
        """返回 (草稿, 是否复用已存在的)。"""
        ...

    def get(self, draft_id: str, *, owner: str) -> PlanningDraftRecord: ...

    def list_for_owner(
        self, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[PlanningDraftRecord]: ...

    def save_content(
        self,
        draft_id: str,
        *,
        owner: str,
        content: PlanningDraftContent,
        validation: ValidationReport,
        metadata: PlanningGenerationMetadata,
        reason: str,
    ) -> PlanningDraftRecord: ...

    def mark_failed(
        self,
        draft_id: str,
        *,
        owner: str,
        error_code: str,
        error_message: str,
        metadata: PlanningGenerationMetadata | None = None,
    ) -> PlanningDraftRecord: ...

    def confirm(
        self,
        draft_id: str,
        *,
        owner: str,
        expected_revision: int,
        blueprint_version: int,
        actor: str,
    ) -> PlanningDraftRecord: ...

    def reject(
        self,
        draft_id: str,
        *,
        owner: str,
        expected_revision: int,
        reason: str,
        actor: str,
    ) -> PlanningDraftRecord: ...

    def versions(self, draft_id: str, *, owner: str) -> list[PlanningVersion]: ...

    def clear(self) -> None: ...


class InMemoryPlanningStore:
    """进程内实现。测试与 `REPOSITORY_BACKEND=mock` 联调用。"""

    def __init__(self) -> None:
        self._drafts: dict[str, PlanningDraftRecord] = {}
        self._slug_index: dict[tuple[str, str], str] = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------- 内部
    def _require(self, draft_id: str, *, owner: str) -> PlanningDraftRecord:
        record = self._drafts.get(draft_id)
        if record is None:
            raise PlanningNotFoundError(draft_id)
        if record.owner != owner:
            # 与 M4.4 一致：越权读对外表现为「不存在」，避免把「存在但不是你的」
            # 这条信息泄露出去（§6 用户隔离）。
            raise PlanningNotFoundError(draft_id)
        return record

    def _append_version(
        self, record: PlanningDraftRecord, *, reason: str
    ) -> PlanningVersion:
        counts = record.content.object_counts() if record.content else {}
        version = PlanningVersion(
            version=record.next_version_no(),
            status=record.status.value,
            reason=reason,
            revision=record.revision,
            created_at=_now(),
            cluster_count=int(counts.get("clusters", 0)),
            district_count=int(counts.get("districts", 0)),
            building_count=int(counts.get("buildings", 0)),
            snapshot=(
                record.content.model_dump(mode="json") if record.content else None
            ),
        )
        record.versions.append(version)
        return version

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
        with self._lock:
            if idempotency_key:
                for record in self._drafts.values():
                    if (
                        record.owner == owner
                        and record.idempotency_key == idempotency_key
                    ):
                        return record, True
            slug = draft_slug_for(
                owner=owner, graph_id=graph_id, graph_version=graph_version
            )
            existing_id = self._slug_index.get((owner, slug))
            if existing_id is not None:
                record = self._drafts[existing_id]
                if record.status not in TERMINAL_STATUSES:
                    # 同一目标、同一版本、上一条还在审 → 复用（§4.7 幂等）
                    return record, True
            draft = PlanningDraftRecord(
                draft_id=slug,
                owner=owner,
                graph_id=graph_id,
                graph_version=graph_version,
                world_id=world_id,
                status=PlanningDraftStatus.GENERATING,
                revision=1,
                dedupe_key=dedupe_key,
                config_signature=config_signature,
                idempotency_key=idempotency_key,
                preferences=dict(preferences),
                generation_config=dict(generation_config),
                created_at=_now(),
                updated_at=_now(),
            )
            self._drafts[slug] = draft
            self._slug_index[(owner, slug)] = slug
            return draft, False

    def get(self, draft_id: str, *, owner: str) -> PlanningDraftRecord:
        with self._lock:
            return self._require(draft_id, owner=owner)

    def list_for_owner(
        self, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[PlanningDraftRecord]:
        with self._lock:
            rows = [r for r in self._drafts.values() if r.owner == owner]
            rows.sort(key=lambda r: (r.updated_at, r.draft_id), reverse=True)
            return rows[offset : offset + limit]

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
        with self._lock:
            record = self._require(draft_id, owner=owner)
            if record.status in TERMINAL_STATUSES:
                from app.world_planning.exceptions import PlanningStateError

                raise PlanningStateError(
                    f"draft {draft_id} is {record.status.value} and can no longer be edited",
                    current_status=record.status.value,
                    allowed=["pending_review"],
                )
            record.content = content
            record.validation = validation
            record.metadata = metadata
            record.status = PlanningDraftStatus.PENDING_REVIEW
            record.revision += 1
            record.error_code = None
            record.error_message = None
            record.updated_at = _now()
            self._append_version(record, reason=reason)
            return record

    def mark_failed(
        self,
        draft_id: str,
        *,
        owner: str,
        error_code: str,
        error_message: str,
        metadata: PlanningGenerationMetadata | None = None,
    ) -> PlanningDraftRecord:
        with self._lock:
            record = self._require(draft_id, owner=owner)
            record.status = PlanningDraftStatus.FAILED
            record.error_code = error_code
            record.error_message = error_message
            if metadata is not None:
                record.metadata = metadata
            record.updated_at = _now()
            self._append_version(record, reason=f"generation_failed: {error_code}")
            return record

    def confirm(
        self,
        draft_id: str,
        *,
        owner: str,
        expected_revision: int,
        blueprint_version: int,
        actor: str,
    ) -> PlanningDraftRecord:
        with self._lock:
            record = self._require(draft_id, owner=owner)
            if record.status == PlanningDraftStatus.CONFIRMED:
                # 幂等：已确认就返回，不产生第二个蓝图版本（§8「已提交草稿不产第二版」）
                return record
            if record.status != PlanningDraftStatus.PENDING_REVIEW:
                from app.world_planning.exceptions import PlanningStateError

                raise PlanningStateError(
                    f"draft {draft_id} is {record.status.value}; only pending_review "
                    "drafts can be confirmed",
                    current_status=record.status.value,
                    allowed=["pending_review"],
                )
            if expected_revision and expected_revision != record.revision:
                raise PlanningRevisionConflictError(
                    f"draft {draft_id} is at revision {record.revision}, "
                    f"request expected {expected_revision}",
                    expected=expected_revision,
                    actual=record.revision,
                )
            if record.validation is None or not record.validation.valid:
                from app.world_planning.exceptions import PlanningValidationError

                raise PlanningValidationError(
                    "draft cannot be confirmed while its validation report is invalid",
                    issues=(
                        [i.model_dump(mode="json") for i in record.validation.errors]
                        if record.validation
                        else []
                    ),
                )
            record.status = PlanningDraftStatus.CONFIRMED
            record.committed_blueprint_version = blueprint_version
            record.confirmed_at = _now()
            record.updated_at = _now()
            self._append_version(record, reason=f"confirmed by {actor or owner}")
            return record

    def reject(
        self,
        draft_id: str,
        *,
        owner: str,
        expected_revision: int,
        reason: str,
        actor: str,
    ) -> PlanningDraftRecord:
        with self._lock:
            record = self._require(draft_id, owner=owner)
            if record.status == PlanningDraftStatus.REJECTED:
                return record
            if record.status != PlanningDraftStatus.PENDING_REVIEW:
                from app.world_planning.exceptions import PlanningStateError

                raise PlanningStateError(
                    f"draft {draft_id} is {record.status.value}; only pending_review "
                    "drafts can be rejected",
                    current_status=record.status.value,
                    allowed=["pending_review"],
                )
            if expected_revision and expected_revision != record.revision:
                raise PlanningRevisionConflictError(
                    f"draft {draft_id} is at revision {record.revision}, "
                    f"request expected {expected_revision}",
                    expected=expected_revision,
                    actual=record.revision,
                )
            record.status = PlanningDraftStatus.REJECTED
            record.error_code = "planning_rejected"
            record.error_message = reason.strip() or "rejected"
            record.updated_at = _now()
            self._append_version(record, reason=f"rejected by {actor or owner}")
            return record

    def versions(self, draft_id: str, *, owner: str) -> list[PlanningVersion]:
        with self._lock:
            record = self._require(draft_id, owner=owner)
            return list(record.versions)

    def clear(self) -> None:
        with self._lock:
            self._drafts.clear()
            self._slug_index.clear()


def owner_of(record: PlanningDraftRecord) -> str:
    """独立函数而不是属性：`record.owner` 是归属字段，但这层语义不写在 dataclass 上，
    免得将来有人以为「owner 可以不传」。"""
    return record.owner


__all__ = [
    "InMemoryPlanningStore",
    "PlanningDraftRecord",
    "PlanningStore",
    "PlanningVersion",
    "dedupe_key_for",
    "draft_slug_for",
    "owner_of",
]


def new_uuid() -> str:
    return uuid.uuid4().hex
