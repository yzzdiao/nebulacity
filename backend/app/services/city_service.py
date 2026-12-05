"""城市业务层：校验城市 / 城区标识并整合数据，不写任何 SQL。"""
from __future__ import annotations

from app.repositories.base import CityRepository
from app.schemas.city import CitySchema, DistrictBundleSchema, DistrictMetaSchema
from app.services.exceptions import NotFoundError


class CityService:
    """城市查询逻辑；未来更换 Repository 实现时本类保持不变。"""

    def __init__(self, repository: CityRepository) -> None:
        self._repository = repository

    def list_cities(self) -> list[CitySchema]:
        return self._repository.list_cities()

    def get_city(self, city_id: str) -> CitySchema:
        city = self._repository.get_city(city_id)
        if city is None:
            raise NotFoundError("city", city_id)
        return city

    def get_district(self, district_id: str) -> DistrictBundleSchema:
        district = self._repository.get_district(district_id)
        if district is None:
            raise NotFoundError("district", district_id)
        return district

    def get_district_meta(self, district_id: str) -> DistrictMetaSchema:
        meta = self._repository.get_district_meta(district_id)
        if meta is None:
            raise NotFoundError("district", district_id)
        return meta
