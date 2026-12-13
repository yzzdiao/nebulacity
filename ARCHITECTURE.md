# ARCHITECTURE — 分层、调用关系与业务流程入口

> **职责唯一**：只记分层边界、关键调用链、编排流程与决策原因。数据结构去 `DATA_MODEL.md`，依赖矩阵去 `MODULE_DEPENDENCIES.md`，细节去 `docs/01-architecture.md`。
> 不复制源码，只记入口位置与调用关系。

---

## 1. 两条主线

```
M4 知识生产链：采集(acquisition) → 计划(knowledge_plans) → 图谱(knowledge_graph)
M5 世界生成链：图谱版本(snapshot) → 规划(world_planning) → 蓝图(world) → 前端 Adapter → SceneCanvas
```

两条线**单向**：M5 只读 M4 的已提交版本，绝不写知识层。

> **M5.6 追加第三条链（演化链）**：`知识与学习状态变化 → 检测(evolution.detectors / learning_detector) → 规划(planner) → 校验 → 执行(单事务 CAS) → 版本与历史(evolution_history) → 前端 Visual Adapter`。
> 这条链**只读**前两条链的产物（图谱快照、布局结果、学习进度），写的是自己的 `evolution_*` 三表与 `worlds.current_evolution_version`。核心分离：**知识变化驱动结构变化，学习状态变化只驱动视觉表现**。

## 2. 后端分层（Controller / Service / Repository）

| 层 | 位置 | 规则 |
|---|---|---|
| Controller | `backend/app/api/v1/endpoints/*.py` | 只做 DTO 与 `_translate(exc)`，**业务逻辑不进 Router** |
| DI | `backend/app/api/v1/deps_*.py` | 用 `Annotated[T, Depends(f)]` 注入，禁在业务函数体内直调 `get_xxx()` |
| Service | `backend/app/{knowledge_plans,knowledge_graph,world,world_planning,acquisition}/service.py` | 编排业务，**不开事务**；跨短事务由 Store 层承担 |
| Store | `.../store.py`（Protocol + InMemory）/ `.../pg_store.py`（PG 实现） | 每次调用一个短事务；只 flush 不 commit 由 Repository 完成 |
| Repository | `.../repository.py` | SQLAlchemy 查询；`pg_advisory_xact_lock` 做幂等锁 |

**为什么 Store 每次调用短事务**：一次规划含 3 次模型外呼，几十秒；长事务会占连接与行锁。布局计算在前、落库在后，写一次就完。

## 3. 关键编排流程（入口 → 调用关系）

### 3.1 M5.2 世界规划（九步，`world_planning/service.py:211 generate()`）
```
_load_graph_version()         只读 graph_versions，绝不读 graph_drafts
→ build_context()             图谱快照 → PlanningContext（复算度数/域/关系摘要）
→ plan_clusters()             AI 建议 + Python 修复（剔非法→去重→切巨簇→补漏）
→ plan_districts()            Python 按 domain_id 划界，AI 建议只投命名票
→ plan_buildings()            AI 建议是「改进」不是「覆盖」，漏节点进最少成员楼
→ plan_spatial_relations()    六关系查表，零 LLM，skipped 全部记录
→ validate_plan()             十二项校验，coverage 必须 1.0
→ assemble_from_plan()        复用 M5.1 build_layout，产出 WorldBlueprint
→ store.confirm()             校验通过才生成，一次事务五件事，已确认幂等短路
```

**AI/规则分离**：三阶段 AI 失败降级为规则，`ai_participated=False`；结构错误（重复归属、悬空引用、覆盖不足）直接失败，不重试。

### 3.1b M5.3 空间布局（九步，`layout/service.py:104 generate()`）
```
planning_store.get()          只读 M5.2 草稿（跨 owner 404）
→ _checksum_of_content()      规范 JSON 的 sha256（不是 model_dump_json sort_keys）
→ _load_result(previous)      可选基线，用于增量 diff
→ engine.generate()           九步：坐标契约→城区→建筑→碰撞解算→道路→二次碰撞
                              →质量+温和优化→指纹与版本→校验组装
→ store.ensure_run()          幂等：同 (owner,draft_id,config) 复用同一 slug
→ 同 checksum 且 !regenerate  → 短路返回 reused=true / stored=false
→ store.save_result()         版本 +1，乐观锁 expected_version
→ engine.diff()               与基线比 added/removed/kept/moved/reshaped
```
**纯计算 + 持久化两层**：`engine` 是纯函数（不开事务、不写库、不写几何以外的东西），`service` 只管幂等/版本/乐观锁。**依赖图里没有 `AIService`** —— 布局阶段不允许出现模型，坐标必须可复现。

