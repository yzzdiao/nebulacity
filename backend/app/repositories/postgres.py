"""PostgreSQL Repository：Mapper 负责 ORM ↔ Pydantic Schema，Repository 负责查询。

核心契约（M3.2）：
- API 层只见 slug（M3.1 的字符串 id），UUID 只活在 Repository / Model 内。
- Repository 只 `flush()`，绝不 commit / rollback —— 事务归 UnitOfWork。
- 不存在则抛 NotFoundError，由 Service 层翻译成 HTTP 404。
"""
from __future__ import annotations

from collections.abc import Iterable
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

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
from app.repositories.base import (
    BuildingRepository,
    CityRepository,
    KnowledgeRepository,
    RelationRepository,
)
from app.schemas import (
    BuildingSpecSchema,
    CitySchema,
    CityStatsSchema,
    DistrictBundleSchema,
    DistrictMetaSchema,
    KnowledgeNodeSchema,
    KnowledgeRelationSchema,
)
from app.services.exceptions import NotFoundError


def _district_meta(m: DistrictModel) -> DistrictMetaSchema:
    return DistrictMetaSchema(
        id=m.slug,
        name=m.name,
        cn_name=m.cn_name,
        center=[m.center_x, m.center_y],
        radius=m.radius,
        accent=m.accent,
        signature=m.signature,
        description=m.description,
    )


def _building(m: BuildingModel, knowledge_node_ids: list[str]) -> BuildingSpecSchema:
    """ORM → API Schema（M3.3.1 P0-2）。

    knowledge_node_ids **只来自 building_knowledge 关联表**，由调用方批量传入；
    visual_config 里历史遗留的同名字段不再参与映射，即便存在也被忽略。
    """
    cfg = m.visual_config
    return BuildingSpecSchema(
        id=m.slug,
        kind=cfg.get("kind", "knowledge-tower"),
        type=cfg.get("type", m.name),
        name=m.name,
        district_id=m.district.slug,
        position=[m.x, m.y],
        rotation_y=cfg.get("rotation_y", 0.0),
        footprint=cfg.get("footprint", {"width": 0, "depth": 0}),
        height=cfg.get("height", 0.0),
        variant=cfg.get("variant", 0),
        units=cfg.get("units", 0),
        description=m.description,
        knowledge_node_ids=list(knowledge_node_ids),
        mastery_status=cfg.get("mastery_status", "not-started"),
    )


