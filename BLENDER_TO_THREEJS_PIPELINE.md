# M5.8.1 — Blender → Three.js 管线方案

> 任务书：M5.8.1.md §6 Task D。目标：研究 Blender 场景组织、GLB 导出、材质/纹理兼容、地形分块、大地图分区加载、LOD、Instancing、碰撞/导航、缓存释放，并提出最小测试场景。
> 证据来源：M5.8.1_PLUGIN_AUDIT.md（Task A 实测）、EXISTING_PROJECT_COMPATIBILITY.md（Task E 实测）、assetRegistry.ts / assetLoader.ts / assembly.ts 源码、plugin catalog（34 family / 228 op）。
> 纪律：未实测项标 `NOT MEASURED` / `NOT VERIFIED`，不编造性能数字。

---

## 0. 总判断（先给结论）

**最佳方案**：**GLB 作为资产交换格式 + 程序化场景骨架 + 注入式 AssetRegistry + 按 chunk 分区加载 + Instancing 承载重复件**。

- Blender 侧只负责**生成静态资产**（地形高度场、河道、基地、塔、龙坑、墙体等 GLB），不做业务逻辑、不做知识挂点。
- Three.js 侧保留现有 Scene Assembly 与坐标契约（y-up / xz-ground / quantum=0.5 / bounds ±300），用新的 AssetRegistry 实例注入（`adapter.ts:47-62`）。
- 不重写场景系统、不改坐标体系、不改知识业务表。
- **最大风险**：当前实测环境是 Blender 5.3.1（插件只验证到 4.2 LTS）+ EEVEE 在本机崩溃 + `rt_cmd` 带参命令透传坏；这三条必须在 Phase 2/3 处理（见 §7）。

---

## 1. Blender 场景组织（已实测可行，但需补强）

### 1.1 母版 + 分集合

- 单个 `nc_rift_master.blend` 作母版，包含所有 chunk 的 Collection（`COL_chunk_*`）。
- 材质集中在 `nc_materials.blend`，通过库链接（link）共享；导出时 GLB 内嵌 PBR 材质。
- 每个 chunk 可独立选中导出（`export_scene(object_names=[...])`，`commands/scene/export.py:8-74`）。
- 场景单位：`UNIT METRIC 1.0`，Blender Z-up；导出 `export_yup=True` 自动转 glTF Y-up（已实测 `EXPORT_OK magic=b'glTF'`）。

### 1.2 参数化生成（关键）

- 地形高度场：用 bpy 脚本按高度函数生成网格（`from_pydata` 已实测），不用手工雕刻。
- 路网：polyline 控制点 → 带状网格生成；塔位沿 polyline 插值放空对象作锚点。
- 植被/草丛：生成实例数据（位置+旋转+缩放 JSON），运行时生成 InstancedMesh，不烘进 GLB（见 §5）。
- **op-first 纪律**：先 `blender_rt_plan(op="catalog")` 查是否有现成 op；有 op 用 op，不自写等价几何。已确认 catalog 无 terrain 家族，地形需自写脚本；`surface_loft/sweep/patch` 可做规则体块，`blockout_*` 可做低模拓扑，但都不是高度场替代品。

### 1.3 质量门禁（可在 Blender 侧执行）

- `audit_mesh`：检查非流形、法线、重叠面、开口边。
- `asm_scan` / `asm_gate`：装配体检 + 交付门（clash / overlap / gap / floating / contained）。
- `visualreport_report`：同机位渲染对比参考图。
- `deliver_export` / `deliver_verify`：OBJ/MTL + manifest(md5)（GLB/FBX 用 `rt_cmd export_scene`，但 D1 透传坏 → 走 `rt_do`/headless）。

---

## 2. GLB 导出（已实测）

- 实测：`bpy.ops.export_scene.gltf` 导出 3,372 字节 GLB，magic `glTF`，耗时 0.057s（Task A §2.10）。
- addon 文档：`SceneExportMixin.export_scene()` 支持 GLB/FBX、命名对象/选择集/全场景、`apply_modifiers`、PBR/动画/骨骼/形态键。
- 导出参数建议：
  ```
  export_format='GLB', use_selection=True, export_apply=True,
  export_yup=True, export_materials='EXPORT', export_image_format='AUTO'
  ```
- **已知缺陷 D1**：`blender_rt_cmd(name="export_scene", params={...})` 报 missing positional argument → 用 `blender_rt_do` 内联 code 或 `blender_rt_headless` 脚本导出。
- 导出后校验：`deliver_verify` 或自写脚本读 GLB header + 三角面数 + 材质数 + 贴图数，写入性能报告（§8）。

