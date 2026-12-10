"""M5.3 Procedural Layout Engine —— 把 M5.2 规划意图转成确定性空间布局。

分层边界（与 `world` / `world_planning` 一致）：
1. **只吃契约**：输入是 M5.1 `WorldBlueprint` / M5.2 `PlanningDraftContent` / `AlgorithmConfig`，
   只读不改；不 import `knowledge_graph` 具体实现，不写知识层。
2. **独立于 Three.js**：输出是坐标 + 尺寸 + 路由数据，无 Mesh / Vector3 / 材质。
3. **语义 ≠ 物理**：`SpatialConnection` 是知识语义关系，`PhysicalRoute` 是道路几何，
   两者通过 `sourceRelationId` 追溯，绝不把知识关系直接画成直线。
4. **确定性**：坐标全部由 `uniform(*parts)`（sha256 派生）+ seed 得出；稳定 ID 不含
   序号 / 时间 / 坐标；同输入同算法版本必须逐字节一致。

模块落位：
- `coordinates` 坐标契约　`district_layout` 城区　`building_placement` 建筑
- `collision` 碰撞　`roads` 路由　`optimizer` 质量　`determinism` 复现
- `incremental` 增量　`validator` 校验　`engine` 编排　`service` 门面
- `store` / `pg_store` / `repository` 持久化
"""
from __future__ import annotations

from app.layout.schemas import (
    ALGORITHM_VERSION,
    LAYOUT_SCHEMA_VERSION,
    AlgorithmConfig,
    SpatialLayoutResult,
)

__all__ = [
    "ALGORITHM_VERSION",
    "LAYOUT_SCHEMA_VERSION",
    "AlgorithmConfig",
    "SpatialLayoutResult",
]