对外身份用 store 的 slug（`lay-<hash(owner+draft_id+config)>`），**不是** `result.layout_id`（几何内容哈希）：两者混用会让 `GET /layouts/{id}` 查不到库。

### 3.1c M5.5 学习闭环（提交答题一条链，`learning/service.py:696 submit_attempt()`）
```
find_attempt(attempt_id, owner)  命中 → _replay() 原样返回：不调模型、不改掌握度（幂等唯一保证点）
→ get_question(question_id)      题与 node_ref 不匹配 → 422；多选题空答案 → 422
→ _evaluate()                    多选走 rubric.auto_grade_choice（不调 AI）
                                 其余走 AI 只取每维度 met/partial/missed + 证据摘录
                                 模型失败/维度为空 → prompts.local_grading 词面兜底
→ rubric.evaluate()              后端按模板权重算总分；mustHit 未命中封顶 0.4
→ _recent_scores()               最近 8 次已评分成绩（倒序加权，越近权重越大）
→ mastery.compute_mastery()      evidence × volume + prior × (1-volume)，再乘复习一致性
→ scheduler.plan_review()        SM-2 变体：质量分 → ease → 间隔 → 优先级 → 风险 → 逐条 reasons
→ store.save_progress()          一次整行写：计数/掌握度/复习计划同事务
→ store.create_attempt()         写答题记录，evaluation + review_snapshot 一并留档
```
**掌握度里没有时长**：`MasteryInput` 类型上就没有 `duration` 字段，学习时长只在 `ProgressRecord.learning_duration_ms` 累加并展示 —— §七 第 1 条不靠自觉，靠类型系统挡住。

**分数不是模型给的**：`GRADING_SYSTEM` 明写「你只判定维度，不给总分」；总分只能由 `rubric.evaluate()` 按 `RUBRIC_TEMPLATES` 里写死的权重算。模型不可用时 `local_grading()` 按关键点词面匹配给 met/partial/missed，同一份答案任何时候重算结果一致，可申诉。

**幂等在模型调用之前**：`find_attempt` 是 `submit_attempt` 的第一个动作。重复提交直接重放首次结果（`replayed=True`），`attemptCount` 与 `learningDurationMs` 都不变 —— 网络重试不会把「答了 1 次」变成「答了 3 次」。

### 3.1d M5.6 世界演化（一次完整演化，`evolution/service.py`）
```
detect_knowledge()   diff_graph_snapshots(纯函数) + diff_layouts_for_evolution → ChangeSet(含 checksum)
detect_learning()    diff_learning_progress(纯函数) → ChangeSet(只含 VISUAL_STATE_UPDATE)
→ plan_changes()     六类操作排序 DELETE→CREATE→RELINK→REPOSITION→UPDATE→VISUAL_STATE_UPDATE
→ validate_plan()    五项 error + 两项 warning；有 error 则 prepare 直接 422
→ prepare()          idempotency_key_for(owner,world,base_version,checksum) → ensure_run(detected)
                     + add_operations(version=0 占位)
→ execute()          ① status=="applied" → 直接 replay（幂等短路，不推进版本）
                     ② 请求 base_version 必须等于 record.base_version
                     ③ current_version 必须等于 base_version
                     ④ 进单事务（PG）：
                        pg_advisory_xact_lock(owner,world_id)
                        → get_world(必存在)
                        → UPDATE worlds SET current_evolution_version=target
                             WHERE id=? AND current_evolution_version=base_version
                             rowcount!=1 ⇒ 409 版本冲突
                        → delete_operations_for_run(清 version=0 占位)
                        → add_operations(version=target) + add_history(evolve,success)
                        → update_run(applied)
→ rollback(target)   0 <= target < current → 写 current+1 新版本 + history(rollback)
                     原 evolve 历史保留（追加不删除）
```
**三类版本号不可混用**：`revision`（行级乐观锁）/ `current_blueprint_version`（结构第几版）/ `current_evolution_version`（世界第几次变化）。混用会让「回滚到蓝图 v2」与「回滚到演化 v3」产生歧义。

