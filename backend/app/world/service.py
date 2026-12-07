"""M5.1 世界编排服务。

**职责边界**（§5「AI 语义规划与确定性布局必须分开」的落点）：

- 本模块**不产生任何语义判断**。它只做四件事：取图谱快照 → 交给纯函数组装 →
  落库并同步索引 → 算增量差异。
- 语义规划（哪些节点归哪个域、谁是枢纽）全部在 `mapping.py`，是确定性规则；
  布局（坐标、碰撞、间距、边界）全部在 `layout.py`，也是确定性计算。
- 未来接入 LLM 时，**唯一入口是 `SemanticHints`**：模型只能提供「分组偏好 /
  主题命名 / 风格隐喻」，它不接触坐标，也不改变稳定 ID 的生成规则。这样
  「同图谱版本 + 同配置 = 同 Blueprint」这条可复现性契约不会被模型随机性破坏。

**为什么 Service 只依赖 Port 不依赖具体 Store**：与 M4.5 同 —— 生成/保存/同步
在 Mock 与 PG 下必须是同一份代码，差异只在 Store 边界。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Protocol

from app.knowledge_graph.store import VersionRecord
from app.world.builder import (
    assemble_blueprint,
    diff_against,
    object_index_of,
    world_id_for,
)
from app.world.exceptions import (
    WorldNotFoundError,
    WorldStateError,
    WorldValidationError,
)
from app.world.layout import LayoutResult
from app.world.mapping import SemanticPlan
from app.world.schemas import (
    BLUEPRINT_SCHEMA_VERSION,
    ASSET_MANIFEST_VERSION,
    GENERATION_CONFIG_VERSION,
    BlueprintDetail,
    BlueprintSummary,
    BlueprintStatus,
    GenerateBlueprintRequest,
    GenerateBlueprintResponse,
    WorldBlueprint,
    WorldGenerationConfig,
    WorldObjectSummary,
    WorldSummary,
)
from app.world.store import BlueprintRecord, WorldRecord, WorldStore

logger = logging.getLogger(__name__)


class GraphVersionSource(Protocol):
    """M4.4 图谱存储里 M5 需要的**唯一**读取面。

    刻意只声明两个只读方法：`get_version` 取快照、`list_versions` 供「世界落后于
    图谱」判定。M5 不许调 `create_draft`/`commit_draft_atomic` —— 世界生成永远
    **不写知识层**（§10「不许 AI 直写正式知识库」的延伸）。
    """

    def get_version(
        self, graph_id: str, version_no: int, *, owner: str
    ) -> VersionRecord: ...

    def list_versions(self, graph_id: str, *, owner: str) -> list[VersionRecord]: ...


def _world_summary(record: WorldRecord) -> WorldSummary:
    return WorldSummary(
        world_id=record.world_id,
        graph_id=record.graph_id,
        name=record.name,
        description=record.description,
        status=record.status,
        generation_config=record.generation_config,
        current_blueprint_version=record.current_blueprint_version,
        latest_graph_version_no=record.latest_graph_version_no,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _blueprint_summary(record: BlueprintRecord, blueprint: WorldBlueprint) -> BlueprintSummary:
    meta = blueprint.generation_metadata
    return BlueprintSummary(
        world_id=record.world_id,
        blueprint_version=record.blueprint_version,
        graph_id=record.graph_id,
        graph_version=record.graph_version_no,
        schema_version=record.schema_version,
        status=BlueprintStatus(record.status),
        checksum=record.checksum,
        district_count=meta.district_count,
        building_count=meta.building_count,
        room_count=meta.room_count,
        anchor_count=meta.anchor_count,
        connection_count=meta.connection_count,
        stale_reason=record.stale_reason,
        created_at=record.created_at,
    )


def _parse_blueprint(record: BlueprintRecord) -> WorldBlueprint:
    """把库里存的 JSON 还原成模型。

    走 `model_validate` 而不是直接返回 dict：读回时再校验一遍，能在「历史蓝图
    是旧 schema 写的」时立刻暴露，而不是让前端拿到一个缺字段的对象。
    """
    try:
        return WorldBlueprint.model_validate(record.blueprint)
    except Exception as exc:  # noqa: BLE001 - 转成领域错误，带版本号便于定位
        raise WorldValidationError(
            f"stored blueprint v{record.blueprint_version} does not match "
            f"schema {BLUEPRINT_SCHEMA_VERSION}: {exc}"
        ) from exc


def _detail(
    record: BlueprintRecord,
    blueprint: WorldBlueprint,
    *,
    diff: dict[str, Any] | None = None,
) -> BlueprintDetail:
    return BlueprintDetail(
        world_id=record.world_id,
        blueprint_version=record.blueprint_version,
        graph_id=record.graph_id,
        graph_version=record.graph_version_no,
        schema_version=record.schema_version,
        status=BlueprintStatus(record.status),
        checksum=record.checksum,
        stale_reason=record.stale_reason,
        created_at=record.created_at,
        blueprint=blueprint,
        generation_metadata=blueprint.generation_metadata,
        diff=diff or {},
    )


class WorldService:
    """世界生成与查询。所有方法强制 owner。"""

    def __init__(self, store: WorldStore, *, graph_store: GraphVersionSource) -> None:
        self.store = store
        self.graph_store = graph_store

    # ------------------------------------------------------------- 生成

    def generate(
        self, *, owner: str, request: GenerateBlueprintRequest
    ) -> GenerateBlueprintResponse:
        config = request.config
        version_record = self._load_graph_version(
            owner=owner,
            graph_id=request.graph_id,
            graph_version=request.graph_version,
        )
        world_id = request.world_id or world_id_for(
            owner=owner, graph_id=request.graph_id, config=config
        )
        world, reused_world = self.store.ensure_world(
            owner=owner,
            slug=world_id,
            graph_id=request.graph_id,
            name=self._world_name(request.graph_id, config),
            description=self._world_description(config),
            generation_config=config.model_dump(mode="json"),
            config_signature=config.signature,
            latest_graph_version_no=version_record.version_no,
        )

        # 上一版对象索引作为「增量基线」。`reuse_stable_ids=False` 时清空基线：
        # 那时所有 stable ID 都会重新派生，拿旧索引比对只会谎报「全部移除」。
        previous_records = self.store.load_objects(world_id, owner=owner)
        previous_index: dict[str, dict[str, Any]] = {}
        if request.reuse_stable_ids:
            previous_index = {
                stable: {
                    "kind": record.kind,
                    "position": dict(record.position),
                    "payload": dict(record.payload),
                }
                for stable, record in previous_records.items()
            }

        blueprint, layout, plan = assemble_blueprint(
            version_record.snapshot,
            owner=owner,
            graph_id=request.graph_id,
            graph_version=version_record.version_no,
            config=config,
            world_id=world_id,
        )

        record = self.store.save_blueprint(
            world_id=world_id,
            owner=owner,
            graph_id=request.graph_id,
            graph_version_no=version_record.version_no,
            schema_version=BLUEPRINT_SCHEMA_VERSION,
            config_version=GENERATION_CONFIG_VERSION,
            asset_version=ASSET_MANIFEST_VERSION,
            status=blueprint.status.value,
            blueprint=blueprint.model_dump(mode="json"),
            generation_metadata=blueprint.generation_metadata.model_dump(mode="json"),
            checksum=blueprint.generation_metadata.checksum,
        )
        blueprint.blueprint_version = record.blueprint_version
        blueprint.world_id = world_id

        index = object_index_of(blueprint)
        stats = self.store.sync_objects(
            world_id=world_id, owner=owner, version=record.blueprint_version, index=index
        )
        bound = self.store.bind_graph_nodes(
            world_id=world_id,
            owner=owner,
            node_ids_by_ref=self._node_ids_by_ref(
                owner=owner, graph_id=request.graph_id, refs=set(layout.object_index)
            ),
        )

        diff = diff_against(previous_index, index)
        diff["objects"] = stats
        diff["graphNodeBindings"] = bound

        return GenerateBlueprintResponse(
            world=_world_summary(self.store.get_world(world_id, owner=owner)),
            blueprint=_blueprint_summary(record, blueprint),
            detail=_detail(record, blueprint, diff=diff),
            diff=diff,
            reused_world=reused_world,
        )

    def _load_graph_version(
        self, *, owner: str, graph_id: str, graph_version: int
    ) -> VersionRecord:
        """`graph_version<=0` 表示「取最新已提交版本」。

        只读 `graph_versions`，绝不读 `graph_drafts`（M4.5 §7 硬约束）。
        """
        if graph_version > 0:
            return self.graph_store.get_version(graph_id, graph_version, owner=owner)
        versions = self.graph_store.list_versions(graph_id, owner=owner)
        if not versions:
            raise WorldNotFoundError(
                f"graph {graph_id} has no committed version; commit a graph draft first"
            )
        return max(versions, key=lambda v: v.version_no)

    def _node_ids_by_ref(
        self, *, owner: str, graph_id: str, refs: set[str]
    ) -> dict[str, uuid.UUID]:
        """把 `source_ref` 解析成 `graph_nodes.id`（真外键）。

        实现方式：读最新版本的节点 UUID 映射。M4.4 的 `VersionRecord.snapshot`
        只带 `source_ref` 不带 UUID，所以这里从 Store 的版本快照旁路取 —— 生产
        后端（`PgGraphStore`）会给出 UUID，内存后端给空表（允许 NULL 外键）。
        """
        resolver = getattr(self.graph_store, "node_ids_by_ref", None)
        if resolver is None:
            return {}
        try:
            mapping = resolver(graph_id, owner=owner)
        except Exception:  # noqa: BLE001 - 解析失败不阻断生成，外键留 NULL
            logger.warning("graph node id resolution failed for %s", graph_id, exc_info=True)
            return {}
        return {ref: pk for ref, pk in (mapping or {}).items() if ref in refs}

    def _world_name(self, graph_id: str, config: WorldGenerationConfig) -> str:
        return f"{graph_id} · {config.style_preset}"

    def _world_description(self, config: WorldGenerationConfig) -> str:
        return (
            f"由 {config.layout_strategy.value} 布局生成的知识世界，"
            f"seed={config.seed}，schema {BLUEPRINT_SCHEMA_VERSION}"
        )

    # ------------------------------------------------------------- 查询

    def list_worlds(
        self, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[WorldSummary]:
        return [
            _world_summary(record)
            for record in self.store.list_worlds(owner=owner, limit=limit, offset=offset)
        ]

    def get_world(self, world_id: str, *, owner: str) -> WorldSummary:
        return _world_summary(self.store.get_world(world_id, owner=owner))

    def get_blueprint(
        self, world_id: str, *, owner: str, version: int | None = None
    ) -> BlueprintDetail:
        record = self.store.get_blueprint(world_id, owner=owner, version=version)
        return _detail(record, _parse_blueprint(record))

    def list_blueprints(
        self, world_id: str, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[BlueprintSummary]:
        out: list[BlueprintSummary] = []
        for record in self.store.list_blueprints(
            world_id, owner=owner, limit=limit, offset=offset
        ):
            out.append(_blueprint_summary(record, _parse_blueprint(record)))
        return out

    def get_objects(self, world_id: str, *, owner: str) -> list[WorldObjectSummary]:
        """对象索引（含 `removedInVersion`），供前端做增量更新与「消失对象」提示。"""
        records = self.store.load_objects(world_id, owner=owner)
        return [
            WorldObjectSummary(
                stable_id=r.stable_id,
                kind=r.kind,
                parent_stable_id=r.parent_stable_id,
                graph_node_ref=r.graph_node_ref,
                graph_node_id=str(r.graph_node_id) if r.graph_node_id else None,
                first_version=r.first_version,
                last_version=r.last_version,
                removed_in_version=r.removed_in_version,
                position=r.position or {},
                payload=r.payload or {},
            )
            for r in sorted(records.values(), key=lambda x: x.stable_id)
        ]

    # --------------------------------------------------------- 陈旧标记

    def sync_graph_state(self, world_id: str, *, owner: str) -> dict[str, Any]:
        """对比世界记录的图谱版本与图谱当前最新版本。

        **不自动重建**：只把 `ready` 的蓝图标 `stale` 并在返回值里说明原因。
        自动重建会在一次 commit 后把所有世界一起重排，用户视角是「刚打开的世界
        突然变了」；M5 显式提供 `stale` 状态让前端提示、让用户决定何时重建
        （§7「知识图谱更新后如何进行局部重建」）。
        """
        world = self.store.get_world(world_id, owner=owner)
        versions = self.graph_store.list_versions(world.graph_id, owner=owner)
        if not versions:
            return {"stale": False, "worldVersion": world.latest_graph_version_no,
                    "latestGraphVersion": 0, "marked": 0}
        latest = max(v.version_no for v in versions)
        if latest <= world.latest_graph_version_no:
            return {"stale": False, "worldVersion": world.latest_graph_version_no,
                    "latestGraphVersion": latest, "marked": 0}
        marked = self.store.mark_stale(
            world_id,
            owner=owner,
            reason=(
                f"knowledge graph advanced to v{latest} "
                f"(world was built from v{world.latest_graph_version_no})"
            ),
        )
        return {
            "stale": True,
            "worldVersion": world.latest_graph_version_no,
            "latestGraphVersion": latest,
            "marked": marked,
        }

    # ------------------------------------------------------------- 校验

    def verify(self, world_id: str, *, owner: str, version: int | None = None) -> dict[str, Any]:
        """可验证性自检：checksum 复算 + 引用完整性 + 状态汇总。

        「可验证」是 §9 的明确要求之一。这里做三件不看数据库也能做的检查：
        ① 存下来的 checksum 能否用快照本身复算出来；
        ② 每条连接的两端是否都在对象索引里；
        ③ 每栋建筑的 `district_id` 是否指向本蓝图内的城区。
        """
        record = self.store.get_blueprint(world_id, owner=owner, version=version)
        blueprint = _parse_blueprint(record)
        recomputed = blueprint.compute_checksum()
        issues: list[str] = []
        if recomputed != record.checksum:
            issues.append(
                f"checksum mismatch: stored={record.checksum[:16]} recomputed={recomputed[:16]}"
            )
        known = {b.building_id for d in blueprint.districts for b in d.buildings}
        known |= {r.room_id for d in blueprint.districts for b in d.buildings for r in b.rooms}
        known |= {d.district_id for d in blueprint.districts}
        for conn in blueprint.connections:
            for endpoint in (conn.source, conn.target):
                if endpoint.object_id not in known:
                    issues.append(
                        f"connection {conn.connection_id} references unknown "
                        f"{endpoint.kind.value} {endpoint.object_id}"
                    )
        district_ids = {d.district_id for d in blueprint.districts}
        for district in blueprint.districts:
            for building in district.buildings:
                if building.district_id != district.district_id:
                    issues.append(
                        f"building {building.building_id} claims district "
                        f"{building.district_id} but sits under {district.district_id}"
                    )
        if blueprint.bounds.width <= 0 or blueprint.bounds.depth <= 0:
            issues.append("world bounds are degenerate (width or depth <= 0)")
        return {
            "worldId": record.world_id,
            "blueprintVersion": record.blueprint_version,
            "graphVersion": record.graph_version_no,
            "valid": not issues,
            "checksumMatch": recomputed == record.checksum,
            "issues": issues,
            "counts": {
                "districts": len(blueprint.districts),
                "buildings": len(known),
                "connections": len(blueprint.connections),
            },
        }


__all__ = ["GraphVersionSource", "WorldService"]
