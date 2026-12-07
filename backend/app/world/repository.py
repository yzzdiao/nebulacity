"""M5.1 世界仓库：行 ↔ 领域对象的翻译层。

**只做翻译，不做业务判断**（与 `knowledge_graph/repository.py`、`acquisition/
repository.py` 同一纪律）。owner 过滤一律进 WHERE；`commit` 留给 UnitOfWork。

**为什么坐标存 JSONB 而索引表存 position 列**：`world_blueprints.blueprint` 是
不可变快照（JSONB 整体读），`world_objects.position` 是**可查询的索引**（用于
「这个位置附近有什么」以及 diff）。两者不重复：快照是权威，索引是加速。
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.world import WorldBlueprintModel, WorldModel, WorldObjectModel

#: 应用层判定的世界状态。
ACTIVE = "active"
ARCHIVED = "archived"


def _iso(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat(timespec="seconds")
    return str(value)


class WorldRepository:
    """`worlds` / `world_blueprints` / `world_objects` 三表访问。

    只 `flush`，不 `commit` —— 事务边界属于调用方的 `unit_of_work`。
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------- world

    def find_world(self, *, owner: str, world_id: str) -> WorldModel | None:
        """`world_id` 既可以是 slug 也可以是 UUID 主键（调用方不该知道自己拿着哪种）。

        先按 slug 查（正常路径），再尝试按 UUID 查（内部/调试路径）。非法 UUID
        直接返回 None 而不是抛 500 —— 「传了个怪 ID」应当得到 404。
        """
        stmt = select(WorldModel).where(
            WorldModel.owner == owner, WorldModel.slug == world_id
        )
        found = self.session.execute(stmt).scalar_one_or_none()
        if found is not None:
            return found
        try:
            pk = uuid.UUID(world_id)
        except (ValueError, AttributeError, TypeError):
            return None
        return self.session.get(WorldModel, pk) if self._owned(pk, owner) else None

    def _owned(self, pk: uuid.UUID, owner: str) -> bool:
        row = self.session.get(WorldModel, pk)
        return row is not None and row.owner == owner

    def find_world_by_signature(
        self, *, owner: str, graph_id: str, config_signature: str
    ) -> WorldModel | None:
        """同 owner + 同图谱 + 同配置 = 同一个世界（重新生成只加版本）。"""
        stmt = select(WorldModel).where(
            WorldModel.owner == owner,
            WorldModel.graph_id == graph_id,
            WorldModel.config_signature == config_signature,
        )
        return self.session.execute(stmt).scalars().first()

    def create_world(
        self,
        *,
        slug: str,
        owner: str,
        graph_id: str,
        name: str,
        description: str,
        generation_config: dict[str, Any],
        config_signature: str,
        latest_graph_version_no: int,
    ) -> WorldModel:
        row = WorldModel(
            slug=slug,
            owner=owner,
            graph_id=graph_id,
            name=name,
            description=description,
            generation_config=generation_config,
            config_signature=config_signature,
            latest_graph_version_no=latest_graph_version_no,
            current_blueprint_version=0,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def list_worlds(self, *, owner: str, limit: int = 50, offset: int = 0) -> list[WorldModel]:
        stmt = (
            select(WorldModel)
            .where(WorldModel.owner == owner)
            .order_by(WorldModel.created_at.desc(), WorldModel.slug)
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.execute(stmt).scalars().all())

    def update_world(self, row: WorldModel, **fields: Any) -> WorldModel:
        for key, value in fields.items():
            setattr(row, key, value)
        self.session.flush()
        return row

    # --------------------------------------------------------- blueprint

    def next_blueprint_version(self, world_id: uuid.UUID) -> int:
        """`MAX+1`，不依赖序列连续性（同 `graph_versions.version_no`）。"""
        stmt = select(func.max(WorldBlueprintModel.blueprint_version)).where(
            WorldBlueprintModel.world_id == world_id
        )
        current = self.session.execute(stmt).scalar_one_or_none() or 0
        return int(current) + 1

    def find_blueprint(
        self, *, world_id: uuid.UUID, version: int | None = None
    ) -> WorldBlueprintModel | None:
        """`version=None` 取最新一版。"""
        stmt = select(WorldBlueprintModel).where(WorldBlueprintModel.world_id == world_id)
        if version is not None:
            stmt = stmt.where(WorldBlueprintModel.blueprint_version == version)
        stmt = stmt.order_by(WorldBlueprintModel.blueprint_version.desc()).limit(1)
        return self.session.execute(stmt).scalars().first()

    def create_blueprint(
        self,
        *,
        world_id: uuid.UUID,
        owner: str,
        blueprint_version: int,
        graph_id: str,
        graph_version_no: int,
        schema_version: str,
        config_version: str,
        asset_version: str,
        status: str,
        blueprint: dict[str, Any],
        generation_metadata: dict[str, Any],
        checksum: str,
    ) -> WorldBlueprintModel:
        row = WorldBlueprintModel(
            world_id=world_id,
            owner=owner,
            blueprint_version=blueprint_version,
            graph_id=graph_id,
            graph_version_no=graph_version_no,
            schema_version=schema_version,
            config_version=config_version,
            asset_version=asset_version,
            status=status,
            blueprint=blueprint,
            generation_metadata=generation_metadata,
            checksum=checksum,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def list_blueprints(
        self, *, world_id: uuid.UUID, limit: int = 50, offset: int = 0
    ) -> list[WorldBlueprintModel]:
        stmt = (
            select(WorldBlueprintModel)
            .where(WorldBlueprintModel.world_id == world_id)
            .order_by(WorldBlueprintModel.blueprint_version.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.execute(stmt).scalars().all())

    def mark_stale(self, world_id: uuid.UUID, *, reason: str) -> int:
        """把该世界所有 `ready` 蓝图标 stale。返回受影响行数。

        为什么不改 `worlds.current_blueprint_version`：世界仍指向同一版，
        只是「这一版已经落后于图谱」。「陈旧」是蓝图的属性，不是世界的选择。
        """
        rows = self.session.execute(
            select(WorldBlueprintModel).where(
                WorldBlueprintModel.world_id == world_id,
                WorldBlueprintModel.status == "ready",
            )
        ).scalars().all()
        for row in rows:
            row.status = "stale"
            row.stale_reason = reason
        self.session.flush()
        return len(rows)

    # ------------------------------------------------------------ objects

    def load_objects(self, world_id: uuid.UUID) -> dict[str, WorldObjectModel]:
        stmt = select(WorldObjectModel).where(WorldObjectModel.world_id == world_id)
        return {row.stable_id: row for row in self.session.execute(stmt).scalars().all()}

    def sync_objects(
        self,
        *,
        world_id: uuid.UUID,
        version: int,
        index: dict[str, dict[str, Any]],
        previous: dict[str, WorldObjectModel],
    ) -> dict[str, int]:
        """把本次的对象索引与已存行对齐。返回统计。

        三态处理（§7「知识节点删除后如何处理原建筑和房间」）：
        - 新对象 → INSERT，`first_version = last_version = version`
        - 仍存在 → UPDATE `last_version` / `position` / `payload`
        - 消失 → 只写 `removed_in_version = version`，**行保留**

        「复活」也是一种状态：某对象在 v3 被移除、v5 又出现 → 清空
        `removed_in_version`，`last_version = 5`。历史 `first_version` 不动，
        因此仍能回答「它最初是哪一版建起来的」。
        """
        added = updated = removed = revived = 0
        for stable, payload in index.items():
            row = previous.get(stable)
            if row is None:
                self.session.add(
                    WorldObjectModel(
                        world_id=world_id,
                        stable_id=stable,
                        kind=payload["kind"],
                        parent_stable_id=payload.get("parent", ""),
                        graph_node_ref=payload.get("graph_node_ref", ""),
                        graph_node_id=payload.get("graph_node_id"),
                        first_version=version,
                        last_version=version,
                        removed_in_version=None,
                        position=payload.get("position") or {},
                        payload=payload.get("payload") or {},
                    )
                )
                added += 1
                continue
            if row.removed_in_version is not None:
                revived += 1
            row.last_version = version
            row.removed_in_version = None
            row.kind = payload["kind"]
            row.parent_stable_id = payload.get("parent", "")
            row.graph_node_ref = payload.get("graph_node_ref", "")
            row.graph_node_id = payload.get("graph_node_id")
            row.position = payload.get("position") or {}
            row.payload = payload.get("payload") or {}
            updated += 1
        for stable, row in previous.items():
            if stable in index:
                continue
            if row.removed_in_version is None:
                row.removed_in_version = version
                removed += 1
        self.session.flush()
        return {"added": added, "updated": updated, "removed": removed, "revived": revived}

    def bind_graph_nodes(
        self, world_id: uuid.UUID, *, node_ids_by_ref: dict[str, uuid.UUID]
    ) -> int:
        """把 `graph_node_ref` 回填成真外键 `graph_node_id`。

        只对能解析到的 ref 写入；解析不到的留 NULL（M5.1 允许用未提交草稿生成
        蓝图，那时还没有 `graph_nodes` 行）。**不伪造外键**。
        """
        if not node_ids_by_ref:
            return 0
        rows = self.session.execute(
            select(WorldObjectModel).where(
                WorldObjectModel.world_id == world_id,
                WorldObjectModel.graph_node_ref != "",
            )
        ).scalars().all()
        bound = 0
        for row in rows:
            target = node_ids_by_ref.get(row.graph_node_ref)
            if target is not None:
                row.graph_node_id = target
                bound += 1
        self.session.flush()
        return bound

    def clear_world(self, world_id: uuid.UUID) -> None:
        """测试/清场用：删 objects 与 blueprints（worlds 由 FK CASCADE 管）。"""
        self.session.execute(
            delete(WorldObjectModel).where(WorldObjectModel.world_id == world_id)
        )
        self.session.execute(
            delete(WorldBlueprintModel).where(WorldBlueprintModel.world_id == world_id)
        )
        self.session.flush()


__all__ = ["ACTIVE", "ARCHIVED", "WorldRepository", "_iso"]
