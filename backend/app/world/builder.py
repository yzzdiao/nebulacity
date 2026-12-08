"""M5.1 组装器：`GraphVersion.snapshot` + `WorldGenerationConfig` → `WorldBlueprint`。

**边界职责**：`mapping.py` 决定语义分组，`layout.py` 决定几何，本模块只做
「拼装 + 打 checksum + 计算统计 + 反查索引」。三个模块都不碰 DB、不碰 three.js，
因此可以纯函数单测 —— 这是 §5「确定性可复现」能被验证的前提。

**增量与稳定 ID**：`reuse_stable_ids=True` 时本模块接受上一版的
`stable_id → 空间对象` 快照，用于生成 diff（新增/删除/移动/尺寸变化）。ID 本身
是语义哈希，不需要「复用」也不会漂移；参数存在的意义是让调用方能拿到**可读的
差异报告**，以及在未来引入非语义 ID 策略时保留接口。
"""
from __future__ import annotations

import time
from typing import Any

from app.world.layout import LayoutResult, build_layout
from app.world.mapping import SemanticPlan, build_semantic_plan
from app.world.schemas import (
    BLUEPRINT_SCHEMA_VERSION,
    GENERATION_CONFIG_VERSION,
    ASSET_MANIFEST_VERSION,
    BlueprintStatus,
    WorldBlueprint,
    WorldGenerationConfig,
    WorldGenerationMetadata,
    stable_id,
)


def world_id_for(*, owner: str, graph_id: str, config: WorldGenerationConfig) -> str:
    """世界 ID：`(owner, graph_id, config 签名)` 派生。

    同 owner 同图谱同配置 → 同一个世界（重新生成只是新版本，不是新世界）。
    换配置 → 新世界（§7「同一个知识图谱能否生成多个不同风格的世界」）。
    不含 blueprint_version：版本是世界的属性，不是身份的一部分。
    """
    return stable_id("world", owner, graph_id, config.signature)


def assemble_blueprint(
    snapshot: dict[str, Any],
    *,
    owner: str,
    graph_id: str,
    graph_version: int,
    config: WorldGenerationConfig,
    world_id: str = "",
    blueprint_version: int = 1,
    previous: dict[str, Any] | None = None,
    semantic_plan: SemanticPlan | None = None,
) -> tuple[WorldBlueprint, LayoutResult, SemanticPlan]:
    """组装一份完整蓝图。返回 (blueprint, layout, plan) 便于调用方取统计与 diff。

    `previous` 是上一版的 `{"objects": {stable_id: {...}}}`，用于 diff。

    `semantic_plan` 是 M5.2 接缝：规划阶段（`app/world_planning/assembler.py`）已经把
    AI 的语义建议修成合法的 `SemanticPlan`（domains / hubs / members / room_plan），
    传进来就跳过 `build_semantic_plan`，几何仍由 `build_layout` 确定性派生。
    **只替换语义层，不替换几何层** —— 传进来的 plan 也必须能通过 layout 的同一套
    约束，否则出来的坐标依旧是「按 AI 意思摆的」。
    """
    started = time.perf_counter()
    plan = semantic_plan or build_semantic_plan(snapshot, config=config)
    layout = build_layout(plan, config=config)
    resolved_world = world_id or world_id_for(
        owner=owner, graph_id=graph_id, config=config
    )

    metadata = WorldGenerationMetadata(
        generator="nebula-world-generator",
        generator_version=BLUEPRINT_SCHEMA_VERSION,
        layout_strategy=config.layout_strategy,
        config_signature=config.signature,
        seed=config.seed,
        node_count=plan.node_count,
        relation_count=len(plan.relations),
        district_count=len(layout.districts),
        building_count=layout.building_count,
        room_count=layout.room_count,
        anchor_count=layout.anchor_count,
        connection_count=len(layout.connections),
        orphan_count=sum(len(v) for v in plan.orphans.values()),
        merged_node_count=sum(
            len(room.merged_node_refs)
            for district in layout.districts
            for building in district.buildings
            for room in building.rooms
        ),
        warnings=list(layout.warnings) + list(plan.warnings),
    )

    blueprint = WorldBlueprint(
        world_id=resolved_world,
        graph_id=graph_id,
        graph_version=graph_version,
        schema_version=BLUEPRINT_SCHEMA_VERSION,
        generation_config=config,
        districts=layout.districts,
        connections=layout.connections,
        generation_metadata=metadata,
        blueprint_version=blueprint_version,
        config_version=GENERATION_CONFIG_VERSION,
        asset_version=ASSET_MANIFEST_VERSION,
        status=BlueprintStatus.READY if layout.districts else BlueprintStatus.DRAFT,
        trace_index=dict(sorted(layout.object_index.items())),
        bounds=layout.bounds,
    )

    # checksum 必须在 metadata 定稿后算，但 metadata.checksum 自身不能参与哈希
    # （否则自指）。先算结构哈希再回填，回填不改变结构。
    checksum = blueprint.compute_checksum()
    blueprint.generation_metadata.checksum = checksum
    blueprint.generation_metadata.elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
    return blueprint, layout, plan


