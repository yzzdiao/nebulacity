"""v1 API 聚合路由：九个端点统一挂到 /api/v1 下。"""
from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.endpoints import buildings, cities, districts, health, knowledge

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(cities.router)
router.include_router(districts.router)
router.include_router(buildings.router)
router.include_router(knowledge.router)
