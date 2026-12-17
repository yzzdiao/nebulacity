# M5.8.1 — 现有项目兼容性审计

> 任务书：M5.8.1.md §7 Task E。目标：确认召唤师峡谷地图改造是否需要改现有坐标体系，以及哪些模块保留、哪些是最小侵入接入点。
> 证据纪律：每条结论标注【代码事实】/【推断】/【代码中未找到】，带 `文件:行号` 与 ≤5 行片段。
> 本报告由只读取证 + 主 agent 复核承重断言完成，未改任何代码/DB/依赖。

---

## 0. 总判断（先给结论）

- **【推断，基于代码事实】可以在「只替换视觉层 / 空间布局数据、不动知识业务表」的前提下完成召唤师峡谷改造。** 知识侧（node/relation/progress/attempt/cue/question）与空间侧之间只有语义引用字段（`TraceRef.source_ref` / `graph_node_slug`、`SpatialConnection.relation_slug` / `relation_type`、`PhysicalRoute.source_relation_id`、`SpaceUnit.node_ref`），这些引用里**没有任何坐标字段**；坐标只存在于空间对象（district/building/route）里。
- **硬约束**：坐标契约由 `assembly.ts:175-179` 与前端 hook 双重硬校验。峡谷地形/河道/防御塔/草丛必须作为 environment/prop/vegetation **视觉资产**接入，不能改写坐标体系，也不能靠 `World Blueprint` / `Spatial Layout Engine` 生成峡谷路网（后者只实现 SLOT_RING）。
- **【代码中未找到】** 全仓 `apps/web/src` 与 `backend/app` grep `summoner|rift|峡谷|mapId|map_id` 无匹配 —— 当前**没有任何「多地图 / 地图注册表」抽象**，新地图是全新接入。

---

## 1. 九模块逐项结论

| # | 模块 | 是否需改 | 结论摘要 | 关键证据 |
|---|---|---|---|---|
| 1 | World Blueprint | ❌ 不改 | M5.1 蓝图独立于 Three.js，坐标 `{x,z}`，SLOT_RING 唯一实现；峡谷路网不能靠它生成 | `world/schemas.py:287-294` Point2D；`:252-278` 只接受 SLOT_RING；`world_planning/assembler.py:6-19` 规划层不写坐标 |
| 2 | Spatial Layout Engine | ❌ 不改 | 统一坐标契约，SpatialLayoutResult 是 M5.4 唯一装配输入；改它破坏 M5.3 契约与一堆测试 | `layout/schemas.py:88-104` CoordinateContract；`layout/engine.py:62-73` 纯函数不写库 |
| 3 | Asset Registry | ✅ **主要替换点** | 只登记"城里能出现什么"，不登记位置；换 GLB 只改 `uri`，assetId 不动 | `scene/assetRegistry.ts:11-13`；`:144-163` 映射表；`:172-198` createAssetRegistry 只读 |
| 4 | Asset Selector | ❌ 不改（自动受益） | 纯函数 + 打分，候选不达标退程序化 fallback，不让 LLM 选 | `scene/assetSelector.ts:4-12`；`:103-157` bestScore≥0.45 |
| 5 | Scene Assembly | ❌ 不改（硬门禁） | Layout→RenderSceneData，确定性、可增量；坐标契约不满足直接 throw | `scene/assembly.ts:169-180`；`types/layout.ts:235-246` |
| 6 | 建筑交互 | ❌ 不改 | 点击统一走 `userData.businessId`（sb-xxx），不用 Three UUID | `engine/city/buildings/BuildingInstance.tsx:88-96`；`scene/objectRegistry.ts:31-55` |
| 7 | 知识详情面板 | ❌ 不改 | 只读视图 + M5.5 学习入口，由 nodeRef 打通，详情正文不存地图里 | `ui/KnowledgeDetail.tsx:23-32,59-66` |
| 8 | 空间学习系统 | ❌ 不改 | 学习主键 = owner + node_ref，与坐标无关；空间单元 node_ref 用语义 slug | `learning/space.py:68-90`；`learning/dto.py:28-48`；`learning/schemas.py:78-96` |
| 9 | 相机控制器 | ⚙️ 仅机位常量可参数化 | 相机命令带单调 seq 可中断；渲染内容可换、相机/后处理/灯光全复用 | `engine/camera/focus.ts:5-6`；`CameraRig.tsx:39-56`；`SceneCanvas.tsx:45-51,66-68` |

