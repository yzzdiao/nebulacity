"""M5.6.1 变化检测器：知识变化 + 布局变化。

设计要点：
- **只读上游**：检测器只比较传入的两份快照（graph snapshot dict / SpatialLayoutResult），
  不写任何表、不调用 AI。这是「变化检测」与「执行」分离的前提。
- **稳定业务键**：entity_id 用 `node:<source_ref>` / `rel:<relation_slug>` / 布局里的
  stable_id，不用 UUID 或数组下标 —— 否则快照顺序一变就产生假变化。
- **知识 → 世界的映射**：节点映射到 building，关系映射到 route，这是 M5.1 已经
  采用的语义映射（见 `world/layout.py`），检测器沿用同一口径，避免自创第二套。

学习状态变化检测器在 P2 实现（依赖 learning store），本模块只负责知识侧。
"""
from __future__ import annotations

from typing import Any

from app.evolution.schemas import ChangeItem, ChangeSet, DETECTOR_VERSION
from app.layout.schemas import SpatialLayoutResult


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return {}


def _node_index(snapshot: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """图谱快照 → {source_ref: node}。兼容 nodes / graph_nodes 两种键名。"""
    raw = snapshot or {}
    nodes = raw.get("nodes") or raw.get("graph_nodes") or []
    out: dict[str, dict[str, Any]] = {}
    for item in nodes:
        node = _as_dict(item)
        ref = str(
            node.get("source_ref")
            or node.get("sourceRef")
            or node.get("slug")
            or node.get("canonical_name")
            or ""
        )
        if ref:
            out[ref] = node
    return out


def _relation_index(snapshot: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    raw = snapshot or {}
    relations = raw.get("relations") or raw.get("graph_relations") or []
    out: dict[str, dict[str, Any]] = {}
    for item in relations:
        rel = _as_dict(item)
        slug = str(
            rel.get("relation_slug")
            or rel.get("relationSlug")
            or rel.get("source_ref", "") + "->" + rel.get("target_ref", "")
            or ""
        )
        if slug and slug != "->":
            out[slug] = rel
    return out


def _semantic_node(node: dict[str, Any]) -> dict[str, Any]:
    """只取影响世界结构的字段，忽略生成时间/置信度等运行期噪声。"""
    return {
        "canonical_name": node.get("canonical_name") or node.get("canonicalName") or "",
        "category": node.get("category") or "",
        "difficulty": node.get("difficulty") or "",
        "definition": node.get("definition") or "",
    }


def _semantic_relation(rel: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": rel.get("relation_type") or rel.get("relationType") or "",
        "source": rel.get("source_ref") or rel.get("sourceRef") or "",
        "target": rel.get("target_ref") or rel.get("targetRef") or "",
        "evidence": rel.get("evidence_status") or rel.get("evidenceStatus") or "",
    }


def diff_graph_snapshots(
    *,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    reason: str = "knowledge graph version changed",
) -> list[ChangeItem]:
    """比较两个图谱版本快照，产出知识侧变化。"""
    before_nodes, after_nodes = _node_index(before), _node_index(after)
    before_rels, after_rels = _relation_index(before), _relation_index(after)
    changes: list[ChangeItem] = []

    for ref in sorted(set(after_nodes) - set(before_nodes)):
        changes.append(ChangeItem(
            source="knowledge", entity_type="building", entity_id=f"node:{ref}",
            operation="CREATE", after=_semantic_node(after_nodes[ref]),
            reason=reason, evidence=[ref],
        ))
    for ref in sorted(set(before_nodes) - set(after_nodes)):
        changes.append(ChangeItem(
            source="knowledge", entity_type="building", entity_id=f"node:{ref}",
            operation="DELETE", before=_semantic_node(before_nodes[ref]),
            reason=reason, evidence=[ref],
        ))
    for ref in sorted(set(before_nodes) & set(after_nodes)):
        old, new = _semantic_node(before_nodes[ref]), _semantic_node(after_nodes[ref])
        if old != new:
            changes.append(ChangeItem(
                source="knowledge", entity_type="building", entity_id=f"node:{ref}",
                operation="UPDATE", before=old, after=new,
                reason="knowledge node definition/category changed", evidence=[ref],
            ))

    for slug in sorted(set(after_rels) - set(before_rels)):
        changes.append(ChangeItem(
            source="knowledge", entity_type="route", entity_id=f"rel:{slug}",
            operation="CREATE", after=_semantic_relation(after_rels[slug]),
            reason=reason, evidence=[slug],
        ))
    for slug in sorted(set(before_rels) - set(after_rels)):
        changes.append(ChangeItem(
            source="knowledge", entity_type="route", entity_id=f"rel:{slug}",
            operation="DELETE", before=_semantic_relation(before_rels[slug]),
            reason=reason, evidence=[slug],
        ))
    for slug in sorted(set(before_rels) & set(after_rels)):
        old, new = _semantic_relation(before_rels[slug]), _semantic_relation(after_rels[slug])
        if old != new:
            changes.append(ChangeItem(
                source="knowledge", entity_type="route", entity_id=f"rel:{slug}",
                operation="UPDATE", before=old, after=new,
                reason="knowledge relation type/evidence changed", evidence=[slug],
            ))
    return changes


def diff_layouts_for_evolution(
    *, before: SpatialLayoutResult | None, after: SpatialLayoutResult,
    reason: str = "layout recomputed",
) -> list[ChangeItem]:
    """比较两个布局结果，产出结构侧变化（CREATE/DELETE/REPOSITION）。"""
    before_index: dict[str, tuple[str, dict[str, Any]]] = {}
    if before is not None:
        for district in before.districts:
            before_index[district.district_id] = ("district", {
                "domain_id": district.domain_id, "center": district.center.model_dump(mode="json"),
                "radius": district.radius,
            })
        for building in before.buildings:
            before_index[building.building_id] = ("building", {
                "district_id": building.district_id,
                "source_node_ref": building.source_node_ref,
                "position": building.position.model_dump(mode="json"),
                "rotation_y": building.rotation_y,
                "footprint": building.footprint.model_dump(mode="json"),
            })
        for route in before.routes:
            before_index[route.route_id] = ("route", {
                "source_object_id": route.source_object_id,
                "target_object_id": route.target_object_id,
                "points": [p.model_dump(mode="json") for p in route.points],
                "kind": route.kind.value if hasattr(route.kind, "value") else str(route.kind),
            })

    after_index: dict[str, tuple[str, dict[str, Any]]] = {}
    for district in after.districts:
        after_index[district.district_id] = ("district", {
            "domain_id": district.domain_id, "center": district.center.model_dump(mode="json"),
            "radius": district.radius,
        })
    for building in after.buildings:
        after_index[building.building_id] = ("building", {
            "district_id": building.district_id,
            "source_node_ref": building.source_node_ref,
            "position": building.position.model_dump(mode="json"),
            "rotation_y": building.rotation_y,
            "footprint": building.footprint.model_dump(mode="json"),
        })
    for route in after.routes:
        after_index[route.route_id] = ("route", {
            "source_object_id": route.source_object_id,
            "target_object_id": route.target_object_id,
            "points": [p.model_dump(mode="json") for p in route.points],
            "kind": route.kind.value if hasattr(route.kind, "value") else str(route.kind),
        })

    changes: list[ChangeItem] = []
    for entity_id in sorted(set(after_index) - set(before_index)):
        kind, payload = after_index[entity_id]
        changes.append(ChangeItem(
            source="knowledge", entity_type=kind, entity_id=entity_id,
            operation="CREATE", after=payload, reason=reason,
        ))
    for entity_id in sorted(set(before_index) - set(after_index)):
        kind, payload = before_index[entity_id]
        changes.append(ChangeItem(
            source="knowledge", entity_type=kind, entity_id=entity_id,
            operation="DELETE", before=payload, reason=reason,
        ))
    for entity_id in sorted(set(before_index) & set(after_index)):
        kind, old = before_index[entity_id]
        _, new = after_index[entity_id]
        if old != new:
            changes.append(ChangeItem(
                source="knowledge", entity_type=kind, entity_id=entity_id,
                operation="REPOSITION", before=old, after=new,
                reason="layout geometry changed",
            ))
    return changes


def build_change_set(
    *, owner: str, world_id: str, base_version: int,
    graph_id: str = "", base_graph_version: int = 0, target_graph_version: int = 0,
    changes: list[ChangeItem] | None = None, generated_at: str = "",
) -> ChangeSet:
    """组装 ChangeSet 并计算 checksum（顺序无关）。"""
    return ChangeSet(
        owner=owner, world_id=world_id, base_version=base_version,
        graph_id=graph_id, base_graph_version=base_graph_version,
        target_graph_version=target_graph_version,
        changes=list(changes or []), detector_version=DETECTOR_VERSION,
        generated_at=generated_at,
    )


__all__ = [
    "diff_graph_snapshots", "diff_layouts_for_evolution", "build_change_set",
]
