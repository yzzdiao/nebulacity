"""只读 Mock Repository：从前端导出的 JSON 种子构建强类型对象。

这不是「再造一套数据定义」：
- 数据内容来自 backend/app/data/nebula_seed.json；
- 该 JSON 由 backend/scripts/export_seed.mjs 从前端 TypeScript 导出；
- 后端只做校验和索引，不手写任何建筑 / 知识节点常量。

因此本实现可在未来整类替换为 PostgresRepository，而不影响上层。
"""
from __future__ import annotations

import json
from pathlib import Path

from app.core.config import BACKEND_DIR
from app.repositories.base import (
    BuildingRepository,
    CityRepository,
    KnowledgeRepository,
    RelationRepository,
)
from app.repositories.relations import derive_relations
from app.schemas.building import BuildingSpecSchema
from app.schemas.city import (
    CitySchema,
    CityStatsSchema,
    DistrictBundleSchema,
    DistrictMetaSchema,
)
from app.schemas.knowledge import KnowledgeNodeSchema
from app.schemas.relation import KnowledgeRelationSchema

SEED_PATH = BACKEND_DIR / "app" / "data" / "nebula_seed.json"


def load_seed(path: Path = SEED_PATH) -> dict[str, object]:
    """读取种子文件；显式 UTF-8，避免 Windows 默认编码破坏中文。"""
    with path.open("r", encoding="utf-8") as fp:
        return json.load(fp)  # type: ignore[no-any-return]


class _MockStore:
    """共享的只读内存索引，由三个 Repository 复用。"""

    def __init__(self, seed: dict[str, object] | None = None) -> None:
        data = seed if seed is not None else load_seed()
        self.districts: dict[str, DistrictBundleSchema] = {
            str(item["id"]): DistrictBundleSchema.model_validate(item)
            for item in data["cityDistricts"]  # type: ignore[union-attr]
        }
        self.district_metas: dict[str, DistrictMetaSchema] = {
            key: bundle.meta for key, bundle in self.districts.items()
        }
        self.buildings: dict[str, BuildingSpecSchema] = {
            str(item["id"]): BuildingSpecSchema.model_validate(item)
            for item in data["buildings"]  # type: ignore[union-attr]
        }
        self.knowledge: dict[str, KnowledgeNodeSchema] = {
            str(item["id"]): KnowledgeNodeSchema.model_validate(item)
            for item in data["knowledgeNodes"]  # type: ignore[union-attr]
        }
        self.stats = CityStatsSchema.model_validate(data["stats"])
        # 关系不是种子里的手写数据，而是从节点确定性派生；只算一次，三个
        # Repository 共享同一份结果，避免每次请求重复推导。
        self.relations: dict[str, KnowledgeRelationSchema] = {
            relation.id: relation
            for relation in derive_relations(list(self.knowledge.values()))
        }

    def city(self) -> CitySchema:
        """当前 Mock 只有一个城市 'nebulacity'，按 cityId 校验在 Service 完成。"""
        return CitySchema(
            id="nebulacity",
            name="NEBULA CITY",
            description="以知识宫殿为原型的三维城市：建筑承载知识点，城区承载知识领域。",
            stats=self.stats,
            districts=list(self.districts.values()),
        )


class MockCityRepository(CityRepository):
    """城市 Repository 的 Mock 实现（可独立测试）。"""

    def __init__(self, store: _MockStore | None = None) -> None:
        self._store = store or _MockStore()

    def get_city(self, city_id: str) -> CitySchema | None:
        city = self._store.city()
        return city if city.id == city_id else None

    def list_cities(self) -> list[CitySchema]:
        return [self._store.city()]

    def get_district(self, district_id: str) -> DistrictBundleSchema | None:
        return self._store.districts.get(district_id)

    def get_district_meta(self, district_id: str) -> DistrictMetaSchema | None:
        return self._store.district_metas.get(district_id)


class MockBuildingRepository(BuildingRepository):
    """建筑 Repository 的 Mock 实现（可独立测试）。"""

    def __init__(self, store: _MockStore | None = None) -> None:
        self._store = store or _MockStore()

    def get_building(self, building_id: str) -> BuildingSpecSchema | None:
        return self._store.buildings.get(building_id)

    def list_buildings(
        self, district_id: str | None = None, city_id: str | None = None
    ) -> list[BuildingSpecSchema]:
        items = self._store.buildings.values()
        if district_id is not None:
            items = [item for item in items if item.district_id == district_id]
        # Mock 只有一个城市 nebulacity；city_id 不匹配时返回空，与 PG 隔离语义一致。
        if city_id is not None and city_id != "nebulacity":
            return []
        return list(items)

    def get_knowledge_node_ids(self, building_id: str) -> list[str]:
        """Mock 侧关联读取：种子里 building 的 knowledgeNodeIds 即声明顺序。

        与 PG 侧 building_knowledge 表语义对齐；Mock 不可写，返回种子副本即可。
        """
        item = self._store.buildings.get(building_id)
        return list(item.knowledge_node_ids) if item is not None else []


class MockKnowledgeRepository(KnowledgeRepository):
    """知识节点 Repository 的 Mock 实现（可独立测试）。"""

    def __init__(self, store: _MockStore | None = None) -> None:
        self._store = store or _MockStore()

    def get_knowledge(self, knowledge_id: str) -> KnowledgeNodeSchema | None:
        return self._store.knowledge.get(knowledge_id)

    def list_knowledge(
        self, district_id: str | None = None, city_id: str | None = None
    ) -> list[KnowledgeNodeSchema]:
        items = self._store.knowledge.values()
        if district_id is not None:
            items = [item for item in items if item.district_id == district_id]
        if city_id is not None and city_id != "nebulacity":
            return []
        return list(items)


def build_mock_repositories() -> tuple[
    MockCityRepository, MockBuildingRepository, MockKnowledgeRepository
]:
    """一次性构建共享 store，注入三个 Repository。"""
    store = _MockStore()
    return (
        MockCityRepository(store),
        MockBuildingRepository(store),
        MockKnowledgeRepository(store),
    )


class MockRelationRepository(RelationRepository):
    """知识关系的 Mock 实现：读取 store 里预先派生的边集合。"""

    def __init__(self, store: _MockStore | None = None) -> None:
        self._store = store or _MockStore()

    def get_relation(self, relation_id: str) -> KnowledgeRelationSchema | None:
        return self._store.relations.get(relation_id)

    def list_relations(
        self, knowledge_id: str | None = None, city_id: str | None = None
    ) -> list[KnowledgeRelationSchema]:
        if city_id is not None and city_id != "nebulacity":
            return []
        items = self._store.relations.values()
        if knowledge_id is None:
            return list(items)
        return [
            item
            for item in items
            if item.source_id == knowledge_id or item.target_id == knowledge_id
        ]


FullRepositories = tuple[
    MockCityRepository,
    MockBuildingRepository,
    MockKnowledgeRepository,
    MockRelationRepository,
]


def build_mock_repositories_full() -> FullRepositories:
    """四个 Repository 共享同一 store：关系与节点必须来自同一份种子。"""
    store = _MockStore()
    return (
        MockCityRepository(store),
        MockBuildingRepository(store),
        MockKnowledgeRepository(store),
        MockRelationRepository(store),
    )