---

## 3. 材质兼容性

### 3.1 现状（NEBULA CITY 已有契约）

- 12 个 `MeshStandardMaterial` 槽：body/bodyDark/bodyLight/glass/metal/trim/glowCyan/glowViolet/glowBlue/glowAmber/ground/platformEdge。
- 五态视觉 `statusVisual()`（五态 not-started/learning/mastered/weak/due）已扩展，但**生产链未接**（M5.8.1_VISUAL_AUDIT.md §11.2）。
- `applyThemeToPool` 生产零调用（仅测试用）。

### 3.2 GLB 材质映射方案

- Blender 材质名 ↔ Three.js 材质槽一一对应：`MAT_BODY/MAT_METAL/MAT_GLASS/MAT_GLOW` → 现有 body/metal/glass/glow*。
- GLB 导入后遍历 `mesh.material.name`，映射到现有槽；未知材质用 `ground` 或 `bodyDark` fallback。
- **自发光**：Blender emission 节点 → glTF `emissiveFactor` + `emissiveTexture` → Three.js `MeshStandardMaterial.emissive/emissiveIntensity`。注意 EffectComposer 关闭 ACES 的老问题（M5.8.1_VISUAL_AUDIT.md R8），发光件需 `<ToneMappingEffect mode={ACES_FILMIC} />` 补偿。
- **透明水体**：河道水面用 `glass` 槽（transparent opacity 0.62）；`MeshPhysicalMaterial.transmission` 性能高，Phase 3 先不用。
- **无 envMap**：当前零 envMap / HDRI / PMREM（审计 §11.2），metal 0.98 反射纯黑；建议 Phase 3 用 `PMREMGenerator.fromScene` 程序化环境贴图（`@react-three/drei` 的 `Environment preset` 需网络，本地生成更稳）。

### 3.3 纹理打包

- GLB 支持内嵌纹理（`export_image_format='AUTO'`）；建议地形/建筑用 1K–2K PNG，总量 ≤3MB（目标，NOT MEASURED）。
- UV 操作已实测基础可用；自动展开（`uv_smart_project`）未验证，Phase 3 需补测。

---

## 4. 地形分块与分区加载

### 4.1 分块策略（呼应 MAP_STRUCTURE_BLUEPRINT.md §3）

- **连续地形不切碎**：单块高度场避免接缝与法线断裂。
- **功能分区独立**：基地/野区/龙坑/男爵坑各自成块，按需加载。
- **重复件实例化**：塔/草/树/岩不进 GLB 主块。
- 14 个 chunk 的 P0–P3 加载优先级见蓝图 §3.2。

### 4.2 大地图分区加载

- `AssetLoader`（`assetLoader.ts`）已有 load/dispose/fallback 语义、并发 6、超时 12s、同源/白名单校验；新增 chunk 用其 `load` 与 `dispose`。
- 按需加载触发：相机距离 / 视锥 / 场景阶段（P0 首屏必载，P1 视锥内载，P2 靠近载，P3 最后）。
- 缓存：`api/client.ts` 有 TTL 缓存 + 并发去重 + `invalidateApiCache`；GLB 文件本身由 AssetLoader 管理（`LoadedAsset.loadedAt`），不与 API 缓存混用。
- 释放：`AssetLoader.dispose()` + Three.js geometry/material/texture dispose；**共享材质表不随单个 chunk 释放**（引用计数或集中管理）。

---

## 5. LOD 与 Instancing

### 5.1 LOD

- `assetRegistry.ts` 有 `AssetLODConfig{levels,distances}`、`FLAT_LOD`；`lod.ts` 有 `resolveLod/visibleWithin/lodHistogram`，但**当前 `culled` 恒 false、`distances=[]` 恒 high**，且 `scene.wiring.test.ts:186-195` 反向锁定"永远 detail 1"。
- 插件侧 `deliver_export` 做 OBJ/MTL；GLB 原生多 LOD 需 export_scene 导出多个文件手工组织。
- 建议：Phase 3 先**不做动态 LOD**（保持 FLAT_LOD），用分区加载 + Instancing 控制 draw call；Phase 5 如果 draw call 超预算再引入双档 GLB（`high/low` 两份），用 `resolveLod` 切换。

### 5.2 Instancing