**学习态永远不写回结构**：`diff_learning_progress` 的每个分支只产 `VISUAL_STATE_UPDATE` + `entity_type="visual"`，代码路径上不存在 CREATE/DELETE —— 「答错题不删楼」是物理保证，不是约定。

**为什么锁 + CAS 都要**：锁解决「两个请求同时进入」，CAS 解决「拿到锁后仍读到旧版本」。只做锁，在跨进程连接池下仍可能覆盖；只做 CAS，并发冲突会变成高频 409 噪音。

### 3.2 M5.1 蓝图生成（`world/service.py:151 generate()`）
```
get_version() → world_id_for() → ensure_world() → load_objects() 建 previous_index
→ assemble_blueprint() → save_blueprint() → object_index_of() → sync_objects()
→ bind_graph_nodes() → diff_against()
```
`GraphVersionSource` Protocol **只声明 `get_version`/`list_versions`**——从类型面让「不写知识层」成为编译期约束，不靠自觉。

### 3.3 M4.4 图谱提交（`knowledge_graph/service.py`）
```
create_draft → 多阶段 AI 生成 → validate → commit_draft_atomic()
```
提交时 `clear_graph_nodes` 全删再重建 → 这是 M5.1 `world_objects.graph_node_id` 必须用 `ON DELETE SET NULL` 的原因（用 RESTRICT 会卡死正常提交流程）。

## 4. 前端数据流（Adapter 边界）

```
api/world.ts ──→ data/blueprintAdapter.ts ──→ state/CityDataContext.tsx ──→ engine/SceneCanvas.tsx
                    ↑ 唯一允许把 Blueprint 转成渲染结构的地方

api/layouts.ts ──→ scene/adapter.ts ──→ scene/assembly.ts ──→ RenderSceneData
                                          ↑ 唯一允许把 SpatialLayoutResult 转成渲染数据的地方
                                       → state/useAssembledScene.ts → App.tsx → engine/SceneCanvas.tsx（dataSource='assembled-layout'）
                                                                              → engine/scene/AssembledCity.tsx → Mesh
```

- `blueprint.ts` / `layout.ts` 只定义 `{x,z}` + `height` 标量，**无 Three.js 类型、无 Mesh 参数、GLB 资产用 `AssetReference` 引用**。
- **M5.4 第一次动前端**，但动的是「引擎旁边加一层装配层」，不是重写引擎：`SceneCanvas` 只多一个 `dataSource` 开关（默认 `'static-city'`）；`BuildingInstance` 只多两个可选 props（`businessId` / `businessDistrictId`，不传时 `userData` 与 M2 一致）；`CameraRig` / `InteriorScene` / `DeepSpace` / `CityProps` / `RoadNetwork` / `PerfGovernor` 一行未改。
- **四层职责分界**：`api/` 只做 HTTP；`scene/adapter.ts` 只做 DTO → 领域数据；`scene/assembly.ts` 只做领域数据 → `RenderSceneData`（不 import three）；`engine/scene/*` 只把 `RenderSceneData` 画出来（不发 HTTP、`useFrame` 不 setState）。
- 静态 33 栋城市仍由 `data/cityData.ts` 生成，是**默认与回退**路径；装配失败自动 `setDataSource('static-city')`，不白屏。

### 4.1 M5.4 装配流程（`scene/assembly.ts:assembleScene`，七步）
```
isCompatibleLayout / hasUsableCoordinateContract   主版本不符或坐标契约不是 y-up/xz 平面 → 明确拒绝
→ 城区按 orderIndex 排序                            districtToSceneObject（raycastable:false，不挡建筑点击）
→ 建筑按 buildingId 排序                            selectBuildingAsset（精确映射→打分→程序化兜底）
                                                     + hero 判定（importance 最高，平手取离区中心最近）
                                                     + 主题推导（themeOverride > asset 材质 > 类型默认）
→ 道路按 routeId 排序                               selectRouteAsset（缺失则记 warning 跳过，不整城失败）
→ 透传 layout.metadata.warnings + unresolvedCount   布局层的警告一条不吞
→ createSceneObjectRegistry                        业务 ID：building:sb-x / district:sd-x / route:sr-x
→ diffScene + SceneVersion                         六段指纹，未变对象原样复用
```
**为什么装配层不 import three**：装配是纯数据变换，能在 Node/jsdom 下直接跑测试（当前 40 项就是这样跑的），也让「数据对不对」与「画得好不好」可以分开验证。