---

## 2. 承重契约清单（不可改的 ID / 字段 / 坐标约定）

1. **坐标契约**：`axisUp='y'`、`groundPlane='xz'`、`buildingAnchor='center'`、`quantum=0.5`、`unit='1u = 1m'`、`groundHeight=0`、`bounds ±300`。证据 `backend/app/layout/schemas.py:88-104`、`apps/web/src/types/layout.ts:244-246`、`apps/web/src/scene/assembly.ts:175-179`（不满足直接 throw）。**主 agent 已复核 m20593：`assembly.ts:175-179` 代码与报告一致。**
2. **稳定 ID 与语义哈希**：`sd-/sb-/sr-/sc-/lay-/world-/pc-`，`stable_id(prefix,*parts)` = prefix + sha256[:12]。证据 `layout/schemas.py:275-280`、`world/schemas.py:425-428,114-127`。
3. **语义反查字段（知识↔空间唯一连线，绝不能改成坐标或地图 ID）**：`TraceRef.source_ref` / `graph_node_slug`（`world/schemas.py:330-341`）、`SpatialConnection.relation_slug` / `relation_type`（`:490-492`）、`PhysicalRoute.source_relation_id`（`layout/schemas.py:262-266`）、`SpaceUnit.node_ref`（`learning/dto.py:33-39`）。
4. **五类建筑字面量**：knowledge-tower/research-building/data-center/residential-tower/energy-core，四处逐字对齐（`world/layout.py:79-85`、`world_planning/schemas.py:39-46`、`assetRegistry.ts:144-151`、`BuildingInstance.tsx:13-20`）。保留则零改动。
5. **八种 RouteKind 字面量**：`layout/schemas.py:64-75` 与 `types/layout.ts:64-72`。
6. **版本常量与相容规则**：m5.1.0 / m5.2.0 / m5.3.0 / m5.4.0 / m5.5.0；前端只比主版本（`types/layout.ts:235-241`）。主版本升级触发装配拒绝。
7. **业务 ID 贯穿点击**：`businessId` 用 sb-xxx，禁用 Three UUID（`scene/adapter.ts:124-147`、`BuildingInstance.tsx:88-96`）。

---

## 3. 可替换层清单

1. AssetDescriptor 的 `uri / bounds / anchor / origin / transform / material / lod / tags`（`assetRegistry.ts:57-75`）——换 GLB 只改 uri、assetId 不动。
2. 整份 AssetRegistry 实例：`createAssetRegistry(assets)` 支持配置驱动注入（`:172-198`），`buildSceneContext({registry})` 接受注入。**主 agent 已复核 m20596：`adapter.ts:47-62` 代码与报告一致。**
3. 主题调色板 `MATERIAL_THEMES` / `themeOverride`（`materialTheme.ts`、`adapter.ts:28-29,67-83`）。
4. 程序化几何体与材质（`scene/geometries.ts`、`engine/city/...` 组件内部实现，在不改五类 kind 与 spec 形状前提下可换 GLB mesh）。
5. `SceneDataSource` 新增一个值（如 `'rift-map'`），默认 `'static-city'` 保持（`SceneCanvas.tsx:45-51,66-68`、`useAssembledScene.ts:25-32`）。
6. 相机总览机位常量（`focus.ts:5-6`）。
7. 资产加载器 fetcher / 白名单 / 降级策略（`assetLoader.ts:38-50,64-90`）。
8. 天空/环境/灯光/后处理（`SceneCanvas.tsx:172-224`，与装配数据解耦）。