- 防御塔（22 座，蓝红两色）、草丛（60–80）、树木（300–600）、岩石（150–300）、灌木（400+）全部用 InstancedMesh。
- 数据数组存 JSON，运行时生成实例矩阵；一次矩阵计算（挂载时），不进 `useFrame`（呼应 M5.8.1_VISUAL_AUDIT.md D5 教训）。
- 业务 ID：实例本身不挂知识节点；如某塔需挂知识点，单独建一个带 businessId 的普通 Mesh 覆盖实例，不破坏 Instancing 主体。

---

## 6. 碰撞与路径导航

- 碰撞：从高度场导出一份简化碰撞网格（单独 GLB 或高度数组 JSON）；草丛/植被不参与碰撞。
- 导航：路网 polyline（上路/中路/下路 + 野区小径）生成导航图；不依赖渲染网格。
- 这些是 Phase 6（知识系统集成）的可选项；M5.8.1 只规划不实现。

---

## 7. 最小测试场景（任务书 §6 明确要求）

### 7.1 组成（五件资产）

| 资产 | 来源 | 规格 |
|---|---|---|
| 一块地形 | Blender 程序化高度场（含 1 段高差） | 128×128 网格，8×8 世界单位，Y ∈ [-2,+3] |
| 一条河流 | Blender 带状网格 + 半透明材质 | 穿过地形中部，宽 1.5 单位，Y=-1.2 |
| 一段道路 | Blender 带状网格，石板色 | 跨河桥 + 路面，宽 2 单位 |
| 少量植被 | InstancedMesh（3 树 + 5 草） | 共享几何 + 材质 |
| 一座建筑 | 复用现有 GLB 或新建简单塔 | 带 businessId 挂点 |

### 7.2 验证闭环（六步）

1. **Blender 侧**：脚本生成五件资产 → 导出 `nc_rift_smoke_test.glb`（走 `rt_do` 或 headless，绕开 D1）。
2. **导入回验**：`bpy.ops.import_scene.gltf` 导回，确认 5 个对象 + 材质槽名（Task A §2.4 已验证导入可行）。
3. **Registry 注入**：新增 `riftTestRegistry`，五件资产的 descriptor 指向刚导出的 GLB URI（同源相对路径）。
4. **场景接入**：`SceneCanvas` 加 `dataSource='rift-test'` 分支，加载 GLB 并渲染；默认 `static-city` 不变。
5. **截图验收**：`blender_rt_see` 同机位截图 + Web 截图，肉眼确认五件资产都在、坐标方向正确（Y-up、XZ 地面）、材质不是纯黑。
6. **回归门禁**：跑 `scene.test.ts` / `scene.wiring.test.ts` + 后端 test_world/test_layout/test_learning，全绿。

### 7.3 通过标准

- GLB 文件 magic `glTF`，五件资产在 Three.js 中可见且方位正确。
- 地形有真实高差（非平面），河道低于路面。
- 建筑可点击选中（businessId 贯通），知识详情面板能用（即使挂的是测试知识点）。
- 默认静态城市行为零回归。

---

## 8. 性能预算（NOT MEASURED，Phase 3 实测校正）

| 指标 | 目标 | 口径 |
|---|---|---|
| 单 chunk GLB 体积 | ≤500 KB | 文件字节 |
| 全地图 GLB 总量 | ≤3 MB | 14 chunk 之和 |
| 三角面（首屏 P0） | ≤200k | glTF accessor count |
| Draw call（首屏） | ≤60 | renderer.info.render.calls |
| FPS | ≥45 | PerfGovernor 采样，Cycles 不参与运行时 |
| 材质数 | ≤20 | unique material |
| 纹理数/尺寸 | ≤20 张 / 单张 ≤2K | 文件枚举 |

---

## 9. 未验证项清单（标 NOT VERIFIED，不编造）

- `material_build/apply/bake`、`uv_smart_project/pack`、`blockout_*`、`asm_*`、`gate_*`、`visualreport_report`、`qc_render_views`：catalog 存在但本次未执行。
- GLB 多档 LOD 切换、`resolveLod` 动态生效：未验证。
- `MeshPhysicalMaterial.transmission` 水体、PMREM envMap：未验证。
- 真 GLB（非程序化）在 AssetLoader / SceneCanvas 里的加载与释放：未验证。
- 碰撞/导航网格生成：未验证。
- Blender 4.2 LTS 上的同套用例：未复测（当前 5.3.1）。
- EEVEE 出图：本机崩溃，改用 Cycles CPU / Workbench。
