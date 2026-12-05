"""建筑 Schema：对应前端 types/city.ts 的 BuildingSpec。

字段逐一对齐：
id / kind / type / name / districtId / position / rotationY / footprint /
height / variant / units / description / knowledgeNodeIds / masteryStatus。
"""
from __future__ import annotations

from typing import Literal

from app.schemas._base import CamelModel
from app.schemas.knowledge import DistrictScope

BuildingKind = Literal[
    "knowledge-tower",
    "research-building",
    "data-center",
    "residential-tower",
    "energy-core",
]
MasteryStatus = Literal["not-started", "learning", "mastered"]


class FootprintSchema(CamelModel):
    width: int
    depth: int


class BuildingSpecSchema(CamelModel):
    id: str
    kind: BuildingKind
    type: str
    name: str
    district_id: DistrictScope
    position: tuple[float, float]
    rotation_y: float
    footprint: FootprintSchema
    height: int
    variant: int
    units: int
    description: str
    knowledge_node_ids: list[str]
    mastery_status: MasteryStatus
