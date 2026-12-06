"""add plan persistence and source ownership  (M4.5)

Revision ID: 851bc18ac3d9
Revises: 5e92ef3279b1
Create Date: 2026-12-06 17:13:34.172283

M4.5 的两处持久化改造：

1. **新增 `plan_drafts` / `plan_versions`** —— M4.2 的计划草稿原本活在进程字典里，
   进程重启即失，而 M4.4 的 `build(plan_id=...)` 必须能回头取到它。两张表把
   「生成 → 修改 → 确认」这条跨三个请求的链路落进数据库，并把每一次状态变更
   存成不可变快照（`plan_versions.snapshot`）。

2. **改造 `learning_sources`** —— M3.2 建表时只考虑「节点上挂一份参考资料」，
   字段是 `knowledge_node_id + source_type + title + uri`。M4.3 真正做采集后，
   来源必须能回答「属于谁 / 属于哪个 Job / 抓取成功还是失败 / 重定向到了哪」，
   于是补 10 列并把 `knowledge_node_id` 改为可空（采集阶段还不知道挂哪个节点）。
   `app/data/` 的 seed 不写这张表，改造不影响种子数据。

回滚策略（`downgrade()` 为什么先 DELETE）：
    `knowledge_node_id` 回滚成 NOT NULL 时，M4.5 之后写入的「未挂节点的采集来源」
    在旧 schema 里本就是非法数据。直接 `SET NOT NULL` 会让 downgrade 失败并卡在
    半途，所以先显式删掉这些行。这是有损回滚，写在这里而不是藏在代码注释里。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '851bc18ac3d9'
down_revision = '5e92ef3279b1'
branch_labels = None
depends_on = None

# learning_sources 新增的列，downgrade 时按逆序删。集中定义避免两处不一致。
_ADDED_SOURCE_COLUMNS = (
    "processing_version",
    "fetched_at",
    "content_type",
    "http_status",
    "fetch_error_code",
    "fetch_error",
    "trust_reason",
    "trust",
    "domain",
    "final_url",
    "slug",
    "job_id",
    "owner",
)


def upgrade() -> None:
    # ---------------------------------------------------------------- 计划草稿
    op.create_table(
        "plan_drafts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("dedupe_key", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("plan", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confirmed_at", sa.String(length=32), nullable=True),
        sa.Column("committed_graph_slug", sa.String(length=96), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('generating','draft','confirmed','rejected','failed')",
            name="ck_plan_draft_status",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_plan_draft_revision"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner", "idempotency_key", name="uq_plan_draft_owner_idem"),
        sa.UniqueConstraint("owner", "slug", name="uq_plan_draft_owner_slug"),
    )
    op.create_index("ix_plan_draft_dedupe", "plan_drafts", ["dedupe_key"], unique=False)
    op.create_index(
        "ix_plan_draft_owner_status", "plan_drafts", ["owner", "status"], unique=False
    )

    op.create_table(
        "plan_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("node_count", sa.Integer(), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("version >= 1", name="ck_plan_version_no"),
        sa.ForeignKeyConstraint(["draft_id"], ["plan_drafts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("draft_id", "version", name="uq_plan_version_draft_no"),
    )
    op.create_index("ix_plan_version_draft", "plan_versions", ["draft_id"], unique=False)

    # ------------------------------------------------------------ 来源归属
    op.add_column(
        "acquisition_jobs",
        sa.Column(
            "groundings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "learning_sources",
        sa.Column("owner", sa.String(length=64), server_default="anonymous", nullable=False),
    )
    op.add_column("learning_sources", sa.Column("job_id", sa.Uuid(), nullable=True))
    op.add_column("learning_sources", sa.Column("slug", sa.String(length=64), nullable=True))
    op.add_column("learning_sources", sa.Column("final_url", sa.Text(), nullable=True))
    op.add_column(
        "learning_sources",
        sa.Column("domain", sa.String(length=255), server_default="", nullable=False),
    )
    op.add_column(
        "learning_sources",
        sa.Column("trust", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "learning_sources",
        sa.Column("trust_reason", sa.String(length=255), server_default="", nullable=False),
    )
    op.add_column("learning_sources", sa.Column("fetch_error", sa.Text(), nullable=True))
    op.add_column(
        "learning_sources", sa.Column("fetch_error_code", sa.String(length=64), nullable=True)
    )
    op.add_column("learning_sources", sa.Column("http_status", sa.SmallInteger(), nullable=True))
    op.add_column(
        "learning_sources", sa.Column("content_type", sa.String(length=128), nullable=True)
    )
    op.add_column(
        "learning_sources", sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "learning_sources",
        sa.Column(
            "processing_version",
            sa.String(length=32),
            server_default="m4.3.v1",
            nullable=False,
        ),
    )
    op.alter_column(
        "learning_sources", "knowledge_node_id", existing_type=sa.Uuid(), nullable=True
    )
    op.create_index("ix_learning_source_domain", "learning_sources", ["domain"], unique=False)
    op.create_index("ix_learning_source_job", "learning_sources", ["job_id"], unique=False)
    op.create_index("ix_learning_source_owner", "learning_sources", ["owner"], unique=False)
    op.create_index(
        "uq_learning_source_slug",
        "learning_sources",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("slug IS NOT NULL"),
    )
    # 命名显式给出：autogenerate 产出的是 None，downgrade 的 drop_constraint 会直接失败。
    op.create_foreign_key(
        "fk_learning_source_job",
        "learning_sources",
        "acquisition_jobs",
        ["job_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    # 先撤掉 groundings：它也是本迁移加的列，漏掉会让下一次 upgrade 撞
    # `psycopg.errors.DuplicateColumn: column "groundings" ... already exists`。
    op.drop_column("acquisition_jobs", "groundings")
    op.drop_constraint("fk_learning_source_job", "learning_sources", type_="foreignkey")
    op.drop_index(
        "uq_learning_source_slug",
        table_name="learning_sources",
        postgresql_where=sa.text("slug IS NOT NULL"),
    )
    op.drop_index("ix_learning_source_owner", table_name="learning_sources")
    op.drop_index("ix_learning_source_job", table_name="learning_sources")
    op.drop_index("ix_learning_source_domain", table_name="learning_sources")
    # 有损回滚：旧 schema 要求 knowledge_node_id 非空，先把不满足的行删掉，
    # 否则 SET NOT NULL 会整体失败、downgrade 卡在半途。理由见模块 docstring。
    op.execute("DELETE FROM learning_sources WHERE knowledge_node_id IS NULL")
    op.alter_column(
        "learning_sources", "knowledge_node_id", existing_type=sa.Uuid(), nullable=False
    )
    for column in _ADDED_SOURCE_COLUMNS:
        op.drop_column("learning_sources", column)

    op.drop_index("ix_plan_version_draft", table_name="plan_versions")
    op.drop_table("plan_versions")
    op.drop_index("ix_plan_draft_owner_status", table_name="plan_drafts")
    op.drop_index("ix_plan_draft_dedupe", table_name="plan_drafts")
    op.drop_table("plan_drafts")
