"""建筑业务层：建筑详情与列表查询，不含 SQL 与 HTTP 细节。"""
from __future__ import annotations

from app.repositories.base import BuildingRepository
from app.schemas.building import BuildingSpecSchema
from app.services.exceptions import NotFoundError


class BuildingService:
    def __init__(self, repository: BuildingRepository) -> None:
        self._repository = repository

    def get_building(self, building_id: str) -> BuildingSpecSchema:
        building = self._repository.get_building(building_id)
        if building is None:
            raise NotFoundError("building", building_id)
        return building

    def list_buildings(self, district_id: str | None = None) -> list[BuildingSpecSchema]:
        return self._repository.list_buildings(district_id)
