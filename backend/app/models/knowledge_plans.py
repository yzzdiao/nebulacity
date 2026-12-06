"""M4.5 新增 2 个实体：PlanDraft / PlanVersion（知识计划草稿落 PG）。

**为什么不复用 M4.2 的进程内 `PlanDraftStore`**：M4.2 的草稿活在 Python 字典里，
进程一重启，「生成 → 修改 → 确认」这条跨越三个请求的链路就断了，而 M4.4 的
`build(plan_id=...)` 还要回头按 id 取这份计划。草稿是 M4.4 的直接上游输入，
它必须能跨重启存在。因此这里把同一份语义落成两张表。

**为什么 `plan` 与 `plan_versions.snapshot` 都存完整 JSON 快照**：
- `plan_drafts.plan` 是「当前版」，读一次就能返回，不用 join 版本表；
- `plan_versions.snapshot` 是「每一次变更的不可变副本」，历史版本不允许被后续编辑改写。
一份计划 3–8 KB，冗余成本可忽略；用 diff 重建历史会让「回看版本」这件事本身不可信。

**为什么 `owner` 是字符串而不是 FK**：`users` 表当前只有一条 seed 数据，M5 才做登录；
`X-Plan-Owner` / JWT 解析出来的 owner 在过渡期允许是任意合法 slug。设成 FK 会让所有
未登录流程直接 500。M5 落地 JWT 时 `owner` 继续装 `user_id` 字符串，不需要数据迁移。

**约束命名规划**：
- uq_plan_draft_owner_slug (owner, slug)
- uq_plan_draft_owner_idem (owner, idempotency_key)
- ck_plan_draft_status / ck_plan_draft_revision
- uq_plan_version_draft_no (draft_id, version)
- ck_plan_version_no
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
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

# 与 app.knowledge_plans.schemas.DraftStatus 逐值对齐；DB 层锁死取值域，
# 应用层枚举改了而忘了改 CHECK 时，插入会直接失败而不是静默写入脏状态。
_DRAFT_STATUS_SQL = "status IN ('generating','draft','confirmed','rejected','failed')"


class PlanDraftModel(Base):
    """知识计划草稿：一份可跨请求、跨重启存活的计划状态机。"""

    __tablename__ = "plan_drafts"
    __table_args__ = (
        UniqueConstraint("owner", "slug", name="uq_plan_draft_owner_slug"),
        UniqueConstraint("owner", "idempotency_key", name="uq_plan_draft_owner_idem"),
        CheckConstraint(_DRAFT_STATUS_SQL, name="ck_plan_draft_status"),
        CheckConstraint("revision >= 1", name="ck_plan_draft_revision"),
        Index("ix_plan_draft_owner_status", "owner", "status"),
        Index("ix_plan_draft_dedupe", "dedupe_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    # 人类可读 ID（形如 plan-a1b2c3d4e5f6a7b8）。规则 R2：slug 只用于展示与 URL，
    # 内部跨模块传递一律用上面的 UUID 主键。
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="generating")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 当前版完整计划；generating / failed 时可为空。
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # GenerationMetadata 快照。列名必须叫 metadata（沿用 learning_sources 的既有约定），
    # 但 ORM 属性不能叫 metadata —— Declarative 把它保留给 MetaData，见 M4.4 的踩坑。
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )
    confirmed_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # M4.4 已用这份计划建过图时记下 graph slug，防止同一计划重复建出两套正式图谱。
    committed_graph_slug: Mapped[str | None] = mapped_column(String(96), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=TIMESTAMP_NOW,
        onupdate=TIMESTAMP_NOW,
    )


class PlanVersionModel(Base):
    """草稿的每一次状态变更快照（append-only，永不被后续编辑改写）。"""

    __tablename__ = "plan_versions"
    __table_args__ = (
        UniqueConstraint("draft_id", "version", name="uq_plan_version_draft_no"),
        CheckConstraint("version >= 1", name="ck_plan_version_no"),
        Index("ix_plan_version_draft", "draft_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    draft_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("plan_drafts.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    node_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 完整 KnowledgePlanDraft 快照；`creating` 阶段还没有 plan，存 null。
    snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


__all__ = ["PlanDraftModel", "PlanVersionModel"]