---

## 4. 最小侵入接入点建议

目标：不重写 World Blueprint / Spatial Layout Engine，不动知识业务表。

1. **新增一份峡谷资产注册表**：`riftAssetRegistry = createAssetRegistry([...])`，沿用现有 BUILDING_TYPE_TO_ASSET 的 assetId（如 proc.bld.core→新 GLB uri），新增 environment/vegetation/prop 类资产承载地形、河道、草丛、防御塔、龙坑。注入点：`buildSceneContext({ layout, registry: riftAssetRegistry })`（`adapter.ts:47-62`）。不动 DEFAULT_ASSETS 与映射语义。
2. **新增一个 SceneDataSource 值**：如 `'rift-map'`，在 `App.tsx:110-136` 与 `SceneCanvas.tsx:45-51,172-224` 按 dataSource 选择 rift registry / 场景内容；默认 `'static-city'` 与 `'assembled-layout'` 行为完全不变。
3. **峡谷固定地形走 environment 资产 + GLB**：河道/防御塔/草丛/墙体作为静态 GLB 由 AssetLoader 加载，不进入 district/building/route 知识空间对象，不占坐标契约槽位、不写业务表。
4. **若要让部分峡谷物件成为知识节点**（如把某塔挂某知识点）：复用现有 building/route 契约，坐标必须落在 y-up/xz-ground、quantum 0.5 倍数、bounds ±300 内，靠 `source_node_ref`/`relation_slug` 反查知识，不改表字段。
5. **不改的边界**：`backend/app/world/*`、`backend/app/world_planning/*`、`backend/app/layout/*`、`backend/app/learning/*`、`CameraRig.tsx`、知识详情面板与学习面板全部零改动。

> **关键提醒**：`world/schemas.py:264-278` 只接受 SLOT_RING 且 M5.8.1 禁止重写引擎，峡谷的具体道路拓扑/塔位不能靠改 layout_strategy 得到，只能作为视觉资产层注入。这是「视觉层替换」路线成立的前提。

---

## 5. 回归门禁测试清单

**后端**：`test_world.py`（域→区、关系→连接查表、checksum 确定性、坐标量化、稳定 ID 复用、增量不移旧点、JSON roundtrip、未实现 layout_strategy 被拒）、`test_layout.py`（坐标契约 y/xz/center/0.5、A* 绕障、source_relation_id 保留、seed 确定性、稳定 ID、增量位置不变、序列化、损坏布局被拒）、`test_world_planning.py`（规划层不写坐标）、`test_learning.py`（三层空间单元反查真实节点、duration 不入 mastery、调度纯函数、提交幂等、owner 隔离）。

**前端**：`scene.test.ts`（资产映射全覆盖、fallback 不崩、坐标契约不满足被拒、业务 ID 非 UUID、legacy 静态城市保留、序列化确定性）、`scene.wiring.test.ts`（LOD、buildingSpec 桥接不编造知识点、focus point、主题切换增量、legacy city 不受装配影响）、`learning.test.ts`（五态视觉、导航状态机、幂等键）。

---

## 6. 事实 / 推断 / 未找到 区分

- 【代码事实】：上述所有 `path:line` 引用；坐标契约被 assembly.ts 校验、语义引用字段不含坐标、学习主键 owner+node_ref、assetId 换 uri 不改、dataSource 双数据源开关、五类建筑/八种道路字面量、各测试断言。
- 【推断】：①可在不动知识业务表前提下完成改造；②峡谷固定地形必须走 environment/prop/vegetation 视觉资产而非 Layout Engine；③最小侵入点是注入新 AssetRegistry + 新增 SceneDataSource 分支。**三项均需 Phase 3 最小场景实测验收。**
- 【代码中未找到】：多地图 / mapId / summoner / rift / 峡谷相关字段类型/注册表/切换逻辑；现成 GLB 地形资产（`DEFAULT_ASSETS` 的 uri 全为 null）。