# ----------------------------------------------------------------- 对象索引 / diff


def object_index_of(blueprint: WorldBlueprint) -> dict[str, dict[str, Any]]:
    """`stable_id → 索引行`。写入 `world_objects` 与算 diff 都用它。

    `payload` 只放**查询需要的少量字段**：kind 之外的一切（房间、锚点）都能从
    蓝图快照里取。把整份对象塞进索引行等于把 JSONB 存两份。
    """
    index: dict[str, dict[str, Any]] = {}
    for district in blueprint.districts:
        index[district.district_id] = {
            "kind": "district",
            "parent": "",
            "graph_node_ref": "",
            "graph_node_id": None,
            "position": {"x": district.center.x, "z": district.center.z},
            "payload": {
                "name": district.name,
                "radius": district.radius,
                "accent": district.accent,
                "order_index": district.order_index,
            },
        }
        for building in district.buildings:
            index[building.building_id] = {
                "kind": "building",
                "parent": district.district_id,
                "graph_node_ref": building.trace.source_ref,
                "graph_node_id": None,
                "position": {"x": building.position.x, "z": building.position.z},
                "payload": {
                    "name": building.name,
                    "kind": building.kind,
                    "height": building.height,
                    "footprint": {
                        "width": building.footprint.width,
                        "depth": building.footprint.depth,
                    },
                    "rotation_y": building.rotation_y,
                    "variant": building.variant,
                },
            }
            for room in building.rooms:
                index[room.room_id] = {
                    "kind": "room",
                    "parent": building.building_id,
                    "graph_node_ref": room.trace.source_ref,
                    "graph_node_id": None,
                    "position": {
                        "x": building.position.x,
                        "z": building.position.z,
                        "level": room.level,
                    },
                    "payload": {
                        "name": room.name,
                        "radius": room.radius,
                        "height": room.height,
                        "anchor_count": len(room.anchors),
                    },
                }
                for anchor in room.anchors:
                    index[anchor.anchor_id] = {
                        "kind": "anchor",
                        "parent": room.room_id,
                        "graph_node_ref": anchor.trace.source_ref,
                        "graph_node_id": None,
                        "position": {
                            "angle": anchor.angle,
                            "radius": anchor.radius,
                            "height": anchor.height,
                        },
                        "payload": {"kind": anchor.kind.value, "label": anchor.label},
                    }
    return index


def diff_against(
    previous_index: dict[str, dict[str, Any]],
    current_index: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """两版的对象索引对比。§7「重新生成如何保留已有空间 ID」的证据面。"""
    previous_ids = set(previous_index)
    current_ids = set(current_index)
    added = sorted(current_ids - previous_ids)
    removed = sorted(previous_ids - current_ids)
    kept = previous_ids & current_ids
    moved: list[dict[str, Any]] = []
    reshaped: list[dict[str, Any]] = []
    for stable in sorted(kept):
        before = previous_index[stable].get("position") or {}
        after = current_index[stable].get("position") or {}
        if any(
            abs(float(before.get(key, 0.0)) - float(after.get(key, 0.0))) > 1e-6
            for key in set(before) | set(after)
        ):
            moved.append({"stableId": stable, "kind": current_index[stable]["kind"],
                          "from": before, "to": after})
        before_payload = previous_index[stable].get("payload") or {}
        after_payload = current_index[stable].get("payload") or {}
        if before_payload != after_payload:
            reshaped.append({"stableId": stable, "kind": current_index[stable]["kind"]})
    return {
        "added": added,
        "removed": removed,
        "kept": len(kept),
        "moved": moved,
        "reshaped": reshaped,
        "stableIdReuseRate": round(len(kept) / max(1, len(current_ids)), 4),
    }


__all__ = [
    "assemble_blueprint",
    "diff_against",
    "object_index_of",
    "world_id_for",
]
