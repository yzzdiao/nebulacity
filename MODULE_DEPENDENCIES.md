# MODULE_DEPENDENCIES — 改动影响面矩阵

> **职责唯一**：改 X 时告诉你「要读/要测谁」。每次任务用它确定直接依赖，禁止全库扫描。
> 依据 2026-12-12 一次性审计（包文件数/行数）与已读源码，不逐文件读取。

---

## 1. 后端包依赖（箭头 = 「依赖」）

```
api/v1/endpoints/*  → deps_* → service → store(Protocol) → pg_store → repository → models
                                  ↓
                     ai / world / world_planning / layout / learning（纯计算）

布局层：layout.service → {layout.engine, layout.store}
        layout.engine  → district_layout / building_placement / collision / roads /
                         optimizer / incremental / validator → layout.schemas
        layout.service → world_planning.store（只读草稿）+ knowledge_graph.store（只读版本）

学习层：learning.service → {learning.space, learning.mastery, learning.scheduler,
                            learning.rubric, learning.prompts}（纯函数）
        learning.service → learning.store（协议）→ pg_store / repository → models.learning
        learning.service → layout.store（只读 run.layout）+ world_planning.store（只读草稿）
        learning.service → ai.services.ai_service（只读，不写库）

前端装配层：scene.assembly → {scene.assetSelector → scene.assetRegistry,
                              scene.objectRegistry, scene.materialTheme, scene.lod}
            scene.adapter  → types/layout（DTO 形状）
            state.useAssembledScene → api/layouts + scene.adapter
            engine/scene/AssembledCity → engine/city/buildings + engine/materials + engine/geometries

前端学习层：ui/learning/* → state/useLearning → api/learning → api/client（apiGet / apiWrite）
            ui/learning/* → navigation/useNavigation → navigation/navigationStore（旁路订阅）
            ui/learning/* → types/learning（learningVisual 五态唯一入口）
```

| 包 | 直接依赖 | 被谁依赖 | 改动后最小验证 |
|---|---|---|---|
| `models/`（10 文件 / 1,630 行） | `core.database` | 所有 store/repository | `alembic upgrade/downgrade` + `test_persistence.py` |
| `api/`（31 / 2,871） | 所有 service + deps | 前端 | `test_api.py` + 路由计数 |
| `evolution/`（10 / 1,734） | `models.evolution`、`core.uow`、`evolution.schemas`；**不依赖任何其他领域包** | `api/v1/endpoints/evolution.py`；前端 `scene/evolutionAdapter.ts` 只读其 DTO | `test_evolution.py` + `test_evolution_e2e.py`（mock 与 PG 各一轮） |
| `learning/`（12 / 3,377） | `layout.store`(只读)、`world_planning.store`(只读)、`ai`(只读)、`models.learning` | `api/v1/endpoints/learning.py`；前端 Module G 只读其 DTO；`evolution` 只读其进度记录 | `test_learning.py` + `test_learning_persistence.py` |
| `layout/`（16 / 2,715） | `layout.schemas`、`world.mapping`(关系表)、`world_planning.store`(只读草稿)、`knowledge_graph.store`(只读版本) | `api/v1/endpoints/layout.py`；M5.4 渲染层与 M5.5 学习层只读 `SpatialLayoutResult` | `test_layout.py` + `test_layout_persistence.py` |
| `world_planning/`（15 / 4,606） | `world.mapping/layout/builder`、`knowledge_graph.store`(只读)、`ai` | `api/v1/endpoints/world_planning.py`；**`layout.service` 与 `learning.service` 只读其 store** | `test_world_planning.py` + `test_world.py` |
| `world/`（10 / 3,043） | `knowledge_graph`(只读版本)、`models.world` | 前端 Adapter、`world_planning.assembler`、`evolution`（CAS 更新 `current_evolution_version`） | `test_world.py` |
| `knowledge_graph/`（12 / 2,118） | `models.knowledge_graph`、`ai`、`knowledge_plans`、`acquisition` | `world` / `world_planning` 只读 | `test_knowledge_graph.py` + `test_persistence.py` |
| `knowledge_plans/`（9 / 2,482） | `ai`、`models.knowledge_plans` | `knowledge_graph` | `test_knowledge_plans.py` |
| `acquisition/`（25 / 2,884） | `ai`、`models.acquisition` | `knowledge_graph` 绑定校验 | `test_acquisition.py` |
| `ai/`（13 / 1,247） | `core.config` | plans/graph/acq/planning/learning | `test_ai.py` |
| `core/`（7 / 562） | 无 | 全局（`uow` 被 `evolution` 单事务执行器直接使用） | `test_errors.py` + `test_layers.py` |
| `repositories/`（5 / 645） | `models` | 各 pg_store | 随所属模块 |
| `schemas/`（10 / 217） | `pydantic` | 各 service | 随所属模块 |
| `services/`（7 / 167） | `repositories` | M3.3 世界聚合 | `test_api.py` + `test_m331.py` |

