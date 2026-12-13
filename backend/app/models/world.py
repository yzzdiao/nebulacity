"""M5.1 世界生成引擎的 3 个持久化实体。

为什么是三张表而不是领域模型里的十个概念：
`M5.1.md` §2 明说「领域概念不代表必须一对一建表」。World / WorldBlueprint /
SpatialDistrict / SpatialBuilding / SpatialRoom / MemoryAnchor / SpatialConnection /
AssetReference / WorldGenerationConfig / WorldGenerationMetadata 里，真正需要
**独立生命周期**的只有三件事：

1. **World** ——「同一个知识图谱可以生成多个不同风格的世界」（§7）。世界是
   身份与配置的载体，去掉它就无法回答「这个蓝图属于哪个世界」。
2. **WorldBlueprint** ——「如何查看历史世界版本」（§7）。一次生成 = 一个不可变
   版本，全量快照存 JSONB，理由与 `graph_versions.snapshot` 完全一致：快照能
   独立重放，做 Event Sourcing 只会让「某版本长什么样」需要重算。
3. **WorldObject** —— 增量重建与反查（§5 / §7「知识节点删除后如何处理原建筑
   和房间」）。district/building/room/anchor 四类对象都需要「stable_id 跨版本
   不变」这一条，所以压成一张表 + `kind` 判别列，而不是四张各写一遍
   unique/索引。**不加这张表，删除节点就只能靠重算整份快照比对**。

连接（SpatialConnection）不单独建表：它只在「两个对象之间」有意义，且每个版本
都会整批重算（权重、evidence_status 都来自知识关系），按版本整体读即可 ——
与 `M4.5` 把 `groundings` 放 JSONB 的判据相同：写入一次、按整体读、无独立查询。

坐标与几何一律 JSONB：M5.1 的布局算法还会演进（§8 要求支持 100→10000 节点），
把 `position_x/y/z` 固化成列会让每次算法调整都变成 migration。
"""
from __future__ import annotations

import uuid
from datetime import datetime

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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

from .entities import TIMESTAMP_NOW, _new_uuid


