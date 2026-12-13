"""add world evolution 3 tables  (M5.6)

Revision ID: e7a3b91d2f04
Revises: d9f2a71c3e60
Create Date: 2026-12-12 22:49:00.000000

M5.6 新增三张演化表 + `worlds.current_evolution_version` 一列：

1. **`evolution_runs`** —— 一次演化一行，base/target 版本 + 幂等键 +
   change_set/plan 快照。`(owner, idempotency_key)` UNIQUE 是提交幂等的依据。
2. **`evolution_operations`** —— 逐操作流水，before/after JSONB 存语义 diff。
3. **`evolution_history`** —— 版本账本，回滚作为新记录追加；
   `(owner, world_id, current_version)` UNIQUE 保证版本单调唯一。

`worlds.current_evolution_version` 与 `current_blueprint_version` 分离：前者记
知识/学习驱动的增量演化，后者记一次完整重新生成，两条版本线独立前进。

回滚策略：`downgrade()` 逆序 drop_index→drop_table，最后 drop_column；三张表没有
指向外部表的 FK（`world_id` 是 slug 字符串弱引用），无级联风险。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e7a3b91d2f04"
down_revision = "d9f2a71c3e60"
branch_labels = None
depends_on = None

_JSONB = postgresql.JSONB(astext_type=sa.Text())

_RUN_STATUS = (
    "'detected','planned','validated','running','applied','rolled_back','failed'"
)
_OPERATION_KIND = (
    "'CREATE','UPDATE','DELETE','RELINK','REPOSITION','VISUAL_STATE_UPDATE'"
)
_ENTITY_KIND = "'district','building','room','anchor','route','visual'"
_OP_STATUS = "'pending','applied','skipped','failed','rolled_back'"
_HISTORY_ACTION = "'evolve','rollback'"
_HISTORY_STATUS = "'success','failed','rolled_back'"


def upgrade() -> None:
    # --------------------------------------------------------- evolution_runs
    op.create_table(
        "evolution_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=96), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("world_id", sa.String(length=128), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=False),
        sa.Column("target_version", sa.Integer(), nullable=False),
        sa.Column(
            "status", sa.String(length=16), nullable=False, server_default="detected"
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("change_set", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("plan", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column(
            "checksum", sa.String(length=64), nullable=False, server_default=""
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evolution_runs")),
        sa.UniqueConstraint("owner", "slug", name="uq_evolution_run_owner_slug"),
        sa.UniqueConstraint(
            "owner", "idempotency_key", name="uq_evolution_run_idempotency"
        ),
        sa.CheckConstraint("base_version >= 0", name="ck_evolution_run_base_version"),
        sa.CheckConstraint(
            "target_version >= base_version", name="ck_evolution_run_target_version"
        ),
        sa.CheckConstraint(f"status IN ({_RUN_STATUS})", name="ck_evolution_run_status"),
    )
    op.create_index(
        "ix_evolution_run_owner_world", "evolution_runs", ["owner", "world_id"], unique=False
    )
    op.create_index(
        "ix_evolution_run_owner_status", "evolution_runs", ["owner", "status"], unique=False
    )

    # ---------------------------------------------------- evolution_operations
    op.create_table(
        "evolution_operations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.String(length=96), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("world_id", sa.String(length=128), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("entity_type", sa.String(length=16), nullable=False),
        sa.Column("entity_id", sa.String(length=96), nullable=False),
        sa.Column("operation", sa.String(length=24), nullable=False),
        sa.Column(
            "source", sa.String(length=16), nullable=False, server_default="knowledge"
        ),
        sa.Column("before", _JSONB, nullable=True),
        sa.Column("after", _JSONB, nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "status", sa.String(length=16), nullable=False, server_default="pending"
        ),
        sa.Column(
            "error_message", sa.Text(), nullable=False, server_default=""
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evolution_operations")),
        sa.UniqueConstraint("run_id", "seq", name="uq_evolution_operation_run_seq"),
        sa.CheckConstraint(
            f"entity_type IN ({_ENTITY_KIND})", name="ck_evolution_operation_entity"
        ),
        sa.CheckConstraint(
            f"operation IN ({_OPERATION_KIND})", name="ck_evolution_operation_kind"
        ),
        sa.CheckConstraint(
            "source IN ('knowledge','learning')", name="ck_evolution_operation_source"
        ),
        sa.CheckConstraint(
            f"status IN ({_OP_STATUS})", name="ck_evolution_operation_status"
        ),
        sa.CheckConstraint("seq >= 1", name="ck_evolution_operation_seq"),
        sa.CheckConstraint("version >= 0", name="ck_evolution_operation_version"),
    )
    op.create_index(
        "ix_evolution_operation_owner_world", "evolution_operations",
        ["owner", "world_id"], unique=False,
    )
    op.create_index(
        "ix_evolution_operation_run_entity", "evolution_operations",
        ["run_id", "entity_id"], unique=False,
    )

    # ------------------------------------------------------- evolution_history
    op.create_table(
        "evolution_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("world_id", sa.String(length=128), nullable=False),
        sa.Column("previous_version", sa.Integer(), nullable=False),
        sa.Column("current_version", sa.Integer(), nullable=False),
        sa.Column("run_slug", sa.String(length=96), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column(
            "executed_operations", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "snapshot_digest", sa.String(length=64), nullable=False, server_default=""
        ),
        sa.Column(
            "execution_status", sa.String(length=16), nullable=False,
            server_default="success",
        ),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evolution_history")),
        sa.UniqueConstraint(
            "owner", "world_id", "current_version", name="uq_evolution_history_version"
        ),
        sa.CheckConstraint(
            "previous_version >= 0", name="ck_evolution_history_previous_version"
        ),
        sa.CheckConstraint(
            "current_version >= 1", name="ck_evolution_history_current_version"
        ),
        sa.CheckConstraint(f"action IN ({_HISTORY_ACTION})", name="ck_evolution_history_action"),
        sa.CheckConstraint(
            f"execution_status IN ({_HISTORY_STATUS})", name="ck_evolution_history_status"
        ),
    )
    op.create_index(
        "ix_evolution_history_owner_world", "evolution_history",
        ["owner", "world_id", "created_at"], unique=False,
    )

    # ----------------------------------------------------------- worlds column
    op.add_column(
        "worlds",
        sa.Column(
            "current_evolution_version", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.create_check_constraint(
        "ck_world_evolution_version",
        "worlds",
        "current_evolution_version >= 0",
    )


def downgrade() -> None:
    op.drop_constraint("ck_world_evolution_version", "worlds", type_="check")
    op.drop_column("worlds", "current_evolution_version")

    op.drop_index("ix_evolution_history_owner_world", table_name="evolution_history")
    op.drop_table("evolution_history")
    op.drop_index("ix_evolution_operation_run_entity", table_name="evolution_operations")
    op.drop_index("ix_evolution_operation_owner_world", table_name="evolution_operations")
    op.drop_table("evolution_operations")
    op.drop_index("ix_evolution_run_owner_status", table_name="evolution_runs")
    op.drop_index("ix_evolution_run_owner_world", table_name="evolution_runs")
    op.drop_table("evolution_runs")
