"""M5.1 世界存储边界（Protocol + 内存实现）。

**为什么又要一层 Store**：与 M4.4 `GraphStore` 同理由 —— 编排逻辑（生成 → 保存 →
同步索引 → 回填外键）在 Mock 与 PG 下必须完全一致；差异压到 Store 这一个边界，
Service 里就不会长出 `if pg else mock` 的岔路。

**内存实现不是「假装有数据库」**：它把同样的三态对象同步（新增/更新/移除保留行）
完整实现了一遍，所以「删掉一个知识节点后对象怎么消失」这条逻辑在两个后端下
有同一份可测语义。唯一差异是它不落盘、不校验 FK。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Protocol

from app.world.exceptions import WorldNotFoundError, WorldVersionConflictError


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class WorldRecord:
    """世界的领域表示。`world_id` 对外一律是 slug（`world-<12hex>`）。"""

    world_id: str
    owner: str
    graph_id: str
    name: str
    description: str
    status: str
    generation_config: dict[str, Any]
    config_signature: str
    current_blueprint_version: int
    latest_graph_version_no: int
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)


@dataclass(slots=True)
class BlueprintRecord:
    """蓝图版本的领域表示。

    `blueprint` 是 `WorldBlueprint.model_dump(mode="json")` 的结果 —— 出库即脱管，
    避免 ORM/Pydantic 实例在跨层传递时被意外修改（M4.5 的教训）。
    """

    world_id: str
    owner: str
    blueprint_version: int
    graph_id: str
    graph_version_no: int
    schema_version: str
    config_version: str
    asset_version: str
    status: str
    blueprint: dict[str, Any]
    generation_metadata: dict[str, Any]
    checksum: str
    stale_reason: str = ""
    created_at: str = field(default_factory=_now)


@dataclass(slots=True)
class ObjectRecord:
    """`world_objects` 一行的领域表示（同步索引时用）。"""

    stable_id: str
    kind: str
    parent_stable_id: str = ""
    graph_node_ref: str = ""
    graph_node_id: uuid.UUID | None = None
    first_version: int = 1
    last_version: int = 1
    removed_in_version: int | None = None
    position: dict[str, Any] = field(default_factory=dict)
    payload: dict[str, Any] = field(default_factory=dict)


class WorldStore(Protocol):
    """Service 依赖的存储端口。所有方法强制 owner。"""

    def ensure_world(
        self,
        *,
        owner: str,
        slug: str,
        graph_id: str,
        name: str,
        description: str,
        generation_config: dict[str, Any],
        config_signature: str,
        latest_graph_version_no: int,
    ) -> tuple[WorldRecord, bool]: ...

    def get_world(self, world_id: str, *, owner: str) -> WorldRecord: ...

    def list_worlds(self, *, owner: str, limit: int = 50, offset: int = 0) -> list[WorldRecord]: ...

    def update_world(self, world_id: str, *, owner: str, **fields: Any) -> WorldRecord: ...

    def save_blueprint(
        self,
        *,
        world_id: str,
        owner: str,
        graph_id: str,
        graph_version_no: int,
        schema_version: str,
        config_version: str,
        asset_version: str,
        status: str,
        blueprint: dict[str, Any],
        generation_metadata: dict[str, Any],
        checksum: str,
    ) -> BlueprintRecord: ...

    def get_blueprint(
        self, world_id: str, *, owner: str, version: int | None = None
    ) -> BlueprintRecord: ...

    def list_blueprints(
        self, world_id: str, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[BlueprintRecord]: ...

    def mark_stale(self, world_id: str, *, owner: str, reason: str) -> int: ...

    def load_objects(self, world_id: str, *, owner: str) -> dict[str, ObjectRecord]: ...

    def sync_objects(
        self,
        *,
        world_id: str,
        owner: str,
        version: int,
        index: dict[str, dict[str, Any]],
    ) -> dict[str, int]: ...

    def bind_graph_nodes(
        self, world_id: str, *, owner: str, node_ids_by_ref: dict[str, uuid.UUID]
    ) -> int: ...

    def clear(self) -> None: ...


class InMemoryWorldStore:
    """进程级实现：Mock 后端与单测用。跨请求存活（与 M4.2/M4.3/M4.4 同款）。"""

    def __init__(self) -> None:
        self._lock = RLock()
        self._worlds: dict[str, WorldRecord] = {}
        self._slug_index: dict[tuple[str, str], str] = {}
        self._blueprints: dict[tuple[str, str, int], BlueprintRecord] = {}
        self._objects: dict[tuple[str, str], ObjectRecord] = {}

    # ------------------------------------------------------------- world

    def ensure_world(
        self,
        *,
        owner: str,
        slug: str,
        graph_id: str,
        name: str,
        description: str,
        generation_config: dict[str, Any],
        config_signature: str,
        latest_graph_version_no: int,
    ) -> tuple[WorldRecord, bool]:
        with self._lock:
            key = (owner, slug)
            existing = self._slug_index.get(key)
            if existing is not None:
                record = self._worlds[existing]
                record.latest_graph_version_no = max(
                    record.latest_graph_version_no, latest_graph_version_no
                )
                return record, True
            record = WorldRecord(
                world_id=slug,
                owner=owner,
                graph_id=graph_id,
                name=name,
                description=description,
                status="active",
                generation_config=generation_config,
                config_signature=config_signature,
                current_blueprint_version=0,
                latest_graph_version_no=latest_graph_version_no,
            )
            self._worlds[slug] = record
            self._slug_index[key] = slug
            return record, False

    def get_world(self, world_id: str, *, owner: str) -> WorldRecord:
        with self._lock:
            record = self._worlds.get(world_id)
            if record is None or record.owner != owner:
                # 跨 owner 与不存在同 404，不泄漏存在性。
                raise WorldNotFoundError(f"world {world_id} not found")
            return record

    def list_worlds(self, *, owner: str, limit: int = 50, offset: int = 0) -> list[WorldRecord]:
        with self._lock:
            rows = [r for r in self._worlds.values() if r.owner == owner]
            rows.sort(key=lambda r: (r.created_at, r.world_id), reverse=True)
            return rows[offset: offset + limit]

    def update_world(self, world_id: str, *, owner: str, **fields: Any) -> WorldRecord:
        with self._lock:
            record = self.get_world(world_id, owner=owner)
            for key, value in fields.items():
                setattr(record, key, value)
            record.updated_at = _now()
            return record

    # --------------------------------------------------------- blueprint

    def save_blueprint(
        self,
        *,
        world_id: str,
        owner: str,
        graph_id: str,
        graph_version_no: int,
        schema_version: str,
        config_version: str,
        asset_version: str,
        status: str,
        blueprint: dict[str, Any],
        generation_metadata: dict[str, Any],
        checksum: str,
    ) -> BlueprintRecord:
        with self._lock:
            world = self.get_world(world_id, owner=owner)
            version = max(
                (v for (w, _o, v) in self._blueprints if w == world_id), default=0
            ) + 1
            key = (world_id, owner, version)
            if key in self._blueprints:  # 防御：并发下同版本号
                raise WorldVersionConflictError(
                    f"blueprint version {version} of world {world_id} already exists"
                )
            record = BlueprintRecord(
                world_id=world_id,
                owner=owner,
                blueprint_version=version,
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
            self._blueprints[key] = record
            world.current_blueprint_version = version
            world.latest_graph_version_no = max(world.latest_graph_version_no, graph_version_no)
            world.updated_at = _now()
            return record

    def get_blueprint(
        self, world_id: str, *, owner: str, version: int | None = None
    ) -> BlueprintRecord:
        with self._lock:
            self.get_world(world_id, owner=owner)
            candidates = [
                record
                for (w, o, _v), record in self._blueprints.items()
                if w == world_id and o == owner and (version is None or record.blueprint_version == version)
            ]
            if not candidates:
                raise WorldNotFoundError(
                    f"blueprint {version if version is not None else 'latest'} of world {world_id} not found"
                )
            return max(candidates, key=lambda r: r.blueprint_version)

    def list_blueprints(
        self, world_id: str, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[BlueprintRecord]:
        with self._lock:
            self.get_world(world_id, owner=owner)
            rows = [
                record
                for (w, o, _v), record in self._blueprints.items()
                if w == world_id and o == owner
            ]
            rows.sort(key=lambda r: r.blueprint_version, reverse=True)
            return rows[offset: offset + limit]

    def mark_stale(self, world_id: str, *, owner: str, reason: str) -> int:
        with self._lock:
            self.get_world(world_id, owner=owner)
            count = 0
            for (w, o, _v), record in self._blueprints.items():
                if w == world_id and o == owner and record.status == "ready":
                    record.status = "stale"
                    record.stale_reason = reason
                    count += 1
            return count

    # ----------------------------------------------------------- objects

    def load_objects(self, world_id: str, *, owner: str) -> dict[str, ObjectRecord]:
        with self._lock:
            self.get_world(world_id, owner=owner)
            # 键是 (world_id, stable_id)：解包时第一个是 world、第二个才是 stable_id。
            return {
                stable_id: record
                for (w, stable_id), record in self._objects.items()
                if w == world_id
            }

    def sync_objects(
        self,
        *,
        world_id: str,
        owner: str,
        version: int,
        index: dict[str, dict[str, Any]],
    ) -> dict[str, int]:
        with self._lock:
            self.get_world(world_id, owner=owner)
            previous = {
                stable_id: record
                for (w, stable_id), record in self._objects.items()
                if w == world_id
            }
            added = updated = removed = revived = 0
            for stable, payload in index.items():
                key = (world_id, stable)
                row = self._objects.get(key)
                if row is None:
                    self._objects[key] = ObjectRecord(
                        stable_id=stable,
                        kind=payload["kind"],
                        parent_stable_id=payload.get("parent", ""),
                        graph_node_ref=payload.get("graph_node_ref", ""),
                        graph_node_id=payload.get("graph_node_id"),
                        first_version=version,
                        last_version=version,
                        position=payload.get("position") or {},
                        payload=payload.get("payload") or {},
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
            return {"added": added, "updated": updated, "removed": removed, "revived": revived}

    def bind_graph_nodes(
        self, world_id: str, *, owner: str, node_ids_by_ref: dict[str, uuid.UUID]
    ) -> int:
        if not node_ids_by_ref:
            return 0
        with self._lock:
            self.get_world(world_id, owner=owner)
            bound = 0
            for (w, _stable), row in self._objects.items():
                if w != world_id or not row.graph_node_ref:
                    continue
                target = node_ids_by_ref.get(row.graph_node_ref)
                if target is not None:
                    row.graph_node_id = target
                    bound += 1
            return bound

    def clear(self) -> None:
        with self._lock:
            self._worlds.clear()
            self._slug_index.clear()
            self._blueprints.clear()
            self._objects.clear()


__all__ = [
    "BlueprintRecord",
    "InMemoryWorldStore",
    "ObjectRecord",
    "WorldRecord",
    "WorldStore",
]
