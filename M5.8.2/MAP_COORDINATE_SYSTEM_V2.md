# MAP_COORDINATE_SYSTEM_V2.md — 统一坐标规范（V2 白模落地版）

> 任务书：M5.8.2.md §5.3。基于 `MAP_COORDINATE_SYSTEM.md`（V1）复用升级，契约不变。
> V2 新增：Blender 建模脚本坐标转换函数、GLB 导出检查项。

## 1. 三套坐标关系（契约不变，沿用 V1）

| 环节 | 坐标系 | 约定 |
|---|---|---|
| 蓝图 | 2D (bx,bz) ∈ [0,1024] | 西南 (0,0)，东北 (1024,1024) |
| Three.js 世界 | XZ 水平 / Y 向上 | `x = bx - 512`，`z = bz - 512`，`y = groundHeight(x,z)` |
| Blender | Z-up，1 BU = 1 m | `blender_pos = (x_world, -z_world, y_world)` |
| glTF / GLB | Y-up 右手系 | `export_yup=True` 自动转换，导入 Three.js 与世界坐标一致 |

换算速查：蓝图 → 世界 = 减 512；世界 → 蓝图 = 加 512。

例：蓝方基地蓝图 (128,128) → 世界 (-384,-384) → Blender (-384, +384, 0)。

## 2. 高度规范（全部 ESTIMATED，参数在 REGISTRY）

| 项 | 值 | 来源 |
|---|---|---|
| Y 范围 | [-24,+40] | COORD_SYSTEM V1 |
| 河道水面 | -20 | 同上 |
| 河床 | -24 | 同上 |
| 路面 | 0（工程基准） | 同上 |
| 中路桥面 | +8 | 同上 |
| 基地台地 | +6 | 同上 |
| 墙体顶 | +6 ~ +12 | 同上 |
| 坑底（龙/男爵） | -12 | SPATIAL_BLUEPRINT |

`groundHeight(x,z)` 是唯一高度来源；GLB 内对象不写死 Y，由运行时采样高度场放置。

## 3. Blender 建模脚本的坐标转换（V2 新增）

白模脚本（`assets/blender/m5_8_2_blockout.py`）统一使用：

```python
WORLD_HALF = 512.0
def blueprint_to_world(bx, bz):
    return (bx - WORLD_HALF, bz - WORLD_HALF)       # (x_world, z_world)
def world_to_blender(x, z, y=0.0):
    return (x, -z, y)                                # Blender Z-up
def place(bx, bz, y_world):
    x, z = blueprint_to_world(bx, bz)
    return world_to_blender(x, z, y_world)
```

所有白模对象位置经 `place()` 计算，禁止脚本内散落魔法坐标。

## 4. 朝向与缩放

- 北 = +Z（世界），Blender 中 -Y；东 = +X（世界与 Blender 一致）。
- **截图方位注意**：Three.js 默认俯视相机屏幕向上为 -Z（南），因此世界西南 (-384,-384) 的蓝方基地在俯视截图中显示在左上角，世界东北的红方在右下角；文档中的「西南/东北」一律指世界坐标方位。
- 建筑正面 = 模型局部 +Z（glTF 前向）；旋转绕 Y 轴，弧度，朝北 = 0。
- 缩放：1 BU = 1 世界单位，GLB 导出不额外缩放（`export_yup=True`）。

## 5. GLB 导出检查项（V2 新增）

导出后必须核验：
1. magic = `glTF`（文件头 4 字节）。
2. 导入 Three.js 后坐标与世界系一致（不出现 Y/Z 翻转、镜像）。
3. 材质槽保留（白模 ≥6 种中性材质）。
4. 对象命名完整（`SR_{REGION}_{OBJECT}_{INDEX}`）。
5. 单位不缩放（1 BU = 1 世界单位）。

## 6. 确定性与边界

- 固定随机种子 `SRNG_SEED`；相同参数生成相同白模。
- 业务 ID 用稳定语义键，不用 Three.js UUID。
- 地图替换不改知识节点 ID 与学习进度。
- 所有坐标无官方量化依据，全部 ESTIMATED；验收只验内部一致性与可复现性。