def _link_index(session: Session, building_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
    """一次 IN 查询拿到多栋楼的知识节点 ID，按 order_index 排序。

    批量取关联是 P0-2 的关键：既有单一真源，又不引入 N+1（城市 33 栋楼只查 1 次）。
    """
    if not building_ids:
        return {}
    rows = session.execute(
        select(
            BuildingKnowledgeModel.building_id,
            KnowledgeNodeModel.slug,
        )
        .join(
            BuildingKnowledgeModel,
            BuildingKnowledgeModel.knowledge_node_id == KnowledgeNodeModel.id,
        )
        .where(BuildingKnowledgeModel.building_id.in_(building_ids))
        .order_by(BuildingKnowledgeModel.building_id, BuildingKnowledgeModel.order_index)
    ).all()
    result: dict[uuid.UUID, list[str]] = {}
    for building_id, slug in rows:
        result.setdefault(building_id, []).append(slug)
    return result


def _map_buildings(
    session: Session, models: Iterable[BuildingModel]
) -> list[BuildingSpecSchema]:
    items = list(models)
    links = _link_index(session, [m.id for m in items])
    return [_building(m, links.get(m.id, [])) for m in items]


def _node(m: KnowledgeNodeModel) -> KnowledgeNodeSchema:
    meta = m.metadata_json
    return KnowledgeNodeSchema(
        id=m.slug,
        title=m.title,
        category=meta.get("category", "未分类"),
        district_id=meta.get("district_slug", ""),
        summary=meta.get("summary", ""),
        key_points=meta.get("key_points", []),
        difficulty=m.difficulty,
    )


def _relation(m: KnowledgeRelationModel) -> KnowledgeRelationSchema:
    return KnowledgeRelationSchema(
        id=m.slug,
        source_id=m.source_node.slug,
        target_id=m.target_node.slug,
        relation_type=m.relation_type,
        weight=m.weight,
    )


class PgCityRepository(CityRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def _city_or_404(self, city_id: str) -> CityModel:
        city = self.session.scalar(select(CityModel).where(CityModel.slug == city_id))
        if city is None:
            raise NotFoundError("city", city_id)
        return city

    def list_cities(self) -> list[CitySchema]:
        cities = self.session.scalars(select(CityModel).order_by(CityModel.slug)).all()
        return [self._to_schema(c) for c in cities]

    def get_city(self, city_id: str) -> CitySchema:
        return self._to_schema(self._city_or_404(city_id))

    def _to_schema(self, city: CityModel) -> CitySchema:
        districts = self.session.scalars(
            select(DistrictModel)
            .where(DistrictModel.city_id == city.id, DistrictModel.is_demo_core.is_(False))
            .order_by(DistrictModel.order_index)
        ).all()
        bundles: list[DistrictBundleSchema] = []
        for d in districts:
            buildings = self.session.scalars(
                select(BuildingModel)
                .where(BuildingModel.district_id == d.id)
                .options(selectinload(BuildingModel.district))
                .order_by(BuildingModel.slug)
            ).all()
            bundles.append(
                DistrictBundleSchema(
                    id=d.slug, meta=_district_meta(d), buildings=_map_buildings(self.session, buildings)
                )
            )
        count = len(
            self.session.scalars(
                select(BuildingModel.id)
                .join(DistrictModel, DistrictModel.id == BuildingModel.district_id)
                .where(DistrictModel.city_id == city.id)
            ).all()
        )
        return CitySchema(
            id=city.slug,
            name=city.name,
            description=city.description,
            stats=CityStatsSchema(
                building_count=count,
                district_count=len(bundles),
                # seed 的 config 直接来自 seed JSON 的 stats（camelCase），兼容 snake_case
                total_units=int(city.config.get("totalUnits", city.config.get("total_units", 0))),
            ),
            districts=bundles,
        )

    def get_district(self, district_id: str) -> DistrictBundleSchema | None:
        # M3.1B 契约：core 是 seed 用的演示区，不作为可探索城区暴露 → 404。
        if district_id == "core":
            return None
        district = self.session.scalar(
            select(DistrictModel)
            .where(DistrictModel.slug == district_id)
            .options(selectinload(DistrictModel.city))
        )
        if district is None:
            return None
        buildings = self.session.scalars(
            select(BuildingModel)
            .where(BuildingModel.district_id == district.id)
            .options(selectinload(BuildingModel.district))
            .order_by(BuildingModel.slug)
        ).all()
        return DistrictBundleSchema(
            id=district.slug,
            meta=_district_meta(district),
            buildings=_map_buildings(self.session, buildings),
        )

    def get_district_meta(self, district_id: str) -> DistrictMetaSchema | None:
        if district_id == "core":
            return None
        district = self.session.scalar(select(DistrictModel).where(DistrictModel.slug == district_id))
        return _district_meta(district) if district is not None else None


class PgBuildingRepository(BuildingRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def _one(self, building_id: str) -> BuildingModel:
        m = self.session.scalar(
            select(BuildingModel)
            .where(BuildingModel.slug == building_id)
            .options(selectinload(BuildingModel.district))
        )
        if m is None:
            raise NotFoundError("building", building_id)
        return m

    def get_building(self, building_id: str) -> BuildingSpecSchema:
        m = self._one(building_id)
        return _building(m, self.get_knowledge_node_ids(building_id))

    def list_buildings(
        self, district_id: str | None = None, city_id: str | None = None
    ) -> list[BuildingSpecSchema]:
        stmt = select(BuildingModel).options(selectinload(BuildingModel.district))
        if district_id is not None or city_id is not None:
            stmt = stmt.join(DistrictModel, DistrictModel.id == BuildingModel.district_id)
        if district_id is not None:
            stmt = stmt.where(DistrictModel.slug == district_id)
        if city_id is not None:
            stmt = stmt.join(CityModel, CityModel.id == DistrictModel.city_id).where(
                CityModel.slug == city_id
            )
        rows = self.session.scalars(stmt.order_by(BuildingModel.slug)).all()
        return _map_buildings(self.session, rows)

    def get_knowledge_node_ids(self, building_id: str) -> list[str]:
        """关联表唯一真源：按 order_index 返回知识节点 slug。"""
        m = self._one(building_id)
        return _link_index(self.session, [m.id]).get(m.id, [])


class PgKnowledgeRepository(KnowledgeRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def _one(self, knowledge_id: str) -> KnowledgeNodeModel:
        m = self.session.scalar(select(KnowledgeNodeModel).where(KnowledgeNodeModel.slug == knowledge_id))
        if m is None:
            raise NotFoundError("knowledge node", knowledge_id)
        return m

    def get_knowledge(self, knowledge_id: str) -> KnowledgeNodeSchema:
        return _node(self._one(knowledge_id))

    def list_knowledge(
        self, district_id: str | None = None, city_id: str | None = None
    ) -> list[KnowledgeNodeSchema]:
        stmt = select(KnowledgeNodeModel)
        node_district = KnowledgeNodeModel.metadata_json["district_slug"].astext
        if district_id is not None:
            stmt = stmt.where(node_district == district_id)
        if city_id is not None:
            # 城市隔离：只留 district_slug 属于该城市的节点。
            city_district_slugs = select(DistrictModel.slug).join(
                CityModel, CityModel.id == DistrictModel.city_id
            ).where(CityModel.slug == city_id)
            stmt = stmt.where(node_district.in_(city_district_slugs))
        rows = self.session.scalars(stmt.order_by(KnowledgeNodeModel.slug)).all()
        return [_node(m) for m in rows]

    def list_knowledge_by_ids(self, ids: list[str]) -> list[KnowledgeNodeSchema]:
        """单条 IN 查询替代逐 id 查询（M3.3 N+1 修复）。"""
        if not ids:
            return []
        rows = self.session.scalars(
            select(KnowledgeNodeModel).where(KnowledgeNodeModel.slug.in_(ids))
        ).all()
        by_id = {m.slug: _node(m) for m in rows}
        return [by_id[i] for i in ids if i in by_id]


class PgRelationRepository(RelationRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def _stmt(self):
        return select(KnowledgeRelationModel).options(
            selectinload(KnowledgeRelationModel.source_node),
            selectinload(KnowledgeRelationModel.target_node),
        )

    def get_relation(self, relation_id: str) -> KnowledgeRelationSchema:
        m = self.session.scalar(
            self._stmt().where(KnowledgeRelationModel.slug == relation_id)
        )
        if m is None:
            raise NotFoundError("relation", relation_id)
        return _relation(m)

    def list_relations(
        self, knowledge_id: str | None = None, city_id: str | None = None
    ) -> list[KnowledgeRelationSchema]:
        stmt = self._stmt()
        if knowledge_id is not None:
            node = self.session.scalar(
                select(KnowledgeNodeModel).where(KnowledgeNodeModel.slug == knowledge_id)
            )
            if node is None:
                raise NotFoundError("knowledge node", knowledge_id)
            stmt = stmt.where(
                (KnowledgeRelationModel.source_node_id == node.id)
                | (KnowledgeRelationModel.target_node_id == node.id)
            )
        if city_id is not None:
            # 城市隔离：边的两端必须都属于该城市的城区。
            city_district_slugs = select(DistrictModel.slug).join(
                CityModel, CityModel.id == DistrictModel.city_id
            ).where(CityModel.slug == city_id)
            source_in_city = select(KnowledgeNodeModel.id).where(
                KnowledgeNodeModel.metadata_json["district_slug"].astext.in_(city_district_slugs)
            )
            stmt = stmt.where(KnowledgeRelationModel.source_node_id.in_(source_in_city))
        rows = self.session.scalars(stmt.order_by(KnowledgeRelationModel.slug)).all()
        return [_relation(m) for m in rows]


__all__ = [
    "PgBuildingRepository",
    "PgCityRepository",
    "PgKnowledgeRepository",
    "PgRelationRepository",
]
