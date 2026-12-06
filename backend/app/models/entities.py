"""9 个业务实体的 SQLAlchemy 2.x ORM 映射（M3.2 PostgreSQL 持久化）。

设计契约（与 M3.1 API 兼容的关键）：
- DB 主键一律 UUID4；每张表另有 `slug` 唯一列，承载 M3.1 的字符串 ID
  （如 nebulacity / core-ai-tower / core-kn-00）。API 层只暴露 slug，
  Repository 负责 slug → UUID 的查询映射，前端契约零改动。
- ORM Model 永远不是 Response Schema；schemas/ 与 models/ 严格分离。
- 外键的 ON DELETE 区分两类：关联记录可 CASCADE；被引用的知识实体
  （KnowledgeNode）必须 RESTRICT，删除建筑绝不级联删掉知识点。
- CHECK 约束把难度、关系类型、mastery_score、review_count 的取值域锁在 DB 层，
  不依赖应用层自觉。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _new_uuid() -> uuid.UUID:
    """Python 侧生成 UUID4，便于在 flush 前就能拿到主键。"""
    return uuid.uuid4()


TIMESTAMP_NOW = func.now()


class UserModel(Base):
    """开发用 demo user；本阶段无登录/JWT/密码，绝不伪装成真实认证。"""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(256), nullable=True, unique=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False, default="Demo User")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


class CityModel(Base):
    """城市：一个可独立探索的世界，归属一个 owner。"""

    __tablename__ = "cities"
    __table_args__ = (
        CheckConstraint("length(name) > 0", name="ck_cities_name_nonempty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    theme: Mapped[str] = mapped_column(String(64), nullable=False, default="deep-space")
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=TIMESTAMP_NOW,
        onupdate=TIMESTAMP_NOW,
    )

    owner: Mapped[UserModel] = relationship(UserModel)


class DistrictModel(Base):
    """城区：城市下的知识领域分区。

    x/y/z 是 M3.2 要求的空间坐标；center_x/center_y/radius/accent/signature/
    cn_name 是 M3.1 API 已经在用的展示字段，两者共存，不互相覆盖。
    `core` 是 seed 出来的第 5 条演示城区（is_demo_core=true），让核心塔的
    district_id 有合法 FK；Service 仍对 /districts/core 返回 404，保持 API 契约。
    """

    __tablename__ = "districts"
    __table_args__ = (
        CheckConstraint("order_index >= 0", name="ck_districts_order_index"),
        Index("ix_districts_city_id_order", "city_id", "order_index"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    city_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("cities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    cn_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    x: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    y: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    z: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    center_x: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    center_y: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    radius: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    accent: Mapped[str] = mapped_column(String(16), nullable=False, default="#7C8CFF")
    signature: Mapped[str] = mapped_column(String(64), nullable=False, default="knowledge-tower")
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_demo_core: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )

    city: Mapped[CityModel] = relationship(CityModel)


class BuildingModel(Base):
    """建筑：承载知识点的三维对象。

    M3.1 API 用的 kind/type/rotation_y/footprint/height/variant/units/
    mastery_status 存进 visual_config JSONB —— 这正是 visual_config 的语义：
    只影响展示、不影响引用完整性。坐标用 x/y/z，不再重复 position_x/y。
    """

    __tablename__ = "buildings"
    __table_args__ = (
        CheckConstraint(
            "building_type IN ('knowledge-tower','research-building','data-center',"
            "'residential-tower','energy-core')",
            name="ck_buildings_building_type",
        ),
        Index("ix_buildings_district_id", "district_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(96), nullable=False, unique=True, index=True)
    district_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("districts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    building_type: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    x: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    y: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    z: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    visual_config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=TIMESTAMP_NOW,
        onupdate=TIMESTAMP_NOW,
    )

    district: Mapped[DistrictModel] = relationship(DistrictModel)


class KnowledgeNodeModel(Base):
    """知识节点：最小知识单元，可被多栋建筑引用、可被关系连接。

    `metadata_json` 承载 M3.1 API 的 category / summary / key_points / district_slug
    （SQLAlchemy Declarative 保留 metadata 属性名，故 python 属性加 _json 后缀，
    DB 列名也叫 metadata_json，语义不变）。
    difficulty 的取值域在 DB 层用 CHECK 锁住，避免脏数据绕过应用层校验。
    """

    __tablename__ = "knowledge_nodes"
    __table_args__ = (
        CheckConstraint(
            "difficulty IN ('foundation','intermediate','advanced')",
            name="ck_knowledge_nodes_difficulty",
        ),
        CheckConstraint(
            "node_type IN ('concept','skill','fact','procedure','meta')",
            name="ck_knowledge_nodes_node_type",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(96), nullable=False, unique=True, index=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    node_type: Mapped[str] = mapped_column(String(32), nullable=False, default="concept")
    difficulty: Mapped[str] = mapped_column(String(32), nullable=False, default="foundation")
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=TIMESTAMP_NOW,
        onupdate=TIMESTAMP_NOW,
    )


class BuildingKnowledgeModel(Base):
    """建筑 ↔ 知识节点的多对多关联，带展示顺序。

    删除策略是 M3.2 的重点：建筑删除时关联行 CASCADE；知识节点被引用时
    RESTRICT —— 删建筑绝不删知识点。
    """

    __tablename__ = "building_knowledge"
    __table_args__ = (
        Index("ix_building_knowledge_node_id", "knowledge_node_id"),
        CheckConstraint("order_index >= 0", name="ck_building_knowledge_order_index"),
    )

    building_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("buildings.id", ondelete="CASCADE"),
        primary_key=True,
    )
    knowledge_node_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("knowledge_nodes.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class KnowledgeRelationModel(Base):
    """知识关系有向边。

    - UNIQUE(source, target, relation_type) 防重复关系；
    - CHECK(source <> target) 禁止自环；
    - FK 均 RESTRICT：删节点前必须先显式清理关系，避免静默破坏图谱；
    - `slug` 是 M3.1 的复合字符串 id（source--type--target），供 API 继续返回；
    - `origin` 记录来源（rule / manual / llm），M3.2 seed 用 rule。
    """

    __tablename__ = "knowledge_relations"
    __table_args__ = (
        UniqueConstraint(
            "source_node_id",
            "target_node_id",
            "relation_type",
            name="uq_knowledge_relation_edge",
        ),
        CheckConstraint(
            "source_node_id <> target_node_id", name="ck_knowledge_relation_no_self_loop"
        ),
        CheckConstraint(
            "relation_type IN ('prerequisite','related','extends')",
            name="ck_knowledge_relation_type",
        ),
        CheckConstraint("weight >= 0 AND weight <= 1", name="ck_knowledge_relation_weight"),
        Index("ix_knowledge_relations_source_node_id", "source_node_id"),
        Index("ix_knowledge_relations_target_node_id", "target_node_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    slug: Mapped[str] = mapped_column(String(256), nullable=False, unique=True, index=True)
    source_node_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_nodes.id", ondelete="RESTRICT"), nullable=False
    )
    target_node_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_nodes.id", ondelete="RESTRICT"), nullable=False
    )
    relation_type: Mapped[str] = mapped_column(String(32), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    origin: Mapped[str] = mapped_column(String(16), nullable=False, default="rule")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )

    source_node: Mapped[KnowledgeNodeModel] = relationship(
        KnowledgeNodeModel, foreign_keys=[source_node_id]
    )
    target_node: Mapped[KnowledgeNodeModel] = relationship(
        KnowledgeNodeModel, foreign_keys=[target_node_id]
    )


class LearningRecordModel(Base):
    """学习记录：每个 (user, knowledge_node) 唯一一行。"""

    __tablename__ = "learning_records"
    __table_args__ = (
        UniqueConstraint("user_id", "knowledge_node_id", name="uq_learning_record_user_node"),
        CheckConstraint(
            "mastery_score >= 0 AND mastery_score <= 1", name="ck_learning_record_mastery"
        ),
        CheckConstraint("review_count >= 0", name="ck_learning_record_review_count"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    knowledge_node_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_nodes.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    mastery_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    review_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_review_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=TIMESTAMP_NOW,
        onupdate=TIMESTAMP_NOW,
    )


class LearningSourceModel(Base):
    """学习来源：一次采集抓到的页面/文件，也是 Evidence 的溯源根。

    **M3.2 建表时只考虑了「节点上挂一份参考资料」**，所以字段是
    `knowledge_node_id + source_type + title + uri`。M4.3 真正做采集时才发现
    来源必须能回答四个 M3.2 没预料到的问题：

    1. **属于谁** —— 多租户下同一个 URL 被两个用户采到，是两条独立记录。
       没有 owner 就只能靠 job 间接判，`GET /sources/{id}` 这类按 ID 直查的端点会越权。
    2. **属于哪个 Job** —— 失败重试要能列出「这次任务采到了什么」，只剩
       `knowledge_node_id` 时无法回溯。
    3. **抓取结果** —— `final_url`（重定向后的真实地址）、`http_status`、
       `content_type`、`fetch_error/fetch_error_code`。M4.3 的这些信息原本只存在于
       进程内存的 `StoredSource` 里，重启即失。
    4. **可读标识** —— `slug`，给日志与 URL 用；内部一律用 UUID 主键。

    因此 `knowledge_node_id` 改为可空（采集到的来源不一定已挂到某个节点上），
    并补齐上述 10 列。**改造细节与回滚策略见 migration 的 docstring。**
    """

    __tablename__ = "learning_sources"
    __table_args__ = (
        # slug 允许为空（M3.2 的历史行没有），但非空时必须唯一。
        Index(
            "uq_learning_source_slug",
            "slug",
            unique=True,
            postgresql_where=text("slug IS NOT NULL"),
        ),
        Index("ix_learning_source_owner", "owner"),
        Index("ix_learning_source_job", "job_id"),
        Index("ix_learning_source_domain", "domain"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_new_uuid)
    # M3.2 语义：来源挂在某个知识节点上。M4.5 起可空 —— 采集阶段还不知道要挂哪个节点。
    knowledge_node_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # 归属（M4.5）：owner 是字符串不是 FK，理由见 models/knowledge_plans.py 的模块 docstring。
    owner: Mapped[str] = mapped_column(
        String(64), nullable=False, default="anonymous", server_default="anonymous"
    )
    # 采集任务（M4.5）：job 删掉时来源一并删（CASCADE），Evidence 侧的 RESTRICT 会先挡住删除，
    # 所以级联不会在用户不知情时抹掉已绑定的证据。
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("acquisition_jobs.id", ondelete="CASCADE"), nullable=True
    )
    slug: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 抓取结果（M4.5）：把 M4.3 只存在内存里的 StoredSource 字段补进表。
    final_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    domain: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default=""
    )
    trust: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    trust_reason: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default=""
    )
    fetch_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    fetch_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    http_status: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    fetched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    processing_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="m4.3.v1", server_default="m4.3.v1"
    )
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=TIMESTAMP_NOW
    )


__all__ = [
    "BuildingKnowledgeModel",
    "BuildingModel",
    "CityModel",
    "DistrictModel",
    "KnowledgeNodeModel",
    "KnowledgeRelationModel",
    "LearningRecordModel",
    "LearningSourceModel",
    "UserModel",
]