### 4.2 M5.6 视觉演化通道（`scene/evolutionAdapter.ts`，两条独立入口）

```
视觉态（学习驱动）：
POST /evolution/visual-state ──→ applyVisualStates(scene, response)
                                   只改受影响建筑 renderParams（五态）
                                   未变对象保持原引用；failed 降级 not-started
                                   未知 buildingId 记 skipped，不建楼
                                 ──→ createEvolutionVisualStore（useSyncExternalStore 旁路）
                                 ──→ R3F 按 renderParams 走 statusVisual 五态

结构态（知识驱动）：
detect → prepare → execute ──→ applyStructuralOperations(scene, nextLayout, operations, registry)
                                   只走 CREATE/UPDATE/DELETE/RELINK/REPOSITION
                                   VISUAL_STATE_UPDATE 与 entityType==='visual' 一律忽略并计数
                                 ──→ assemblePartial 局部替换受影响实体
```

**两条入口互不调用**：视觉态入口不产结构操作，结构入口不碰视觉字段。这是 M5.6.2「学习变化不写结构」在前端的对应实现。

**不重建 Canvas、不动相机**：`applyVisualStates` 返回新的 scene 数据对象（不改 Three 实例），`SceneCanvas` / `CameraRig` 一行未改；`createEvolutionVisualStore` 同 `version` 不通知，避免无意义重渲染。

## 5. 关键技术决策与原因