## 2. 前端包依赖

```
api/*     → data/apiAdapter / data/blueprintAdapter → state/CityDataContext → engine/SceneCanvas
scene/*   → types/layout + scene/{assetRegistry,assetSelector,objectRegistry,materialTheme,lod,perfStats,assetLoader}
          → engine/scene/{AssembledCity,buildingSpec,ScenePerfBridge} → engine/SceneCanvas
state/useAssembledScene → api/layouts + scene/adapter → App.tsx → engine/SceneCanvas
navigation/* → 独立旁路（useSyncExternalStore），不被 state/* 引用，也不引用 state/*
types/*   → 上述所有（类型契约）
data/*    → engine/city/buildings（静态城市回退路径）
```

| 包 | 文件 / 行数 | 改动后验证 |
|---|---|---|
| `types/` | 5 / 1,248（含 `evolution.ts` 217） | `npx tsc --noEmit` |
| `data/` | 6 / 747 | `npx tsc --noEmit` + `npx vite build` |
| `engine/` | 23 / 2,524 | `npx tsc --noEmit` + `npx vitest run` + 视口抽查（不得随意改） |
| `scene/` | 13 / 3,055（9 模块 + `evolutionAdapter` + 3 测试文件） | `npx tsc --noEmit` + `npx vitest run` |
| `navigation/` | 3 / 292 | `npx tsc --noEmit` + `npx vitest run`（learning.test.ts 第二组） |
| `state/` | 3 / 536 | `npx tsc --noEmit` + `npx vitest run` |
| `api/` | 11 / 756（含 `evolution.ts` 124） | `npx tsc --noEmit` |
| `ui/` | 15 / 1,568（含 `ui/learning/` 7 文件 + learning.test.ts） | `npx tsc --noEmit` + `npx vitest run` |
| `ui/styles.css` | 1 / 1,651 | `npx vite build` + 视口抽查 |

## 3. 高频改动的最小读取集（直接查表，不扩大）

| 要改的东西 | 只读这些 | 跳过这些 |
|---|---|---|
| 规划聚类规则 | `world_planning/clustering.py` + `context.py` + `test_world_planning.py` 前 3 项 | 后端 API / 前端 / 数据库 |
| 规划校验规则 | `world_planning/validator.py` + `schemas.py`(ValidationReport) + 测试 09–12 | 布局 / 前端 |
| 布局几何（M5.1 蓝图侧） | `world/layout.py` + `mapping.py` + `test_world.py` | 规划服务 / API |
| 布局几何（M5.3 布局侧） | `layout/{district_layout,building_placement,collision,roads}.py` + `layout/schemas.py` + `test_layout.py` | 规划服务 / 前端 |
| 布局持久化 / 版本 | `layout/{store,pg_store,service}.py` + `test_layout_persistence.py` | 几何算法 |
| 质量指标 / 优化 | `layout/optimizer.py` + `test_layout.py` 的质量与性能项 | 城区与建筑落位 |
| 新增一条 API | 对应 `endpoints/*.py` + `deps_*.py` + `api/v1/router.py` + `docs/05-api.md` | 领域算法实现 |
| 新增一张表 | `models/*.py` + `models/__init__.py` + 新 migration + `DATA_MODEL.md` | 前端 |
| 前端契约字段 | `types/blueprint.ts` + `data/blueprintAdapter.ts` + `tsc` | 后端领域算法 |
| 装配层新增资产类型 | `scene/assetRegistry.ts` + `scene/assetSelector.ts` + `scene.test.ts` | 引擎组件 / 后端 |
| 装配层新增主题 | `scene/materialTheme.ts`（`MATERIAL_THEMES` + `THEME_TO_SLOT`）+ `scene.wiring.test.ts` 的主题项 | 几何 / 布局 |
| 布局 DTO 字段变化 | `types/layout.ts` + `scene/assembly.ts` + `scene/adapter.ts` + `npx tsc` | 后端几何算法（以 `model_dump_json` 导出为权威源）|
| 装配层接新数据源 | `state/useAssembledScene.ts` + `engine/SceneCanvas.tsx` 的 `dataSource` 分支 + `App.tsx` | 静态城市路径（不得改）|

