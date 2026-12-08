"""add world planning 2 tables  (M5.2)

Revision ID: b7d3e9f24a15
Revises: 8f21c4d7ab90
Create Date: 2026-12-07 22:48:00.000000

M5.2 新增两张表，承载「AI 语义建议 → 可审核规划草稿」的持久化：

1. **`world_plan_drafts`** —— 一次规划任务。`slug` 由
   `(owner, graph_id, graph_version)` 哈希派生（**不含序号与时间**），于是同一个
   目标重复生成落到同一份草稿，`revision` 递增、旧版进 `world_plan_versions`。
   `content` 是 `PlanningDraftContent` 的 JSON 快照，`validation` 是
   `ValidationReport` 快照 —— 两者分开存，因为**校验结论与内容不是同一件事**：
   内容没变但校验器升级后结论会变，合并存会让「上次为什么没过」不可追溯。

2. **`world_plan_versions`** —— 每次内容变更一条不可变快照（generated /
   user_edit / regenerated / confirmed / rejected / failed）。理由与
   `plan_versions` / `graph_versions` 一致：历史能独立重放，不靠 diff 重建。

**为什么 `owner` 是 String 不是 FK**：与 `plan_drafts` 同理由 —— `users` 只有
一条 seed，登录在 M5 才落地，设 FK 会让所有未登录流程 500。

**为什么 `metadata` 列名而 ORM 属性叫 `metadata_json`**：Declarative 把
`metadata` 保留给 `MetaData`（M4.4 踩过的坑），列名保持 `metadata` 与既有
`plan_drafts` / `graph_nodes` 一致。

回滚策略：两张表都是 M5.2 新增，`downgrade()` 直接 drop，无数据依赖；
drop 顺序 versions → drafts（versions 有 FK 指向 drafts）。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'b7d3e9f24a15'
down_revision = '8f21c4d7ab90'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ------------------------------------------------------- world_plan_drafts
    op.create_table(
        "world_plan_drafts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("graph_id", sa.String(length=128), nullable=False),
        sa.Column("graph_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("world_id", sa.String(length=96), nullable=False, server_default=""),
        sa.Column(
            "status", sa.String(length=16), nullable=False, server_default="generating"
        ),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("dedupe_key", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "content", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "validation", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "preferences",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "generation_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "config_signature", sa.String(length=64), nullable=False, server_default=""
        ),
        sa.Column("confirmed_at", sa.String(length=32), nullable=True),
        sa.Column("committed_blueprint_version", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner", "slug", name="uq_world_plan_draft_owner_slug"),
        sa.UniqueConstraint(
            "owner", "idempotency_key", name="uq_world_plan_draft_owner_idem"
        ),
        sa.CheckConstraint(
            "status IN ('generating','pending_review','confirmed','rejected','failed')",
            name="ck_world_plan_draft_status",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_world_plan_draft_revision"),
    )
    op.create_index(
        "ix_world_plan_draft_owner_status",
        "world_plan_drafts",
        ["owner", "status"],
    )
    op.create_index(
        "ix_world_plan_draft_graph",
        "world_plan_drafts",
        ["graph_id", "graph_version"],
    )

    # ----------------------------------------------------- world_plan_versions
    op.create_table(
        "world_plan_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "status", sa.String(length=16), nullable=False, server_default="generating"
        ),
        sa.Column("reason", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("cluster_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("district_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("building_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["draft_id"], ["world_plan_drafts.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "draft_id", "version", name="uq_world_plan_version_draft_no"
        ),
        sa.CheckConstraint("version >= 1", name="ck_world_plan_version_no"),
    )
    op.create_index("ix_world_plan_version_draft", "world_plan_versions", ["draft_id"])


def downgrade() -> None:
    # 顺序：有 FK 的子表先 drop。
    op.drop_index("ix_world_plan_version_draft", table_name="world_plan_versions")
    op.drop_table("world_plan_versions")
    op.drop_index("ix_world_plan_draft_graph", table_name="world_plan_drafts")
    op.drop_index("ix_world_plan_draft_owner_status", table_name="world_plan_drafts")
    op.drop_table("world_plan_drafts")
