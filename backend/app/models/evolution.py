"""M5.6 World Evolution Engine 的 3 个持久化实体。

核心原则（`M5.6.md` §一）：**知识变化驱动世界结构变化；学习状态变化驱动世界表现
变化，二者必须分离**。为使这条原则可持久化、可回溯、可回滚，需要三张各司其职的
表，而不是把演化流水塞进 JSONB 或复用既有版本表：

1. **`evolution_runs`** —— 一次演化 = 一行。记录 base/target 版本、幂等键、
   变更集与执行计划的完整快照、状态机。它是「这次演化做了什么」的单一事实源。

2. **`evolution_operations`** —— 逐操作流水。每个实体的 CREATE/UPDATE/DELETE/
   RELINK/REPOSITION/VISUAL_STATE_UPDATE 一行，`before`/`after` 存语义 diff。
   没有这张表就只能在回滚时重算 diff，而 diff 依赖上游快照 —— 上游一旦被覆盖，
   回滚就失去依据。

3. **`evolution_history`** —— 版本历史账本。每次 evolve 或 rollback 追加一行，
   **回滚也是新版本、不删历史**（§5）。`UNIQUE(owner, world_id, current_version)`
   保证版本号在同一世界内单调且唯一。

为什么 `world_id` 用 `String(128)` 而不是 `Uuid` FK：与 M5.5 的 `learning_progress`
同理 —— owner 体系在 header 模式是自由字符串、生产是 JWT sub，不保证落到 `users`；
`worlds.slug` 是稳定业务标识（由 owner+graph_id+config_signature 哈希得出），用它做
弱引用既能跨 owner 隔离，又不会被 UUID 重新生成打断。FK 强绑定会在「世界重建」时
卡死演化历史，而历史必须比世界对象活得更久。

为什么 `change_set` / `plan` / `before` / `after` 用 JSONB：演化的操作形状会随图谱
schema 演进而变（新增 entity_type、新增 operation），固化成列会让每次扩展都变成
migration。它们只在「展示 diff / 回滚 / 审计」时整体读取，无独立查询需求。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

from .entities import TIMESTAMP_NOW, _new_uuid

_RUN_STATUS = "'detected','planned','validated','running','applied','rolled_back','failed'"
_OPERATION_KIND = (
    "'CREATE','UPDATE','DELETE','RELINK','REPOSITION','VISUAL_STATE_UPDATE'"
)
_ENTITY_KIND = "'district','building','room','anchor','route','visual'"
_OP_STATUS = "'pending','applied','skipped','failed','rolled_back'"
_HISTORY_ACTION = "'evolve','rollback'"
_HISTORY_STATUS = "'success','failed','rolled_back'"


class EvolutionRunModel(Base):
    """一次演化运行：base→target 版本、幂等键、变更集与计划的不可变快照。"""

    __tablename__ = "evolution_runs"
    __table_args__ = (
        UniqueConstraint("owner", "slug", name="uq_evolution_run_owner_slug"),
        UniqueConstraint(
            "owner", "idempotency_key", name="uq_evolution_run_idempotency"
        ),
        CheckConstraint("base_version >= 0", name="ck_evolution_run_base_version"),
        CheckConstraint(
            "target_version >= base_version", name="ck_evolution_run_target_version"
        ),
        CheckConstraint(
            f"status IN ({_RUN_STATUS})", name="ck_evolution_run_status"
        ),
        Index("ix_evolution_run_owner_world", "owner", "world_id"),
        Index("ix_evolution_run_owner_status", "owner", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    # 对外稳定 ID：由 (owner, world_id, idempotency_key) 哈希得出。
    slug: Mapped[str] = mapped_column(String(96), nullable=False)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    world_id: Mapped[str] = mapped_column(String(128), nullable=False)
    base_version: Mapped[int] = mapped_column(Integer, nullable=False)
    target_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="detected", server_default="detected"
    )
    # 幂等键纳入 base_version：同一变更在旧版本上重放不得复用新版本的结果。
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    change_set: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    plan: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    checksum: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default=""
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=TIMESTAMP_NOW,
        onupdate=TIMESTAMP_NOW,
    )


class EvolutionOperationModel(Base):
    """逐操作流水：before/after 是可审计的语义 diff，回滚时无需重算。"""

    __tablename__ = "evolution_operations"
    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="uq_evolution_operation_run_seq"),
        CheckConstraint(
            f"entity_type IN ({_ENTITY_KIND})", name="ck_evolution_operation_entity"
        ),
        CheckConstraint(
            f"operation IN ({_OPERATION_KIND})", name="ck_evolution_operation_kind"
        ),
        CheckConstraint(
            "source IN ('knowledge','learning')", name="ck_evolution_operation_source"
        ),
        CheckConstraint(f"status IN ({_OP_STATUS})", name="ck_evolution_operation_status"),
        CheckConstraint("seq >= 1", name="ck_evolution_operation_seq"),
        CheckConstraint("version >= 0", name="ck_evolution_operation_version"),
        Index("ix_evolution_operation_owner_world", "owner", "world_id"),
        Index("ix_evolution_operation_run_entity", "run_id", "entity_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    run_id: Mapped[str] = mapped_column(String(96), nullable=False)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    world_id: Mapped[str] = mapped_column(String(128), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(96), nullable=False)
    operation: Mapped[str] = mapped_column(String(24), nullable=False)
    source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="knowledge", server_default="knowledge"
    )
    before: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    error_message: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


class EvolutionHistoryModel(Base):
    """版本历史账本：回滚作为新记录追加，不删历史、不改旧行。"""

    __tablename__ = "evolution_history"
    __table_args__ = (
        UniqueConstraint(
            "owner", "world_id", "current_version", name="uq_evolution_history_version"
        ),
        CheckConstraint(
            "previous_version >= 0", name="ck_evolution_history_previous_version"
        ),
        CheckConstraint("current_version >= 1", name="ck_evolution_history_current_version"),
        CheckConstraint(
            f"action IN ({_HISTORY_ACTION})", name="ck_evolution_history_action"
        ),
        CheckConstraint(
            f"execution_status IN ({_HISTORY_STATUS})",
            name="ck_evolution_history_status",
        ),
        Index("ix_evolution_history_owner_world", "owner", "world_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    world_id: Mapped[str] = mapped_column(String(128), nullable=False)
    previous_version: Mapped[int] = mapped_column(Integer, nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False)
    run_slug: Mapped[str] = mapped_column(String(96), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    # 本版本实际执行的操作快照，供审计与回滚反向重放。
    executed_operations: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    snapshot_digest: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default=""
    )
    execution_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="success", server_default="success"
    )
    reason: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


__all__ = [
    "EvolutionHistoryModel",
    "EvolutionOperationModel",
    "EvolutionRunModel",
]
