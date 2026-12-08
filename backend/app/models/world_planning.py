"""M5.2 新增 2 个实体：WorldPlanningDraft / WorldPlanningVersion。

**为什么不新建「规划集群/城区/建筑」三张表**：规划对象是**一份连贯的语义决策**，
拆成三张表后「这份草稿的聚类和它的城区是不是同一次生成的」只能靠时间戳猜；
而且每次重新生成都要删三张表的行、还要保证删的顺序对。存成一份 JSON 快照，
一次写入、一次读出，整体性由事务保证。

**为什么不复用 `world_blueprints`**：蓝图是「可渲染的事实」（带坐标），规划草稿是
「可审核的意图」（不带坐标）。把意图塞进蓝图表会让 `world_blueprints.status` 出现
第四种含义，而 `stale` 已经有明确语义了。分开存，确认时草稿只记
`committed_blueprint_version`。

**为什么 `owner` 是字符串而不是 FK**：与 `plan_drafts` 同理由 —— `users` 只有一条
seed，登录在 M5 才落地，设 FK 会让未登录流程 500。

**约束命名规划**：
- uq_world_plan_draft_owner_slug (owner, slug)
- uq_world_plan_draft_owner_idem (owner, idempotency_key)
- ck_world_plan_draft_status / ck_world_plan_draft_revision
- uq_world_plan_version_draft_no (draft_id, version)
- ck_world_plan_version_no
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

# 与 app.world_planning.schemas.PlanningDraftStatus 逐值对齐。DB 层锁死取值域：
# 应用层枚举改了而忘了改 CHECK 时，写入直接失败而不是静默落脏状态。
_DRAFT_STATUS_SQL = (
    "status IN ('generating','pending_review','confirmed','rejected','failed')"
)


class WorldPlanningDraftModel(Base):
    """世界规划草稿：从一张知识图谱到一个可审世界的意图快照。"""

    __tablename__ = "world_plan_drafts"
    __table_args__ = (
        UniqueConstraint("owner", "slug", name="uq_world_plan_draft_owner_slug"),
        UniqueConstraint(
            "owner", "idempotency_key", name="uq_world_plan_draft_owner_idem"
        ),
        CheckConstraint(_DRAFT_STATUS_SQL, name="ck_world_plan_draft_status"),
        CheckConstraint("revision >= 1", name="ck_world_plan_draft_revision"),
        Index("ix_world_plan_draft_owner_status", "owner", "status"),
        Index("ix_world_plan_draft_graph", "graph_id", "graph_version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    # 人类可读 ID（形如 wp-a1b2c3d4e5f6）。slug 用于展示与 URL，跨模块传递也用
    # slug（M4.5 的结论：M4.3/M4.4 全部对外用 slug，UUID 只在仓库内部）。
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False)
    graph_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 目标世界 ID（M5.1 `world_id_for` 派生）。空 = 尚未确定，确认时再定。
    world_id: Mapped[str] = mapped_column(String(96), nullable=False, default="")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="generating"
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 当前版完整草稿内容（PlanningDraftContent 的 JSON）；generating / failed 可空。
    content: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # 最近一次校验报告（ValidationReport 的 JSON）。**确认前必须非空且 valid。**
    validation: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # PlanningGenerationMetadata 快照。列名 metadata 沿用既有约定，ORM 属性叫
    # metadata_json —— Declarative 把 metadata 保留给 MetaData（M4.4 踩坑）。
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )
    preferences: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    generation_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    config_signature: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    confirmed_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 确认后落成的蓝图版本号（world_blueprints.blueprint_version）。
    committed_blueprint_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=TIMESTAMP_NOW,
        onupdate=TIMESTAMP_NOW,
    )


class WorldPlanningVersionModel(Base):
    """草稿的不可变历史版本。每次内容变更落一行快照。"""

    __tablename__ = "world_plan_versions"
    __table_args__ = (
        UniqueConstraint(
            "draft_id", "version", name="uq_world_plan_version_draft_no"
        ),
        CheckConstraint("version >= 1", name="ck_world_plan_version_no"),
        Index("ix_world_plan_version_draft", "draft_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    draft_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("world_plan_drafts.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="generating")
    # 变更原因：generated / user_edit / regenerated / confirmed / rejected / failed。
    reason: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cluster_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    district_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    building_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


__all__ = ["WorldPlanningDraftModel", "WorldPlanningVersionModel"]
