"""v1 API 聚合路由。

分组：世界数据（M3.2/M3.3，9 端点）+ AI Playground（M4.1）+ 知识计划（M4.2）+
获取引擎（M4.3）+ 知识图谱（M4.4/M4.5）+ 世界生成（M5.1）+ 世界规划（M5.2）+
程序化布局（M5.3）+ 学习闭环（M5.5）+ 世界演化（M5.6）。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.endpoints import (
    acquisition,
    ai,
    buildings,
    cities,
    districts,
    evolution,
    health,
    knowledge,
    knowledge_graph,
    knowledge_plans,
    layout,
    learning,
    world_planning,
    worlds,
)

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(cities.router)
router.include_router(districts.router)
router.include_router(buildings.router)
router.include_router(knowledge.router)
# M4.1：AI Playground。内部自带 require_playground_enabled 依赖，生产 404。
router.include_router(ai.router)
# M4.2：知识计划生成与草稿生命周期。owner 走 X-Plan-Owner 头（无认证时的隔离占位）。
router.include_router(knowledge_plans.router)
# M4.3：知识获取与证据引擎。沿用 X-Plan-Owner 隔离占位。
router.include_router(acquisition.router)
router.include_router(acquisition.sources_router)
# M4.4：知识图谱草稿/审核/版本。全链路 owner 走 X-Plan-Owner 隔离占位。
router.include_router(knowledge_graph.router)
# M5.1：世界蓝图生成（只读知识层，产出空间设计图，不含 Three.js）。
router.include_router(worlds.router)
# M5.2：世界规划（AI 语义建议 + Python 结构性归并，确认后落成 M5.1 蓝图）。
router.include_router(world_planning.router)
# M5.3：程序化布局（确定性几何 + 碰撞 + 路径 + 质量报告，不写知识层/不渲染）。
router.include_router(layout.router)
# M5.5：学习闭环（空间→记忆线索→提问→评分→掌握度→复习）。只读 M5.1/M5.2/M5.3。
router.include_router(learning.router)
# M5.6：世界演化（知识/学习变化→检测→规划→校验→增量执行→历史→回滚）。
router.include_router(evolution.router)
