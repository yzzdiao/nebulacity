# MAP_COORDINATE_SYSTEM.md — Blender / glTF / Three.js 统一坐标规范

> 生成时间：2026-12-16 · 所有数值为工程约定或 ESTIMATED，不是官方测量。

## 1. 三套坐标关系

| 环节 | 坐标系 | 约定 |
|---|---|---|
| 规划蓝图 | 2D (bx, bz) ∈ [0,1024] | 西南角 (0,0)，东北角 (1024,1024) |
| Three.js 世界 | XZ 水平 / Y 向上 | `x = bx - 512`，`z = bz - 512`，`y = groundHeight` |
| Blender | Z-up，1 BU = 1 m | 建模时用 (x, y, z)_blender = (x_world, -z_world, y_world) |
| glTF / GLB | Y-up（右手系） | `export_yup=True` 自动转换；导入 Three.js 后与世界坐标一致 |

**换算速查**：蓝图 → 世界 = 减 512；世界 → 蓝图 = 加 512。

例：蓝方基地蓝图 (128,128) → 世界 (-384,-384)；Blender 建模位置 (-384, +384, 0)。

## 2. 高度规范

| 项 | 值 | 性质 |
|---|---|---|
| Y 范围 | [-24, +40] | ESTIMATED |
| 河道水面 | -20 | ESTIMATED |
| 河道底 | -24 | ESTIMATED |
| 路面 | 0 | 工程基准 |
| 中路桥面 | +8 | ESTIMATED |
| 基地台地 | +6 | ESTIMATED |
| 墙体顶 | +6 ~ +12 | ESTIMATED |

`groundHeight(x,z)` 是唯一高度来源；GLB 内的对象**不写死 Y**，由运行时采样高度场放置（对应 `groundHeight` 语义，不能用旧 `position.y`）。

## 3. 旋转与朝向

| 项 | 约定 |
|---|---|
| 北 | +Z（世界），Blender 中 -Y |
| 东 | +X（世界与 Blender 一致） |
| 建筑正面 | 模型局部 +Z（glTF 前向） |
| 旋转 | 绕 Y 轴，弧度；蓝图朝北 = 0 |
| 缩放 | 1 BU = 1 世界单位，GLB 导出不额外缩放 |

## 4. 资产锚点与命名

- 锚点：bottom-center（底面中心），与 `AssetDescriptor.anchor` 契约一致。
- 命名：资产 ID 全小写点分（匹配 `scene.test.ts` 的 `^[a-z0-9]+(\.[a-z0-9]+)+$`）。
- 三角面预算、材质槽 ≤3（核心 ≤4）见 `ASSET_PRODUCTION_GUIDE.md`。

## 5. 确定性要求

- 固定随机种子；相同蓝图必须生成相同世界。
- 不把 Three.js UUID 当业务 ID；业务 ID 用稳定语义键（sceneObjectId / entityId）。
- 地图替换不得改变知识节点 ID 与学习进度（见 `M5_8_1_ARCHITECTURE_COMPATIBILITY.md`）。

## 6. 边界

当前所有坐标无官方量化依据，全部 ESTIMATED。验收只验内部一致性与可复现性，不宣称与真实峡谷坐标一致。