class WorldModel(Base):
    """世界：一个可独立探索的 3D 空间容器。

    与 `cities` 的区别（容易被误认为重复表）：
    - `cities` 是 M3.2 的**静态演示城市**，主键 slug 是手写的 `nebulacity`，
      一生只有一个，坐标写死在前端。
    - `worlds` 是**生成物的身份**，一个 `graph_id` 可以有 N 个世界（不同 style /
      不同 config），每个世界有自己的蓝图版本链。`cities` 未来可以指向某个
      world 作为「默认世界」，但两者不是同一层。
    """

    __tablename__ = "worlds"
    __table_args__ = (
        UniqueConstraint("owner", "slug", name="uq_world_owner_slug"),
        CheckConstraint(
            "status IN ('active','archived')", name="ck_world_status"
        ),
        CheckConstraint(
            "current_blueprint_version >= 0", name="ck_world_blueprint_version"
        ),
        CheckConstraint(
            "current_evolution_version >= 0", name="ck_world_evolution_version"
        ),
        Index("ix_world_owner_graph", "owner", "graph_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    # 稳定世界标识：由 (owner, graph_id, config_signature) 哈希得出，重新生成不变。
    slug: Mapped[str] = mapped_column(String(96), nullable=False)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active", server_default="active"
    )
    # 生成配置的完整副本 + 其内容哈希（后者进 slug，前者用于复现）。
    generation_config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    config_signature: Mapped[str] = mapped_column(String(64), nullable=False)
    # 世界当前指向的蓝图版本与图谱版本；图谱更新后这里不动，蓝图标 stale。
    current_blueprint_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    latest_graph_version_no: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # M5.6：世界演化版本。与 blueprint 版本分离 —— 蓝图版本记「重新生成」，
    # 演化版本记「知识/学习变化驱动的增量演化」，两者可以各自独立前进。
    current_evolution_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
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


class WorldBlueprintModel(Base):
    """蓝图版本：一次生成 = 一个不可变快照。

    版本号由应用层分配（`MAX(blueprint_version)+1` + UNIQUE 兜底），与
    `graph_versions.version_no` 同款：不依赖自增序列的连续性，因为回滚/删版本
    之后「第 3 版」必须还是第 3 版。
    """

    __tablename__ = "world_blueprints"
    __table_args__ = (
        UniqueConstraint(
            "world_id", "blueprint_version", name="uq_world_blueprint_world_no"
        ),
        CheckConstraint("blueprint_version >= 1", name="ck_world_blueprint_version_no"),
        CheckConstraint(
            "status IN ('draft','ready','stale','archived')", name="ck_world_blueprint_status"
        ),
        Index("ix_world_blueprint_owner_world", "owner", "world_id"),
        Index("ix_world_blueprint_graph", "graph_id", "graph_version_no"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    world_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False
    )
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    blueprint_version: Mapped[int] = mapped_column(Integer, nullable=False)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False)
    graph_version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[str] = mapped_column(
        String(16), nullable=False, default="m5.1.0", server_default="m5.1.0"
    )
    config_version: Mapped[str] = mapped_column(
        String(16), nullable=False, default="m5.1.0", server_default="m5.1.0"
    )
    asset_version: Mapped[str] = mapped_column(
        String(16), nullable=False, default="m5.1.0", server_default="m5.1.0"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="ready", server_default="ready"
    )
    # 全量快照：districts / buildings / rooms / anchors / connections / trace_index / stats。
    blueprint: Mapped[dict] = mapped_column(JSONB, nullable=False)
    generation_metadata: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 复现校验：同 (graph_version_no, config_signature, schema_version) 必须得出同 checksum。
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    stale_reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


class WorldObjectModel(Base):
    """跨版本稳定的空间对象索引。

    一行为一个 `stable_id`，`first_version` / `last_version` / `removed_in_version`
    三等分它的生命期：
    - 新增对象 → 插一行，`first_version = 当前版本`；
    - 仍存在 → 更新 `last_version` 与 `position`；
    - 被删除（知识节点消失或合并）→ 只写 `removed_in_version`，**不删行**。

    为什么不删行：`§7 知识节点删除后如何处理原建筑和房间` 需要能回答「这里原来
    有一栋楼」。物理删除之后唯一证据只剩旧快照的 JSONB —— 那时又要解析整个
    JSON 才能查一个对象，等于把索引又退化成全表扫描。
    """

    __tablename__ = "world_objects"
    __table_args__ = (
        UniqueConstraint("world_id", "stable_id", name="uq_world_object_stable"),
        CheckConstraint(
            "kind IN ('district','building','room','anchor')", name="ck_world_object_kind"
        ),
        CheckConstraint("first_version >= 1", name="ck_world_object_first_version"),
        Index("ix_world_object_world_kind", "world_id", "kind"),
        Index("ix_world_object_graph_ref", "world_id", "graph_node_ref"),
        Index("ix_world_object_parent", "world_id", "parent_stable_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    world_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False
    )
    # 语义派生 ID（`sd-…` / `sb-…` / `sr-…` / `ma-…`），不是顺序号。
    stable_id: Mapped[str] = mapped_column(String(96), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    parent_stable_id: Mapped[str] = mapped_column(
        String(96), nullable=False, default="", server_default=""
    )
    # 反向追溯：图谱节点的 source_ref（M4.2 plan node id）或 plan_node_id。
    graph_node_ref: Mapped[str] = mapped_column(
        String(128), nullable=False, default="", server_default=""
    )
    # 反向强引用：能解析到的才填，解析不到留 NULL（M5.1 允许用未提交草稿生成）。
    #
    # `ondelete="SET NULL"` 而不是 RESTRICT：M4.4 每次 commit 都会
    # `clear_graph_nodes` 删掉该图的全部旧节点行再重建，RESTRICT 会让「重新提交
    # 知识图谱」这个**正常业务流程**被世界表的引用卡死。节点消失时把强引用置空、
    # 对象本身保留（由 `removed_in_version` 记账），才符合 §7「知识节点删除后如何
    # 处理原建筑和房间」：房间留下来成为历史，`graph_node_ref` 字符串仍可追溯。
    graph_node_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("graph_nodes.id", ondelete="SET NULL"), nullable=True
    )
    first_version: Mapped[int] = mapped_column(Integer, nullable=False)
    last_version: Mapped[int] = mapped_column(Integer, nullable=False)
    removed_in_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=TIMESTAMP_NOW,
        onupdate=func.now(),
    )


__all__ = ["WorldBlueprintModel", "WorldModel", "WorldObjectModel"]
