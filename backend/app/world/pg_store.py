"""M5.1 世界存储的 PostgreSQL 实现。

**每次调用一个短事务**（与 `PgAcquisitionStore` 同策略）：布局计算在前、落库在后，
写一次就完，不需要跨多个请求持锁。唯一的复合写是 `save_blueprint`：蓝图行 +
`worlds.current_blueprint_version` 必须在同一事务里，否则会出现「蓝图存了但世界
还指向旧版」的悬空状态。

**对外一律 slug，UUID 只在仓库内部**（M4.5 定的跨模块契约）。
"""
from __future__ import annotations

import uuid
from typing import Any, Callable

from app.core.database import get_session_factory
from app.core.uow import unit_of_work
from app.models.world import WorldBlueprintModel, WorldModel, WorldObjectModel
from app.world.exceptions import WorldNotFoundError
from app.world.repository import WorldRepository
from app.world.store import BlueprintRecord, ObjectRecord, WorldRecord


def _iso(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat(timespec="seconds")
    return str(value)


def _to_world(row: WorldModel) -> WorldRecord:
    return WorldRecord(
        world_id=row.slug,
        owner=row.owner,
        graph_id=row.graph_id,
        name=row.name,
        description=row.description or "",
        status=row.status,
        generation_config=dict(row.generation_config or {}),
        config_signature=row.config_signature,
        current_blueprint_version=int(row.current_blueprint_version or 0),
        latest_graph_version_no=int(row.latest_graph_version_no or 0),
        created_at=_iso(row.created_at),
        updated_at=_iso(row.updated_at),
    )


def _to_blueprint(row: WorldBlueprintModel) -> BlueprintRecord:
    return BlueprintRecord(
        world_id="",  # 由调用方用 world.slug 填充，避免为取 slug 再查一次
        owner=row.owner,
        blueprint_version=int(row.blueprint_version),
        graph_id=row.graph_id,
        graph_version_no=int(row.graph_version_no),
        schema_version=row.schema_version,
        config_version=row.config_version,
        asset_version=row.asset_version,
        status=row.status,
        blueprint=dict(row.blueprint or {}),
        generation_metadata=dict(row.generation_metadata or {}),
        checksum=row.checksum,
        stale_reason=row.stale_reason or "",
        created_at=_iso(row.created_at),
    )


def _to_object(row: WorldObjectModel) -> ObjectRecord:
    return ObjectRecord(
        stable_id=row.stable_id,
        kind=row.kind,
        parent_stable_id=row.parent_stable_id or "",
        graph_node_ref=row.graph_node_ref or "",
        graph_node_id=row.graph_node_id,
        first_version=int(row.first_version),
        last_version=int(row.last_version),
        removed_in_version=(
            int(row.removed_in_version) if row.removed_in_version is not None else None
        ),
        position=dict(row.position or {}),
        payload=dict(row.payload or {}),
    )


class PgWorldStore:
    """`WorldStore` 的持久化实现。持 session factory，不持 session。"""

    def __init__(self, session_factory: Callable[[], Any] | None = None) -> None:
        self._session_factory = session_factory or get_session_factory()

    def _uow(self) -> Any:
        return unit_of_work(self._session_factory())

    # -------------------------------------------------------------- world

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
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            row = repo.find_world(owner=owner, world_id=slug)
            if row is not None:
                row.latest_graph_version_no = max(
                    int(row.latest_graph_version_no or 0), latest_graph_version_no
                )
                uow.flush()
                return _to_world(row), True
            created = repo.create_world(
                slug=slug,
                owner=owner,
                graph_id=graph_id,
                name=name,
                description=description,
                generation_config=generation_config,
                config_signature=config_signature,
                latest_graph_version_no=latest_graph_version_no,
            )
            return _to_world(created), False

    def _world_row(self, repo: WorldRepository, world_id: str, owner: str) -> WorldModel:
        row = repo.find_world(owner=owner, world_id=world_id)
        if row is None:
            # 跨 owner 与不存在同 404，不泄漏存在性。
            raise WorldNotFoundError(f"world {world_id} not found")
        return row

    def get_world(self, world_id: str, *, owner: str) -> WorldRecord:
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            return _to_world(self._world_row(repo, world_id, owner))

    def list_worlds(self, *, owner: str, limit: int = 50, offset: int = 0) -> list[WorldRecord]:
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            return [
                _to_world(row)
                for row in repo.list_worlds(owner=owner, limit=limit, offset=offset)
            ]

    def update_world(self, world_id: str, *, owner: str, **fields: Any) -> WorldRecord:
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            row = self._world_row(repo, world_id, owner)
            return _to_world(repo.update_world(row, **fields))

    # ---------------------------------------------------------- blueprint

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
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            world = self._world_row(repo, world_id, owner)
            version = repo.next_blueprint_version(world.id)
            row = repo.create_blueprint(
                world_id=world.id,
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
            # 同一事务内推进指针：蓝图存在但世界仍指旧版会是悬空状态。
            repo.update_world(
                world,
                current_blueprint_version=version,
                latest_graph_version_no=max(
                    int(world.latest_graph_version_no or 0), graph_version_no
                ),
            )
            record = _to_blueprint(row)
            record.world_id = world.slug
            return record

    def get_blueprint(
        self, world_id: str, *, owner: str, version: int | None = None
    ) -> BlueprintRecord:
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            world = self._world_row(repo, world_id, owner)
            row = repo.find_blueprint(world_id=world.id, version=version)
            if row is None:
                raise WorldNotFoundError(
                    f"blueprint {version if version is not None else 'latest'} "
                    f"of world {world_id} not found"
                )
            record = _to_blueprint(row)
            record.world_id = world.slug
            return record

    def list_blueprints(
        self, world_id: str, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[BlueprintRecord]:
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            world = self._world_row(repo, world_id, owner)
            out: list[BlueprintRecord] = []
            for row in repo.list_blueprints(world_id=world.id, limit=limit, offset=offset):
                record = _to_blueprint(row)
                record.world_id = world.slug
                out.append(record)
            return out

    def mark_stale(self, world_id: str, *, owner: str, reason: str) -> int:
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            world = self._world_row(repo, world_id, owner)
            return repo.mark_stale(world.id, reason=reason)

    # ------------------------------------------------------------ objects

    def load_objects(self, world_id: str, *, owner: str) -> dict[str, ObjectRecord]:
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            world = self._world_row(repo, world_id, owner)
            return {
                stable: _to_object(row)
                for stable, row in repo.load_objects(world.id).items()
            }

    def sync_objects(
        self,
        *,
        world_id: str,
        owner: str,
        version: int,
        index: dict[str, dict[str, Any]],
    ) -> dict[str, int]:
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            world = self._world_row(repo, world_id, owner)
            previous = repo.load_objects(world.id)
            return repo.sync_objects(
                world_id=world.id, version=version, index=index, previous=previous
            )

    def bind_graph_nodes(
        self, world_id: str, *, owner: str, node_ids_by_ref: dict[str, uuid.UUID]
    ) -> int:
        if not node_ids_by_ref:
            return 0
        with self._uow() as uow:
            repo = WorldRepository(uow.session)
            world = self._world_row(repo, world_id, owner)
            return repo.bind_graph_nodes(world.id, node_ids_by_ref=node_ids_by_ref)

    def clear(self) -> None:
        """测试/清场用：整表删（`world_objects`/`world_blueprints` 由 FK CASCADE 跟随）。"""
        with self._uow() as uow:
            uow.session.query(WorldObjectModel).delete()
            uow.session.query(WorldBlueprintModel).delete()
            uow.session.query(WorldModel).delete()
            uow.flush()


__all__ = ["PgWorldStore"]
