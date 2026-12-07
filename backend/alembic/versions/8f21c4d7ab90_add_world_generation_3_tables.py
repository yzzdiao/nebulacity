"""add world generation 3 tables  (M5.1)

Revision ID: 8f21c4d7ab90
Revises: 851bc18ac3d9
Create Date: 2026-12-06 19:44:10.000000

M5.1 新增三张表，承载「KnowledgeGraph → 3D 世界」的稳定数据契约：

1. **`worlds`** —— 世界身份。同一个 `graph_id` 可以有多个世界（不同
   `config_signature`），一个世界有自己的蓝图版本链。`slug` 由
   `(owner, graph_id, config.signature)` 哈希派生，重新生成不变。

2. **`world_blueprints`** —— 每次生成 = 一个不可变版本。全量快照存 JSONB，
   理由与 `graph_versions.snapshot` 一致：快照能独立重放。`checksum` 是内容
   哈希（排除耗时与时间戳），同输入必须同值 —— 这是「可复现」的证据面。

3. **`world_objects`** —— 跨版本稳定的对象索引。`first_version` /
   `last_version` / `removed_in_version` 三等分对象生命期；删除只记账不删行，
   于是「这里原来有一栋楼」仍可查。

`world_objects.graph_node_id` 用 `ON DELETE SET NULL` 而不是 RESTRICT：
M4.4 每次 commit 都 `clear_graph_nodes` 重建节点，RESTRICT 会让「重新提交
知识图谱」这个正常流程被卡死；SET NULL 让节点消失时对象保留为历史。

回滚策略：三张表都是 M5.1 新增，`downgrade()` 直接 drop，无数据依赖。
`world_objects` 的 FK 指向 `graph_nodes`（M4.4 表），drop 顺序必须
objects → blueprints → worlds。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '8f21c4d7ab90'
down_revision = '851bc18ac3d9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---------------------------------------------------------------- worlds
    op.create_table(
        "worlds",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=96), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("graph_id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column(
            "generation_config", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("config_signature", sa.String(length=64), nullable=False),
        sa.Column(
            "current_blueprint_version", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "latest_graph_version_no", sa.Integer(), nullable=False, server_default="0"
        ),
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
        sa.CheckConstraint(
            "status IN ('active','archived')", name="ck_world_status"
        ),
        sa.CheckConstraint(
            "current_blueprint_version >= 0", name="ck_world_blueprint_version"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner", "slug", name="uq_world_owner_slug"),
    )
    op.create_index("ix_world_owner_graph", "worlds", ["owner", "graph_id"])

    # ------------------------------------------------------- world_blueprints
    op.create_table(
        "world_blueprints",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("blueprint_version", sa.Integer(), nullable=False),
        sa.Column("graph_id", sa.String(length=128), nullable=False),
        sa.Column("graph_version_no", sa.Integer(), nullable=False),
        sa.Column(
            "schema_version", sa.String(length=16), nullable=False, server_default="m5.1.0"
        ),
        sa.Column(
            "config_version", sa.String(length=16), nullable=False, server_default="m5.1.0"
        ),
        sa.Column(
            "asset_version", sa.String(length=16), nullable=False, server_default="m5.1.0"
        ),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="ready"),
        sa.Column(
            "blueprint", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column(
            "generation_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("stale_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "blueprint_version >= 1", name="ck_world_blueprint_version_no"
        ),
        sa.CheckConstraint(
            "status IN ('draft','ready','stale','archived')",
            name="ck_world_blueprint_status",
        ),
        sa.ForeignKeyConstraint(
            ["world_id"], ["worlds.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "world_id", "blueprint_version", name="uq_world_blueprint_world_no"
        ),
    )
    op.create_index(
        "ix_world_blueprint_owner_world", "world_blueprints", ["owner", "world_id"]
    )
    op.create_index(
        "ix_world_blueprint_graph",
        "world_blueprints",
        ["graph_id", "graph_version_no"],
    )

    # ---------------------------------------------------------- world_objects
    op.create_table(
        "world_objects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("world_id", sa.Uuid(), nullable=False),
        sa.Column("stable_id", sa.String(length=96), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column(
            "parent_stable_id", sa.String(length=96), nullable=False, server_default=""
        ),
        sa.Column(
            "graph_node_ref", sa.String(length=128), nullable=False, server_default=""
        ),
        sa.Column("graph_node_id", sa.Uuid(), nullable=True),
        sa.Column("first_version", sa.Integer(), nullable=False),
        sa.Column("last_version", sa.Integer(), nullable=False),
        sa.Column("removed_in_version", sa.Integer(), nullable=True),
        sa.Column("position", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "kind IN ('district','building','room','anchor')",
            name="ck_world_object_kind",
        ),
        sa.CheckConstraint("first_version >= 1", name="ck_world_object_first_version"),
        sa.ForeignKeyConstraint(["world_id"], ["worlds.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["graph_node_id"], ["graph_nodes.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("world_id", "stable_id", name="uq_world_object_stable"),
    )
    op.create_index(
        "ix_world_object_world_kind", "world_objects", ["world_id", "kind"]
    )
    op.create_index(
        "ix_world_object_graph_ref", "world_objects", ["world_id", "graph_node_ref"]
    )
    op.create_index(
        "ix_world_object_parent", "world_objects", ["world_id", "parent_stable_id"]
    )


def downgrade() -> None:
    # 顺序必须与 FK 依赖相反：objects 引用 blueprints 之外的 worlds 与 graph_nodes。
    op.drop_index("ix_world_object_parent", table_name="world_objects")
    op.drop_index("ix_world_object_graph_ref", table_name="world_objects")
    op.drop_index("ix_world_object_world_kind", table_name="world_objects")
    op.drop_table("world_objects")

    op.drop_index("ix_world_blueprint_graph", table_name="world_blueprints")
    op.drop_index("ix_world_blueprint_owner_world", table_name="world_blueprints")
    op.drop_table("world_blueprints")

    op.drop_index("ix_world_owner_graph", table_name="worlds")
    op.drop_table("worlds")
