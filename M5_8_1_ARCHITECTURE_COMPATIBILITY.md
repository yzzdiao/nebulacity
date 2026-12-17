# M5_8_1_ARCHITECTURE_COMPATIBILITY.md — 与 NEBULA CITY 现有架构的兼容设计

> 生成时间：2026-12-16 · 阶段：M5.8.1.2 任务 E（只设计，不改业务代码）

## 1. 核心判定

召唤师峡谷是**新的空间表达方式**，不是新业务领域。NEBULA CITY 的核心仍然是 AI 3D 记忆宫殿：知识数据、学习进度、领域模型保持原状，地图只是可替换的表现层。

| 不变量 | 现状 | 地图接入后 |
|---|---|---|
| 知识数据 | `knowledge_nodes` / `graph_nodes` 等业务模型 | 零改动，不依赖地图模型 |
| 学习进度 | `(owner, node_ref)` 全局进度 | 零改动，不依赖地图坐标 |
| 知识节点 | 业务 ID 稳定 | 通过独立映射数据关联新空间位置 |
| 地图资产 | 无 | 可整体替换，不影响业务 |
| 学习交互 | 现有 onClick / 选中 / 聚焦 / 五态视觉 | 保留 |
| AI Knowledge Coach | 后端 service 层 | 保留扩展空间 |
| 后端知识领域 | Modular Monolith | 地图结构不侵入 |

## 2. 分层方案

```
业务层（不动）
  knowledge / learning / evolution / layout / world_planning
       ↓ 独立映射（external mapping data）
映射层（新增，纯数据）
  node_ref ↔ sceneObjectId / entityId / 地图锚点
       ↓
世界场景层（新增，独立模块）
  SummonersRiftWorld
  ├─ assets/      GLB / 材质 / 资产清单
  ├─ layout/      地图布局数据（来自 MAP_SPATIAL_BLUEPRINT.json）
  ├─ mapping/     node_ref → 空间位置映射
  └─ interaction/ 拾取 / 选中 / 聚焦 / 视觉态投影
       ↓
渲染层（既有）
  AssembledCity / BuildingInstance / SceneCanvas（保持契约）
```

关键：`node_ref` 不写进 Blender 模型内部；模型只含稳定语义键或纯几何，映射数据独立存放。

## 3. 与既有契约的接缝

| 既有契约 | 地图模块如何遵守 |
|---|---|
| `sceneObjectIdFor(entityType, entityId)` | 地图对象仍用稳定业务键，不用 Three.js UUID |
| `BuildingInstance.userData` | 新增地图建筑必须复刻 `businessId/entityType/districtId` + onClick 语义 |
| `groundHeight(x,z)` | GLB 对象 Y 由运行时采样高度场，不写死 |
| `statusVisual` 五态 | 学习侧仍只投影 VISUAL_STATE_UPDATE，不改图谱结构（M5.6 前提①） |
| `AssetDescriptor` | 真实 GLB 资产 `uri` 非空、程序化资产 `uri=null`；分类断言见 `scene.test.ts:209-223` |
| `isAllowedAssetUri` | GLB 路径走同源相对路径或白名单 HTTPS，禁 data/file/blob |

## 4. 风险与约束

1. **生产无 GLTFLoader**：M5.8.2 若要真正加载 GLB，须在 `assetLoader.ts` 契约内接入，不改渲染主干；此前 Web 加载状态 UNVERIFIED。
2. **三层缓存/去重**：`apiGet` 有 TTL 与并发去重，地图资产清单宜走缓存；写操作才失效缓存。
3. **Map 替换不得改业务**：替换 `SummonersRiftWorld` 的世界包时，映射数据可重新生成，但 `node_ref` 不变。
4. **性能预算**：地图资产应遵循 `VISUAL_PERFORMANCE_BUDGET.md` 的 drawCall/三角面/包体预算；不因换地图翻倍。

## 5. 结论

**设计 PASS（未实现）**：兼容方案满足 7 条必须保持项；本任务零业务代码改动。实现属 M5.8.2，必须继续以独立模块方式落地。
