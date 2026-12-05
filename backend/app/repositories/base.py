"""Repository 抽象层：只暴露数据访问意图，不含任何 SQL 或 HTTP 细节。

未来切换 PostgreSQL 实现时，新增一个实现同一接口的类并在
app/api/v1/deps.py 里替换依赖注入即可，Service / Router 无需改动。
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.schemas.building import BuildingSpecSchema
from app.schemas.city import CitySchema, DistrictBundleSchema, DistrictMetaSchema
from app.schemas.knowledge import KnowledgeNodeSchema
from app.schemas.relation import KnowledgeRelationSchema


class CityRepository(ABC):
    """城市资源读取接口。"""

    @abstractmethod
    def get_city(self, city_id: str) -> CitySchema | None:
        """按城市 ID 取完整城市；不存在返回 None。"""

    @abstractmethod
    def list_cities(self) -> list[CitySchema]:
        """列出所有城市。"""

    @abstractmethod
    def get_district(self, district_id: str) -> DistrictBundleSchema | None:
        """按城区 ID 取城区（含建筑）；不存在返回 None。"""

    @abstractmethod
    def get_district_meta(self, district_id: str) -> DistrictMetaSchema | None:
        """按城区 ID 取城区元数据；不存在返回 None。"""


class BuildingRepository(ABC):
    """建筑资源读取接口。"""

    @abstractmethod
    def get_building(self, building_id: str) -> BuildingSpecSchema | None:
        """按建筑 ID 取详情；不存在返回 None。"""

    @abstractmethod
    def list_buildings(
        self, district_id: str | None = None, city_id: str | None = None
    ) -> list[BuildingSpecSchema]:
        """列出建筑，可按城区 / 城市过滤（city_id 用于 World 城市隔离）。"""

    @abstractmethod
    def get_knowledge_node_ids(self, building_id: str) -> list[str]:
        """建筑关联的知识节点 ID（M3.3.1 P0-2 唯一真源）。

        PostgreSQL 读 building_knowledge 关联表；Mock 读种子里的关联索引。
        必须按 order_index / 声明顺序返回，且建筑详情与知识端点共用此口径。
        """


class KnowledgeRepository(ABC):
    """知识节点读取接口。"""

    @abstractmethod
    def get_knowledge(self, knowledge_id: str) -> KnowledgeNodeSchema | None:
        """按知识 ID 取详情；不存在返回 None。"""

    @abstractmethod
    def list_knowledge(
        self, district_id: str | None = None, city_id: str | None = None
    ) -> list[KnowledgeNodeSchema]:
        """列出知识节点，可按城区 / 城市过滤。"""

    def list_knowledge_by_ids(self, ids: list[str]) -> list[KnowledgeNodeSchema]:
        """批量按 id 取节点（M3.3 消除 N+1）。

        默认实现退化为一次全表读 + 内存过滤，保证任意 Repository 实现可用；
        PostgreSQL 实现覆写为单条 IN 查询。返回顺序与入参 ids 一致，缺失 id 跳过。
        """
        wanted = set(ids)
        by_id = {node.id: node for node in self.list_knowledge() if node.id in wanted}
        return [by_id[i] for i in ids if i in by_id]


class RelationRepository(ABC):
    """知识关系读取接口：为 Knowledge Graph 预留，M3.1B 由派生规则实现。"""

    @abstractmethod
    def get_relation(self, relation_id: str) -> KnowledgeRelationSchema | None:
        """按关系 ID 取单条边；不存在返回 None。"""

    @abstractmethod
    def list_relations(
        self, knowledge_id: str | None = None, city_id: str | None = None
    ) -> list[KnowledgeRelationSchema]:
        """列出关系；给定 knowledge_id 时只返回以它为一端的边，city_id 用于城市隔离。"""
