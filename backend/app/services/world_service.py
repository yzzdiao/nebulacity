"""世界聚合业务层：把城市、建筑、知识、关系拼成「一次拿齐」的视图。

为什么单独一层而不是塞进 CityService：CityService 只依赖 CityRepository，
而 world 视图需要四个数据源。把聚合职责独立出来，才能保持每个 Service 的
依赖单一——换 Repository 实现时只改装配处，聚合逻辑不动。
"""
from __future__ import annotations

from app.repositories.base import (
    BuildingRepository,
    CityRepository,
    KnowledgeRepository,
    RelationRepository,
)
from app.schemas.building import BuildingSpecSchema as BuildingSchema
from app.schemas.knowledge import KnowledgeNodeSchema
from app.schemas.world import WorldDataSchema
from app.services.exceptions import NotFoundError
from app.services.knowledge_service import KnowledgeService


class WorldService:
    """聚合读模型：只做编排与校验，不持有任何 SQL。"""

    def __init__(
        self,
        city_repository: CityRepository,
        building_repository: BuildingRepository,
        knowledge_service: KnowledgeService,
        relation_repository: RelationRepository,
    ) -> None:
        self._cities = city_repository
        self._buildings = building_repository
        self._knowledge = knowledge_service
        self._relations = relation_repository

    def get_world(self, city_id: str) -> WorldDataSchema:
        """整个可探索世界的快照；城市不存在时抛 NotFoundError。"""
        city = self._cities.get_city(city_id)
        if city is None:
            raise NotFoundError("city", city_id)
        return WorldDataSchema(
            city_id=city.id,
            name=city.name,
            description=city.description,
            stats=city.stats,
            buildings=list(self._buildings.list_buildings(city_id=city_id)),
            knowledge_nodes=list(self._knowledge.list_knowledge(city_id=city_id)),
            relations=list(self._relations.list_relations(city_id=city_id)),
        )

    def get_building_knowledge(self, building_id: str) -> list[KnowledgeNodeSchema]:
        """某栋建筑承载的知识节点，按建筑声明顺序返回，保持语义分组。

        M3.3：原来逐 id 调 get_knowledge() 是 N+1（一栋核心塔 8~16 个节点 = 8~16 次查询），
        改为一次性 IN 批量查询，返回顺序仍与 building.knowledge_node_ids 一致。
        """
        building = self._buildings.get_building(building_id)
        if building is None:
            raise NotFoundError("building", building_id)
        # M3.3.1 P0-2：与建筑详情走同一口径（关联表 / 种子关联索引），
        # 保证「详情里的 knowledgeNodeIds」与「知识端点返回的节点」永远一致。
        ids = self._buildings.get_knowledge_node_ids(building_id)
        return self._knowledge.list_knowledge_by_ids(ids)

    def list_buildings(self, district_id: str | None = None) -> list[BuildingSchema]:
        return list(self._buildings.list_buildings(district_id))