| 决策 | 原因 |
|---|---|
| 规划草稿与蓝图两个契约 | 审的是语义意图，不是几何；合并会让审核变成审核第 37 栋楼多高 |
| AI 只出建议层，不碰坐标/ID/连接形态 | 模型出坐标不可复现；ID 由 `stable_id(sha256[:12])` 派生；连接形态查表 |
| 校验判据设在事实层 | 判「baseline 与 planned 的差集」而非「字符串格式」，避免格式全对却漏节点 |
| owner 用 String 非 FK | 用户表只有 seed；M5 才做登录，设 FK 会让未登录流程 500 |
| 规划失败不阻断 | 建议可缺、结构不可缺；外部 provider 失败不该绑架系统可用性 |
| 布局层零 AI 依赖 | 坐标必须可复现；`deps_layout` 刻意不注入 `AIService`，从依赖图排除而不是靠自觉 |
| 对外 `layoutId` 用 store slug | 几何哈希与存储键是两个身份；混用必然 404（实测 6 个用例同根） |
| 道路不可达记 `skipped` 不画直线 | 直线会让「语义有关系」看起来「物理连通」，欺骗验收 |
| 碰撞用 Uniform Grid 分桶 | 1000 栋实测把 499,500 对压到 51,614 对（省约 90%） |
| 装配层不 import three | 纯数据变换可在 Node 下测（40 项不依赖浏览器）；「数据对」与「画得好」分开验证 |
| 资产全是程序化占位 | 没有真实 GLB 时不假装有；加载器能力用 mock loader 测，URI 留 `null` 而不是编造路径 |
| 缺资产不阻塞整城 | 单栋楼找不到模型 → 程序化兜底 + 记 warning；`assetReport.fallbackCount` 如实报告 |
| 主题只改四个 glow 槽位 | `body`/`glass`/`metal`/`trim`/`ground` 全城共用，改一次全城变色；只动 emissive 不重建材质，避免 shader 重编译 |
| 业务 ID 不用 three.js UUID | UUID 每次 mount 都变，不能当数据主键；`sceneObjectIdFor()` 由实体类型 + 领域 ID 派生，跨会话稳定 |
| DPR 只由 `PerfGovernor` 管 | 曾经 drei 的 `AdaptiveDpr` 与它并存互相打架；M5.4 的 `ScenePerfBridge` 只读 `gl.info.render`，不碰 dpr |
| 装配层默认关闭 | `dataSource` 默认 `'static-city'`；不改默认值才能保证 M2 行为零变化，也才能把新旧路径并排比对 |
| 新建 `learning_progress` 不复用 `learning_records` | 后者 `user_id` 是 `users.id` FK UUID，与 owner 字符串体系不通；放宽会破坏 M3 约束语义，强行插会 FK 违反。代价是同一语义两张表，旧表保持只读派生 |
| 掌握度算法在类型上排除时长 | `MasteryInput` 无 `duration` 字段 —— 「不把阅读时长当掌握度」靠类型挡住，不靠代码评审 |
| 分数只由 `rubric.evaluate()` 算 | LLM 只判维度给证据；权重写死在 `RUBRIC_TEMPLATES`。否则模型一句话就能改掌握度，无法申诉 |
| 幂等检查放在调模型之前 | `find_attempt` 是 `submit_attempt` 第一步；重复提交连一次模型调用都不产生，也不改掌握度 |
| 房间层从 M5.2 草稿派生 | M5.3 的 `SpatialLayoutResult.buildings[]` 只有 11 字段、无 rooms；把房间塞进去会改已验收契约。改为只读 `room_groups` 派生，布局层零改动 |
| 导航态与学习态两套 store | 镜头高频变化不能触发学习面板重渲染；`navigationStore` 只在 location/history/route/routeIndex 四个引用变化时广播 |
| `learningVisual()` 唯一五态入口 | 三处面板各自判状态必然漂移；一个纯函数 + 一组测试锁住语义 |
| `recall_attempts` 唯一键 `(owner, attempt_id)` | 全局唯一会让两个用户生成同名 `attemptId` 时撞 `UniqueViolation` 500 —— 违反用户隔离（实测发现并修） |
| 演化引擎不写 `learning_*` 表 | 学习进度归 M5.5；演化只做投影。写回会让「世界演化」变成改掌握度的后门，破坏两条链路隔离 |
| 演化用独立 `current_evolution_version` | 蓝图版本描述「结构定义第几版」，演化版本描述「世界第几次变化」；节奏不同（一次演化可能只改视觉不动结构），混用会让回滚语义歧义 |
| 回滚是追加不是删除 | 历史表 `uq_evolution_history_version` 保证一版本一行；删历史会让审计链断裂，也无法回答「这栋楼什么时候出现又消失」 |
| 回滚幂等键含 `current` | 同一目标在不同 `current` 下再回滚是新的合法回滚（版本继续前进）；只认 `target` 会把正常回滚误判为重复请求 |
| 执行器锁 + CAS 双保险 | 锁管并发进入，CAS 管「锁住后仍读旧版本」；单靠锁在跨进程连接池下仍可能覆盖 |
| `prepare` 与 `execute` 共用 `(run_id, seq)` | `prepare` 落 `version=0` 占位是幂等审计需要；`execute` 必须先删占位再插目标版本 —— 内存 store 同键覆盖掩盖了这点，只有 PG 撞 `uq_evolution_operation_run_seq`（实测发现并修） |
| 学习检测器产 camelCase、校验器需兼容 | 出站模型是 camelCase（`visualState`），校验器原只读 snake（`visual_state`）→ 学习计划全部 `INVALID_VISUAL_STATE`（实测发现并修） |
| `EvolutionWriterDep` 覆盖 detect/visual-state | 两者虽不落库但处理用户学习数据；匿名 header 自称 owner 就能探测他人掌握度。写端点判据是「是否处理私有数据」，不是「是否写库」 |

## 6. 详细版位置

- 后端分层与接口：`docs/01-architecture.md` §14（M4.5）/ §15（M5.2）/ §16（M5.3）/ §17（M5.5）/ §18（M5.6）
- 前端装配层：`M5.4-DELIVERY.md` §2（九模块职责表）/ §4（接线路径）
- 前端学习层：`M5.5-DELIVERY.md` §3（八模块职责表）/ §5（接线路径与五态语义）
- 演化引擎：`M5.6-DELIVERY.md` §2（六模块职责）/ §7（六个真缺陷）
- AI 工作流：`docs/06-ai-workflow.md` §13
- API 端点明细：`docs/05-api.md` §8/§9/§10/§11/§12/§13
- 3D 视觉规范：`docs/03-3d-world-spec.md` §12
- 布局交付报告：`M5.3-DELIVERY.md`
- 学习闭环交付报告：`M5.5-DELIVERY.md`
- 演化交付报告：`M5.6-DELIVERY.md`
