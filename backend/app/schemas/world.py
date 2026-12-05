"""World Schema：GET /cities/{id}/world 的返回契约。

World = 城市元信息 + 全部建筑 + 全部知识节点 + 派生关系。
这是"一次调用拿齐整个可探索世界"的聚合视图，供前端首屏或离线缓存使用；
前端当前场景数据仍来自本地 seed，本 Schema 为后续联调预设。
"""
from __future__ import annotations

from app.schemas._base import CamelModel
from app.schemas.building import BuildingSpecSchema
from app.schemas.city import CityStatsSchema
from app.schemas.knowledge import KnowledgeNodeSchema
from app.schemas.relation import KnowledgeRelationSchema


class WorldDataSchema(CamelModel):
    city_id: str
    name: str
    description: str
    stats: CityStatsSchema
    buildings: list[BuildingSpecSchema]
    knowledge_nodes: list[KnowledgeNodeSchema]
    relations: list[KnowledgeRelationSchema]
