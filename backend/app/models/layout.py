"""M5.3 新增 2 个实体：LayoutRun / LayoutResult。

**为什么两张表而不是一张**：`layout_runs` 记「谁、什么时候、用什么配置、基于哪份
草稿、跑了第几版」，是**可变的运行实体**（status / latest_version 会更新）；
`layout_results` 记「那一次跑出来的不可变结果快照」，每次重新生成插一行。
合并成一张会让「查历史版本」只能靠覆盖前的截图，而 §四要求版本追溯。

**为什么结果存 JSONB 单列**：`SpatialLayoutResult` 是完整结构（城区/建筑/道路/
碰撞/质量/元数据），拆成 5 张表就要维护 5 个事务与 5 个版本对齐；布局结果只被
整体消费（M5.4 一次性读走），没有按建筑单条查询的场景。真正需要按对象查时，
`trace_index` 已在结果 JSON 内给出 ref → buildingId 映射。

**为什么 owner 是字符串不是 FK**：与 `plan_drafts` / `world_plan_drafts` 同理由。

**约束命名**：
- uq_layout_run_owner_slug (owner, slug)
- uq_layout_run_owner_idem (owner, idempotency_key)
- uq_layout_result_run_version (run_id, version)
- ck_layout_run_status / ck_layout_run_version / ck_layout_result_version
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

_RUN_STATUS_SQL = "status IN ('generating','ready','stale','failed')"


class LayoutRunModel(Base):
    """一次布局任务的运行壳。状态与最新版本可变。"""

    __tablename__ = "layout_runs"
    __table_args__ = (
        UniqueConstraint("owner", "slug", name="uq_layout_run_owner_slug"),
        UniqueConstraint("owner", "idempotency_key", name="uq_layout_run_owner_idem"),
        CheckConstraint(_RUN_STATUS_SQL, name="ck_layout_run_status"),
        CheckConstraint("latest_version >= 0", name="ck_layout_run_version"),
        Index("ix_layout_run_owner_status", "owner", "status"),
        Index("ix_layout_run_world", "owner", "world_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    slug: Mapped[str] = mapped_column(String(96), nullable=False)
    world_id: Mapped[str] = mapped_column(String(96), nullable=False, default="")
    draft_id: Mapped[str] = mapped_column(String(64), nullable=False)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    graph_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="generating")
    latest_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    config_signature: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 最近一次结果（不可变快照）+ 校验报告，读最新一次不必再 join version 表。
    layout: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    validation: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    quality: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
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


class LayoutResultModel(Base):
    """不可变版本快照。每次成功生成/重新生成插一行。"""

    __tablename__ = "layout_results"
    __table_args__ = (
        UniqueConstraint("run_id", "version", name="uq_layout_result_run_version"),
        CheckConstraint("version >= 1", name="ck_layout_result_version"),
        Index("ix_layout_result_run", "run_id", "version"),
        Index("ix_layout_result_fingerprint", "input_fingerprint"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("layout_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    layout_id: Mapped[str] = mapped_column(String(96), nullable=False)
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    config_signature: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    layout: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    validation: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    quality: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    reason: Mapped[str] = mapped_column(String(64), nullable=False, default="generated")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


__all__ = ["LayoutResultModel", "LayoutRunModel"]