## 4. 硬边界（不得越界）

- `app/world/*` **不 import** `app/knowledge_graph/*` 的具体实现；只通过 `GraphVersionSource` 两方法只读。
- `app/world_planning/assembler.py` 是**唯一**把规划转成 `SemanticPlan` 的地方；别处不得重造语义层。
- AI Provider 不写库；Router 不写业务逻辑；Store 不开跨请求长事务。
- 前端 Adapter 是唯一把 Blueprint 转渲染结构的地方；3D 引擎组件不直接吃 Blueprint JSON。
- `app/layout/*` **不 import** `app/world_planning/service.py`（只读其 `store` 协议与 `schemas`）；`app/api/*` 与 `app/layout/*` 单向：布局层不知 HTTP 存在。
- `layout.service` 负责幂等/版本/乐观锁；`layout.engine` 是纯函数，**不开事务、不写库**。几何算法只在 `engine` 及以下，`service` 不写几何。
- `apps/web/src/scene/*` **不 import** `three`（`adapter.ts` 只碰类型与纯数据）；一切 three.js 调用都关在 `engine/` 里。装配层能在 Node/jsdom 下跑测试，靠的就是这条。
- `scene/assembly.ts` 是**唯一**把 `SpatialLayoutResult` 转成 `RenderSceneData` 的地方；别处不得重造渲染数据结构。
- `engine/scene/*` 组件**不发 HTTP**、`useFrame` 里**不 setState**；数据只从 props 来，交互只往回调走。
- **DPR 只有 `PerfGovernor` 一个控制点**；`ScenePerfBridge` 只读 `gl.info.render` 与 `delta`，不碰 `dpr` / `shadowMap` / `Canvas` props。
- 业务 ID 用 `sceneObjectIdFor()`（`building:sb-x` / `district:sd-x` / `route:sr-x`），**禁止**把 three.js 的 `Object3D.uuid` 当数据主键。

---

## 5. M5.5 学习闭环（2026-12-10 交付）

### 5.1 后端依赖方向

```
api/v1/endpoints/learning.py
  → api/v1/deps_learning.py        （owner / store / service 装配）
    → learning/service.py          （编排：取数、校验、幂等、事务边界）
      → learning/{space, mastery, scheduler, rubric, prompts}.py   （纯函数，无 IO）
      → learning/{store, repository, pg_store}.py                  （持久化协议与两实现）
      → layout/store.py            （只读 run.layout，不 import layout.service）
      → world_planning/store.py    （只读草稿 room_groups，不 import 其 service）
      → ai/services/ai_service.py  （只读，不写库）
```

**单向依赖**：`learning/*` 不 import `api/*`；`space` / `mastery` / `scheduler` / `rubric` 四个纯函数模块**不 import 任何 store、不碰数据库、不碰 AI** —— 这样算法可以在无 IO 的情况下被单测穷举。

### 5.2 前端依赖方向

```
ui/learning/*.tsx
  → state/useLearning.ts        （取数与写动作，每个面板各自订阅）
  → navigation/useNavigation.ts （只订阅导航，不碰学习）
    → navigation/navigationStore.ts（useSyncExternalStore 旁路，不用 Context）
  → types/learning.ts           （五态映射 learningVisual 是唯一入口）
  → api/learning.ts → api/client.ts（apiGet 读 / apiWrite 写）
```

### 5.3 高频改动的最小读取集（M5.5 增补）

| 要改的东西 | 只读这些 | 跳过这些 |
|---|---|---|
| 掌握度公式 | `learning/mastery.py` + `learning/schemas.py`(常量) + `test_learning.py` 的 mastery 项 | 复习调度 / API / 前端 |
| 复习间隔与优先级 | `learning/scheduler.py` + `test_learning.py` 的 scheduler 项 | 掌握度 / 前端 |
| 评分维度与权重 | `learning/rubric.py` + `learning/prompts.py`(GRADING_SYSTEM) + 评分测试项 | 掌握度 / 复习 |
| 线索 / 题目提示词 | `learning/prompts.py` + `learning/service.py` 的 `generate_cue` / `generate_questions` | 算法层 |
| 空间单元派生 | `learning/space.py` + `world_planning/schemas.py`(RoomGroupPlan) | 布局几何 |
| 五态视觉 | `types/learning.ts` 的 `learningVisual` + `ui/learning/LearningBits.tsx` + `learning.test.ts` 首组 | 后端 / 3D 引擎 |
| 导航状态机 | `navigation/navigationState.ts` + `navigationStore.ts` + `learning.test.ts` 第二组 | 学习面板 / 后端 |
| 新增学习端点 | `api/v1/endpoints/learning.py` + `deps_learning.py` + `api/learning.ts` + `docs/05-api.md` | 领域算法 |

