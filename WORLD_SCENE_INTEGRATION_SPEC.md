# WORLD_SCENE_INTEGRATION_SPEC.md — SummonersRiftWorld 独立场景接入规格

> 生成时间：2026-12-16 · 阶段：M5.8.1.2 任务 E（规格设计，零业务改动）

## 1. 模块边界

`SummonersRiftWorld` 是**独立场景模块**，供 M5.8.2 实现。它不修改 `AssembledCity` 内部逻辑，不把地图知识塞进后端领域模型。

| 子模块 | 职责 | 输入 | 输出 |
|---|---|---|---|
| `assets/` | GLB / 材质 / 资产清单 | `manifests/asset-inventory.json` | `AssetDescriptor[]` |
| `layout/` | 地形/区域/三路/河道布局 | `MAP_SPATIAL_BLUEPRINT.json` | 场景对象几何 |
| `mapping/` | node_ref ↔ 地图锚点 | 独立映射 JSON | `Map<node_ref, anchor>` |
| `interaction/` | 拾取 / 选中 / 聚焦 / 五态视觉 | `ScenePick` / learning 状态 | 交互事件 |

## 2. 数据契约

### 2.1 资产

- 真实资产：`AssetDescriptor.uri` 为同源相对路径（如 `/assets/worlds/summoners-rift/chunks/chunk-xxx.glb`），manifestVersion 独立版本。
- 程序化资产：`uri=null`，沿用现有 `procedural()` 工厂。
- 资产 ID 全小写点分符合 `scene.test.ts:209-223` 正则。
- 失败降级：沿用 `defaultFallbackOf` 链（building→proc.bld.block 等），失败记录进 `LoadFailure` 但不中断场景。

### 2.2 坐标与锚点

- 世界坐标为 `MAP_SPATIAL_BLUEPRINT.json` 的 `world` 字段。
- 所有对象 Y = `groundHeight(x,z)`，不使用模型内写死 Y。
- 建筑锚点 bottom-center；旋转绕 Y 轴；1 BU = 1 世界单位。

### 2.3 知识映射（关键隔离）

```
mapping.json
{
  "node_ref": "n0-hub",
  "sceneObjectId": "building:sb-...",
  "entityId": "sb-...",
  "anchor": [x, y, z],
  "buildingKind": "knowledge-tower"
}
```

- 映射是**外部数据**，可随地图版本重新生成。
- 业务 ID（`node_ref`）不写进 GLB；GLB 只含几何与材质。
- 学习进度仍按 `(owner, node_ref)` 查询，与地图位置解耦。

## 3. 交互契约（保现有）

- 拾取：沿用 `ScenePick{entityType,businessId,districtId}`，只认 `userData.businessId`。
- 建筑：新增地图建筑必须复刻 `BuildingInstance` 的 `userData` + `onClick/onPointerOver/onPointerOut` 语义。
- 视觉态：学习五态由 `statusVisual` 投影，仍不改图谱结构（M5.6 前提①）。
- 相机：复用 `CameraRig` 的 `focusBuilding`，不另起相机系统。
- Canvas：稳态挂载，不因地图切换重建整个 Canvas。

## 4. 性能与降级

| 约束 | 值 |
|---|---|
| drawCall | 静态 ≤45，装配 40 栋 ≤60（见 `VISUAL_PERFORMANCE_BUDGET.md`） |
| 三角面 | ≤350k / 400k |
| 重复件 | 草/树/岩走 Instancing，不进 GLB 主块 |
| 资源释放 | 卸载时 dispose geometry/material；缓存共享不重复释放 |
| 失败恢复 | GLB 加载失败→fallback 程序化资产；不白屏 |

## 5. 分阶段接入（M5.8.2 范围，本任务不执行）

1. Phase 1：单资产 NEBULA CENTRAL SPIRE，验证 GLTFLoader 接入 + 拾取。
2. Phase 2：其余四特色建筑。
3. Phase 3：模块库（16 种）与 Instancing。
4. Phase 4：Asset Registry / Selector / Scene Assembly 接入。
5. Phase 5：截图 + 性能实测 + 视觉对比。

## 6. 验收边界

本规格验收的是「设计是否满足隔离/可替换/不侵入」；**实现与性能数值属 M5.8.2，当前 NOT_STARTED**。生产无 GLTFLoader 的事实不因本规格而改变（见 `M5.8.1_GLB_EXPORT_TEST.md`）。
