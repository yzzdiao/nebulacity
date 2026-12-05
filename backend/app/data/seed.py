"""可重复种子：从 M3.1 的 nebula_seed.json 幂等灌入 PostgreSQL。

契约：
- 先看 slug 存在与否 → update_or_create，不盲目 insert；
- 顺序：users → cities → districts → knowledge_nodes → buildings →
  building_knowledge → knowledge_relations → learning_records；
- 全部只 `flush()`，commit 由 UnitOfWork 负责，保证「整批成功或整批回滚」；
- 关系 id 与 M3.1 完全一致（source--type--target），API 契约零变化。
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import BACKEND_DIR
from app.models import (
    BuildingKnowledgeModel,
    BuildingModel,
    CityModel,
    DistrictModel,
    KnowledgeNodeModel,
    KnowledgeRelationModel,
    LearningRecordModel,
    UserModel,
)
from app.repositories.relations import _relation_id

SEED_PATH = BACKEND_DIR / "app" / "data" / "nebula_seed.json"


def load_seed() -> dict[str, Any]:
    with SEED_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _get_or_create(session: Session, model, slug: str, defaults: dict[str, Any]):
    obj = session.scalar(select(model).where(model.slug == slug))
    if obj is None:
        obj = model(slug=slug, **defaults)
        session.add(obj)
        session.flush()
    else:
        for key, value in defaults.items():
            setattr(obj, key, value)
        session.flush()
    return obj


def seed_database(session: Session) -> dict[str, int]:
    """幂等灌库；返回各表写入/更新条数。"""
    data = load_seed()
    counts: dict[str, int] = defaultdict(int)

    demo_user = _get_or_create(
        session,
        UserModel,
        "demo-user",
        {"email": None, "display_name": "Demo User", "is_demo": True},
    )
    counts["users"] += 1

    city = _get_or_create(
        session,
        CityModel,
        "nebulacity",
        {
            "owner_id": demo_user.id,
            "name": "NEBULA CITY",
            "description": "AI 知识记忆宫殿",
            "theme": "deep-space",
            "config": dict(data["stats"]),
            "is_demo": True,
        },
    )
    counts["cities"] += 1

    # 城区：4 个正式城区 + 1 个 core 演示城区（FK 合法化，API 仍 404）
    district_configs: list[tuple[str, dict[str, Any], bool]] = [
        (d["id"], d["meta"], False) for d in data["cityDistricts"]
    ]
    core_meta = {
        "id": "core",
        "name": "Core",
        "cnName": "核心区",
        "center": [0, 0],
        "radius": 60,
        "accent": "#7C8CFF",
        "signature": "knowledge-tower",
        "description": "演示核心区：承载中央 AI 塔，不作为可探索城区暴露。",
    }
    district_configs.append(("core", core_meta, True))

    district_ids: dict[str, Any] = {}
    for index, (slug, meta, is_core) in enumerate(district_configs):
        d = _get_or_create(
            session,
            DistrictModel,
            slug,
            {
                "city_id": city.id,
                "name": meta.get("name", slug),
                "cn_name": meta.get("cnName", ""),
                "description": meta.get("description", ""),
                "center_x": float(meta.get("center", [0, 0])[0]),
                "center_y": float(meta.get("center", [0, 0])[1]),
                "radius": float(meta.get("radius", 0)),
                "accent": meta.get("accent", "#7C8CFF"),
                "signature": meta.get("signature", "knowledge-tower"),
                "order_index": index,
                "is_demo_core": is_core,
            },
        )
        district_ids[slug] = d.id
        counts["districts"] += 1

    node_ids: dict[str, Any] = {}
    for raw in data["knowledgeNodes"]:
        slug = raw["id"]
        node = _get_or_create(
            session,
            KnowledgeNodeModel,
            slug,
            {
                "title": raw.get("title", slug),
                "content": raw.get("summary", ""),
                "node_type": "concept",
                "difficulty": raw.get("difficulty", "foundation"),
                "metadata_json": {
                    "category": raw.get("category", "未分类"),
                    "summary": raw.get("summary", ""),
                    "key_points": raw.get("keyPoints", []),
                    "district_slug": raw.get("districtId", ""),
                },
            },
        )
        node_ids[slug] = node.id
        counts["knowledge_nodes"] += 1

    for raw in data["buildings"]:
        slug = raw["id"]
        district_slug = raw.get("districtId", "core")
        _get_or_create(
            session,
            BuildingModel,
            slug,
            {
                "district_id": district_ids[district_slug],
                "name": raw.get("name", slug),
                "building_type": raw.get("kind", "knowledge-tower"),
                "description": raw.get("description", ""),
                "x": float(raw.get("position", [0, 0])[0]),
                "y": float(raw.get("position", [0, 0])[1]),
                "visual_config": {
                    "kind": raw.get("kind"),
                    "type": raw.get("type"),
                    "rotation_y": raw.get("rotationY", 0),
                    "footprint": raw.get("footprint", {"width": 0, "depth": 0}),
                    "height": raw.get("height", 0),
                    "variant": raw.get("variant", 0),
                    "units": raw.get("units", 0),
                    # M3.3.1 P0-2：knowledge_node_ids 不再双写到 visual_config，
                    # 唯一真源是下方写入的 building_knowledge 关联表。
                    "mastery_status": raw.get("masteryStatus", "not-started"),
                },
            },
        )
        counts["buildings"] += 1
        for order, knowledge_slug in enumerate(raw.get("knowledgeNodeIds", [])):
            building = session.scalar(select(BuildingModel).where(BuildingModel.slug == slug))
            link = session.get(
                BuildingKnowledgeModel, (building.id, node_ids[knowledge_slug])
            )
            if link is None:
                session.add(
                    BuildingKnowledgeModel(
                        building_id=building.id,
                        knowledge_node_id=node_ids[knowledge_slug],
                        order_index=order,
                    )
                )
                session.flush()
            counts["building_knowledge"] += 1

    relations = data.get("relations", [])
    if relations:
        raw_relations = relations
    else:
        # M3.1 的种子无关系字段，使用与 Mock 同源的确定性派生规则。
        from app.repositories.relations import derive_relations
        from app.schemas.knowledge import KnowledgeNodeSchema

        nodes = [
            KnowledgeNodeSchema(
                id=n["id"],
                title=n["title"],
                category=n["category"],
                district_id=n["districtId"],
                summary=n["summary"],
                key_points=n["keyPoints"],
                difficulty=n["difficulty"],
            )
            for n in data["knowledgeNodes"]
        ]
        raw_relations = [r.model_dump() for r in derive_relations(nodes)]

    for r in raw_relations:
        source_slug = r["source_id"]
        target_slug = r["target_id"]
        relation_type = r["relation_type"]
        slug = _relation_id(source_slug, target_slug, relation_type)
        _get_or_create(
            session,
            KnowledgeRelationModel,
            slug,
            {
                "source_node_id": node_ids[source_slug],
                "target_node_id": node_ids[target_slug],
                "relation_type": relation_type,
                "weight": float(r.get("weight", 1.0)),
                "origin": "rule",
            },
        )
        counts["knowledge_relations"] += 1

    # 学习记录：每个节点一条 demo user 的 not-started 占位，不伪造进度。
    for slug, node_id in node_ids.items():
        existing = session.scalar(
            select(LearningRecordModel).where(
                LearningRecordModel.user_id == demo_user.id,
                LearningRecordModel.knowledge_node_id == node_id,
            )
        )
        if existing is None:
            session.add(
                LearningRecordModel(
                    user_id=demo_user.id,
                    knowledge_node_id=node_id,
                    mastery_score=0.0,
                    review_count=0,
                    next_review_at=None,
                    last_reviewed_at=None,
                )
            )
            session.flush()
        counts["learning_records"] += 1

    return dict(counts)


__all__ = ["SEED_PATH", "load_seed", "seed_database"]