### 5.4 硬边界（M5.5 增补，不得越界）

- **导航状态与学习状态不共享 store**：`navigation/*` 一个字段都不含掌握度/答题/复习；`state/useLearning.ts` 不引用 `navigationStore`。§七 第 5 条的强制实现。
- **`learning/mastery.py` 的 `MasteryInput` 没有时长字段**：学习时长只在 `ProgressRecord.learning_duration_ms` 累加并展示，**在类型层面就无法进入掌握度**。§七 第 1 条。
- **AI 只产候选，不写库**：`prompts.CueContent` / `QuestionBatch` / `GradingResult` 都是待校验的候选值；落库一律经 `service.py` 重新分配 ID/序号/权重，并走 store。§四。
- **评分分数只能由 `rubric.evaluate()` 算**：LLM 只给每个维度的 `met` / `partial` / `missed`，权重在 `RUBRIC_TEMPLATES` 里写死，前端不重算总分。§三 D「不能只让 LLM 返回一个分数」。
- **`learningVisual()` 是五态唯一映射入口**：三个面板不得各自 `if (status === ...)`。§三 G。
- **`recall_attempts` 的唯一键是 `(owner, attempt_id)`**，不是全局 `attempt_id` —— 两个用户各自生成同一 `attempt_id` 不得互相冲突。§三 H 用户隔离。
- **`learning_records`（M3.2）保持只读派生不动**：它的 `user_id` 是 `users.id` 的 FK UUID，与 owner 字符串体系不通；M5.5 新建 `learning_progress`（owner String(64)，无 FK）。同一语义两张表是**已知取舍**，理由写在 `models/learning.py` 的模块 docstring 里。

---

## 6. M5.6 世界演化引擎（2026-12-12 交付）

### 6.1 后端依赖方向

```
api/v1/endpoints/evolution.py
  → api/v1/deps_evolution.py          （owner / writer 闸门 / store / service）
    → evolution/service.py            （编排：检测→规划→校验→prepare 幂等→单 UoW 执行→历史→回滚）
      → evolution/detectors.py        （M5.6.1 纯函数，不 IO）
      → evolution/learning_detector.py（M5.6.2 纯函数，不 IO）
      → evolution/planner.py          （M5.6.3 纯函数，不 IO）
      → evolution/{store,repository,pg_store}.py（协议与两实现）
      → core/uow.py                   （PG 路径单事务）
      → models/{evolution,world}.py   （三张新表 + worlds.current_evolution_version）
```

**关键新增依赖**：`evolution/service.py` 是**唯一**同时持有 `store`（演化表）与 `session_factory`（执行 `worlds` 的 CAS 更新）的模块。`_use_pg` 由 `session_factory is not None` 判定 —— 传单 session 会被当成内存模式，这是 `deps_evolution.py` 必须传 `get_session_factory()` 而不能传 `session` 的原因。

**单向依赖**：`evolution/*` 不 import `api/*`、不 import `learning/service.py`（学习进度由调用方传入，演化只读）。`detectors` / `learning_detector` / `planner` 三个纯函数模块**不 import 任何 store、不碰数据库、不碰 AI** —— 六个检测/规划分支能在无 IO 下端到端穷举。

### 6.2 前端依赖方向

```
scene/evolutionAdapter.ts
  → types/evolution.ts           （五态枚举 + 六操作枚举，camelCase）
  → scene/assembly.ts            （assemblePartial，结构增量）
  → scene/objectRegistry.ts      （业务 sceneObjectId，非 three uuid）
  → scene/materialTheme.ts       （statusVisual 五态 → 材质参数）

api/evolution.ts → api/client.ts（apiGet 读 / apiWrite 写，写后失效 /api/v1/evolution 前缀）
```

