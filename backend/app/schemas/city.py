"""城市 / 城区 Schema：对应前端 DistrictMeta、DistrictBundle、CityStats。

API 契约刻意不把 ORM Model 当响应返回；每个端点都有显式 Response Schema。
"""
from __future__ import annotations

from typing import Literal

from app.schemas._base import CamelModel
from app.schemas.building import BuildingKind, BuildingSpecSchema
from app.schemas.knowledge import DistrictId


class DistrictMetaSchema(CamelModel):
    id: DistrictId
    name: str
    cn_name: str
    center: tuple[float, float]
    radius: float
    accent: str
    signature: BuildingKind
    description: str


class DistrictBundleSchema(CamelModel):
    id: DistrictId
    meta: DistrictMetaSchema
    buildings: list[BuildingSpecSchema]


class CityStatsSchema(CamelModel):
    building_count: int
    district_count: int
    total_units: int


class CitySchema(CamelModel):
    """GET /cities 与 /cities/{id} 共用的城市资源 Schema。"""

    id: str
    name: str
    description: str
    stats: CityStatsSchema
    districts: list[DistrictBundleSchema]


class HealthSchema(CamelModel):
    status: Literal["ok"]
    app_name: str
    version: str
    environment: str
