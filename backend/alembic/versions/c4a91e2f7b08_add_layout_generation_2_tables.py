"""add layout generation 2 tables  (M5.3)

Revision ID: c4a91e2f7b08
Revises: b7d3e9f24a15
Create Date: 2026-12-08 23:06:00.000000

M5.3 新增两张表，承载「规划草稿 → 确定性空间布局」的持久化：

1. **`layout_runs`** —— 一次布局任务的运行壳（`status` / `latest_version` 可变）。
   `slug` 由 `(owner, draft_id, config_signature)` 哈希派生，不含序号与时间，
   于是同一目标同一配置落到同一份 run；`idempotency_key` 走唯一约束做幂等。
   `layout` / `validation` / `quality` 存最近一次结果，读最新不用 join。

2. **`layout_results`** —— 每次成功生成/重生成的**不可变结果快照**。与 run 分开，
   否则历史版本只能靠覆盖前截图，§四要求的版本追溯会断。

**为什么结果存 JSONB 单列**：`SpatialLayoutResult` 整体被 M5.4 一次读走，没有按
建筑单条查询的场景；拆 5 张表就要维护 5 个事务与版本对齐，`trace_index` 已在
JSON 内给出 ref → buildingId 映射。

**为什么 `owner` 是 String 不是 FK**：与 `plan_drafts` / `world_plan_drafts` 同理。

回滚策略：两张表都是 M5.3 新增，`downgrade()` 逆序 drop（results → runs），
无外部依赖。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'c4a91e2f7b08'
down_revision = 'b7d3e9f24a15'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ------------------------------------------------------------ layout_runs
    op.create_table(
        "layout_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("slug", sa.String(length=96), nullable=False),
        sa.Column(
            "world_id", sa.String(length=96), nullable=False, server_default=""
        ),
        sa.Column("draft_id", sa.String(length=64), nullable=False),
        sa.Column(
            "graph_id", sa.String(length=128), nullable=False, server_default=""
        ),
        sa.Column("graph_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "status", sa.String(length=16), nullable=False, server_default="generating"
        ),
        sa.Column("latest_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "config_signature", sa.String(length=64), nullable=False, server_default=""
        ),
        sa.Column(
            "input_fingerprint",
            sa.String(length=64),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "algorithm_version",
            sa.String(length=32),
            nullable=False,
            server_default="",
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "layout",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "validation",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "quality",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_layout_runs")),
        sa.UniqueConstraint("owner", "slug", name="uq_layout_run_owner_slug"),
        sa.UniqueConstraint(
            "owner", "idempotency_key", name="uq_layout_run_owner_idem"
        ),
        sa.CheckConstraint(
            "status IN ('generating','ready','stale','failed')",
            name="ck_layout_run_status",
        ),
        sa.CheckConstraint("latest_version >= 0", name="ck_layout_run_version"),
    )
    op.create_index(
        "ix_layout_run_owner_status", "layout_runs", ["owner", "status"], unique=False
    )
    op.create_index(
        "ix_layout_run_world", "layout_runs", ["owner", "world_id"], unique=False
    )

    # ---------------------------------------------------------- layout_results
    op.create_table(
        "layout_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("layout_id", sa.String(length=96), nullable=False),
        sa.Column(
            "input_fingerprint",
            sa.String(length=64),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "config_signature",
            sa.String(length=64),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "algorithm_version",
            sa.String(length=32),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "checksum", sa.String(length=64), nullable=False, server_default=""
        ),
        sa.Column(
            "layout",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "validation",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "quality",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "reason",
            sa.String(length=64),
            nullable=False,
            server_default="generated",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["layout_runs.id"], name=op.f("fk_layout_result_run")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_layout_results")),
        sa.UniqueConstraint(
            "run_id", "version", name="uq_layout_result_run_version"
        ),
        sa.CheckConstraint("version >= 1", name="ck_layout_result_version"),
    )
    op.create_index(
        "ix_layout_result_run", "layout_results", ["run_id", "version"], unique=False
    )
    op.create_index(
        "ix_layout_result_fingerprint", "layout_results", ["input_fingerprint"],
        unique=False,
    )


def downgrade() -> None:
    # 逆序：先删有 FK 的 results，再删 runs。
    op.drop_index("ix_layout_result_fingerprint", table_name="layout_results")
    op.drop_index("ix_layout_result_run", table_name="layout_results")
    op.drop_table("layout_results")
    op.drop_index("ix_layout_run_world", table_name="layout_runs")
    op.drop_index("ix_layout_run_owner_status", table_name="layout_runs")
    op.drop_table("layout_runs")