`createEvolutionVisualStore` 与 `navigation/navigationStore.ts` **同构**：都是 `useSyncExternalStore` 旁路，不进 React Context。两者互不 import。

### 6.3 高频改动的最小读取集（M5.6 增补）

| 要改的东西 | 只读这些 | 跳过这些 |
|---|---|---|
| 知识变化检测口径 | `evolution/detectors.py` + `test_evolution.py` 的 e01 组 | 学习检测 / 执行器 / 前端 |
| 学习五态判定 | `evolution/learning_detector.py` + `test_evolution_e2e.py` 的 `test_s06b_classify_states_are_monotonic` | 知识检测 / 前端渲染 |
| 操作排序与校验规则 | `evolution/planner.py` + `test_evolution.py` 的 e03 组 | 检测器 / 事务 |
| 执行器事务与幂等 | `evolution/service.py` 的 `_execute_pg` / `execute` + `evolution/repository.py` + `test_evolution.py` 的 e04/e09 | 纯函数层 |
| 版本与回滚语义 | `evolution/service.py` 的 `rollback` / `_rollback_pg` / `history` / `compare` + `test_evolution.py` 的 e05/e06 | 检测 / 规划 |
| 演化端点 | `api/v1/endpoints/evolution.py` + `deps_evolution.py` + `api/evolution.ts` + `docs/05-api.md` | 领域算法 |
| 五态视觉投影（前端） | `scene/evolutionAdapter.ts` 的 `applyVisualStates` + `types/evolution.ts` + `evolutionAdapter.test.ts` 的 F1/F4/F4b | 结构增量 / 后端 |
| 结构增量应用（前端） | `scene/evolutionAdapter.ts` 的 `applyStructuralOperations` + `scene/assembly.ts` 的 `assemblePartial` + F2/F3 | 视觉投影 / 后端 |

### 6.4 硬边界（M5.6 增补，不得越界）

- **学习检测器在代码路径上不产结构操作**。`diff_learning_progress` 的每个分支都只返回 `VISUAL_STATE_UPDATE` + `entity_type="visual"`，没有 CREATE/DELETE/RELINK 的分支。想加新视觉态就往五态枚举里加，**不要给学习检测器加结构分支** —— 这是「答错题不删楼」的物理保证（§三 M5.6.2）。
- **演化引擎不写 `learning_*` 表**。`visual_state()` 只读进度做投影，掌握度归 M5.5 的 `submit_attempt`。任何「演化侧顺手改掌握度」的写法都是越界。
- **`node_ref` 映射不到真实建筑时跳过，不建楼**。`project_visual_states` 只投影 `trace_index` 里 `sb-` 前缀的条目；`applyVisualStates` 对未知 `buildingId` 记 `skipped` 而**不新增对象**。
- **执行器必须三件套齐全**：`unit_of_work` + `pg_advisory_xact_lock` + CAS 条件更新。锁解决并发进入，CAS 解决「锁住后仍读旧版本」，UoW 解决半截写入。**不要把 `_execute_pg` 拆成多个短事务**（M5.5 的 `save_progress` + `create_attempt` 两次独立事务就是反面教材）。
- **`prepare()` 与 `execute()` 共用 `(run_id, seq)`**：`prepare` 落 `version=0` 占位，`execute` 必须在 `add_operations` 前调 `repository.delete_operations_for_run()`。内存 store 的同键覆盖会掩盖漏写，只有 PG 会撞 `uq_evolution_operation_run_seq` —— 改这里必须跑 PG 专项。
- **`EvolutionWriterDep` 不是装饰**：生产环境 `identity.authenticated=False` 直接 403 `EVOLUTION_AUTH_REQUIRED`。`detect/learning` 与 `visual-state` 虽然不落库也算写端点（它们处理用户学习数据）。
- **`body.owner` 只作来源校验**：端点用认证身份的 owner，与 body 不一致返回 403 `EVOLUTION_FORBIDDEN`。绝不按 body 归属落库。
- **回滚幂等键含 `current`**：`rollback:{owner}:{world_id}:{target}:{current}`。同一目标在不同 current 下再回滚是**新的合法回滚**（版本继续前进）。把它当成「重复请求」去改，会破坏 §三 M5.6.5「回滚作为新版本追加」。
- **`evolutionAdapter.ts` 不 import `three`**：只碰类型与纯数据，`applyVisualStates` 返回新的 scene 对象而非改 Three 实例 —— 这条也保证适配器能在 jsdom 下测试。
