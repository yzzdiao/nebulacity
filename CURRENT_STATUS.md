# CURRENT_STATUS — 当前状态快照

> **职责唯一**：记录「此刻」的验证状态、已知限制与下一步。只保留最新事实，历史流水进 `CHANGELOG.md`。
> 最后更新：2026-12-12（M5.6 世界演化引擎交付）

---

## 1. 工作区与版本

| 项 | 实测值 | 取证方式 |
|---|---|---|
| Git HEAD | `f302002`（M5.3–M5.5 代码总结与推送） | `git rev-parse --short HEAD` |
| 分支 | `main` | `git branch --show-current` |
| tracked files | 423 | `git ls-files \| Measure-Object` |
| 审计时未跟踪 | `M5.6.md` / `M5.7.md` / `M5.6-DELIVERY.md` / `REVIEW-ENTERPRISE-AND-CURRICULUM.md` / `course/` / `docs/INTERVIEW-QA-REVIEW.md` / `docs/demo_A01_basics.py` / `docs/demo_L01_config.py` / evolution 源码与测试 | `git status --porcelain` |
| 后端编译 | `compileall -q app/evolution app/models/...` EXIT 0 | 2026-12-12 实测 |
| 后端全量测试（mock） | **339 passed / 0 failed / 0 error / 0 skip / 17.700s** | `pytest -q --junitxml` |
| 后端演化专项（PG） | **24 passed / 0 failed / 0 error / 0 skip** | `$env:REPOSITORY_BACKEND="postgres"` 同命令内 |
| 后端全量测试（PG） | 339 中 **21 failed** —— 全部既有 mock 专用夹具串扰，与 M5.6 无关，见 §4 | 同上 |
| 前端类型检查 | `npx tsc --noEmit` 0 error | 2026-12-12 实测 |
| 前端测试 | **65 passed / 0 failed**（4 文件，3.96s） | `npx vitest run` |
| 前端构建 | `vite build` EXIT 0，1,261.59 kB / gzip 388.60 kB，9.74s | 2026-12-12 实测 |
| API 路由 | `/api/v1` 共 **88**，其中 `/evolution` **11**（其余：learning 12 / layouts 9 / knowledge-graphs 9 / world-planning 9 / knowledge-plans 8 / worlds 8 / acquisition-jobs 7 / ai 3 / cities 3 / buildings 2 / knowledge 2 / sources 2 / districts 1 / health 1 / knowledge-evidence 1） | 启动 `app.main.app` 实测 |
| 数据库表 | **34**（31 + M5.6 的 3，另含 `alembic_version`） | `Base.metadata.tables` |
| Alembic head | `e7a3b91d2f04`（M5.6 演化三表） | `downgrade -1` → `upgrade head` 往返 EXIT 0 |

> 路由读数口径：`len([r for r in app.routes if r.path.startswith('/api/v1')])` = **88**；`app.routes` 总数 = **93**，差 5 条是非业务内建路由（`/openapi.json` / `/docs` / `/docs/oauth2-redirect` / `/redoc` / 根路径 `/`）。以 88 条业务路由为准。
>
> **口径修正**：M5.5 报告写「路由 65 → 82」，实测 M5.6 前 `app.routes` 里 `/api/v1` 只有 **77** 条。82 是历史累计口径（按新增数相加），77 是当前实测。本轮统一以**实测**为准：77 + 11 = **88**。后续文档不再沿用累加口径。

## 2. 模块与规模（2026-12-12 实测）

**后端 `backend/app/`**（文件数 / 行数）
```
world_planning    15 / 4,606     ← M5.2 规划器
tests             20 / 7,160     ← 18 个 test_*.py（339 个用例）
learning          12 / 3,377     ← M5.5 学习闭环
world             10 / 3,043     ← M5.1 蓝图
acquisition       25 / 2,884
api               31 / 2,871
layout            16 / 2,715
knowledge_plans    9 / 2,482
knowledge_graph   12 / 2,118
evolution         10 / 1,734     ← M5.6 世界演化
models            10 / 1,630
ai                13 / 1,247
repositories       5 /   645
core               7 /   562
schemas           10 /   217
services           7 /   167
data               2 /   222
(top-level)        2 /    54
```

**前端 `apps/web/src/`**（M5.6 后，实测）
```
scene     13 / 3,055   ← 9 模块 + evolutionAdapter + 3 个测试文件
engine    23 / 2,524   ← 含 scene/ 三个接线组件
ui        15 / 1,568   ← 含 ui/learning 七个面板 + learning.test.ts
types      5 / 1,248   ← 含 evolution.ts 217
api       11 /   756   ← 含 evolution.ts 124
data       6 /   747
state      3 /   536
navigation 3 /   292
```
`*.ts/*.tsx` 合计 **82 文件 11,102 行** + `ui/styles.css` **1,651 行** ≈ 12,753 行（M5.5 后 13,815 行的旧口径含 css 与测试，本次按 ts/tsx 与 css 分列）。

## 3. 已验证（VERIFICATION:VERIFIED）

| 阶段 | 结论 | 证据 |
|---|---|---|
| M1–M3 | 原型与静态城市完成 | 33 栋静态城市、`cityData.ts`、`SceneCanvas.tsx` 在盘 |
| M4.1 | AI 能力层 56 项用例 | `test_ai.py` 49 cases |
| M4.2–M4.5 | 知识生产链落 PG + 加固 | `test_knowledge_plans.py` 31 / `test_acquisition.py` 26 / `test_knowledge_graph.py` 24 / `test_persistence.py` 15；双库往返 |
| M5.1 | 世界蓝图可复现可版本化 | `test_world.py` 25 passed；Alembic `8f21c4d7ab90` |
| M5.2 | 规划器可审核可确认 | `test_world_planning.py` 25 passed；Alembic `b7d3e9f24a15` |
| M5.3 | 布局确定性可复现可校验 | `test_layout.py` 21 + `test_layout_persistence.py` 11 = 32 passed；Alembic `c4a91e2f7b08`；双库往返 10 次 EXIT 0；`n=100/500/1000` 性能基准实测 |
| M5.4 | 布局 → 渲染数据装配可复用可增量 | `scene.test.ts` 28 + `scene.wiring.test.ts` 12 = 40 passed；`tsc --noEmit` 0；`vite build` EXIT 0 |
| M5.5 | 学习闭环八模块全量落地 | `test_learning.py` + `test_learning_persistence.py`；`learning.test.ts` 16 项；端到端 15/15 走通 §六 11 条验收；Alembic `d9f2a71c3e60` |
| M5.6 | 世界演化引擎六模块落地，两类变化分离 | `test_evolution.py` 18 + `test_evolution_e2e.py` 6 = **24 passed**（mock 与 PG 各一轮）；后端全量 **339 passed**；`evolutionAdapter.test.ts` 9 项使前端 **65 passed**；`tsc --noEmit` 0；`vite build` EXIT 0；Alembic `e7a3b91d2f04` 往返 EXIT 0；§六 两 E2E 场景全绿 |

## 4. 已实现但未验证 / 未实现（VERIFICATION:UNVERIFIED）

| 项 | 状态 | 说明 |
|---|---|---|
| 真实 GLB 资产加载 | **未验证** | 15 条资产的 `uri` 全为 `null`，几何由 8 个基本体拼出；加载器缓存/超时/重试/释放用 mock loader 测过，**无真实文件可加载** |
| 真实在线 Provider 的规划生成 | **未验证** | 仅 `MockAIProvider` 验证结构化路径；无真实计费端到端用例 |
| Voronoi / Grid / Manual 布局策略 | **未实现** | `layout_strategy` 非 `slot_ring` 一律 422 |
| InstancedMesh 分区加载 | **未实现** | 装配层已产出 `layers.static/dynamic/interactive` 与 LOD 档位，未合并成 InstancedMesh |
| 非 `slot_ring` 的城区布局策略 | **未接入主链** | `GRID`/`ORGANIC`/`CUSTOM` 有实现函数但 `build_layout` 未调用 |
| 布局的垂直/室内路径 | **未实现** | 道路是 2D 网格 A\*（`cell=6.0`）；M5.5 只做「房间作为学习单元」，无室内几何与垂直交通 |
| 装配层的浏览器 E2E | **未实现** | 15 项测试用单元级断言覆盖，**没有真起浏览器跑 CDP** |
| 学习闭环的浏览器 E2E | **未实现** | `test_t17` 用 `TestClient` 走通 12 端点闭环，**没有真起浏览器点面板** |
| 演化闭环的浏览器 E2E | **未实现** | `test_evolution_e2e.py` 是 service 层全链路 + `evolutionAdapter` 纯函数；五态是否真显示成金色脉冲/青色**只有返回值断言，无截图比对** |
| 真实 Provider 的线索/出题/评分 | **未验证** | 三个 AI 路径都在 `MockAIProvider` 下验证，Mock 默认 JSON 对这三个 schema 必然校验失败 → **走本地兜底分支** |
| 掌握度算法的预测效力 | **未验证** | `m5.5.mastery.v1` 是加权正确率 × 样本饱和 × 复习一致性，**没有用真实学习数据回归过** |
| 演化引擎的 AI 规划 | **未实现** | M5.6.3 要求「AI 建议必经校验」，`validate_plan` 五项错误两项警告已就位，但 planner 是纯确定性排序器，**链路零 AI 调用** |
| 演化快照的自动拉取 | **未实现** | `detect/knowledge` 的 `beforeGraph`/`afterGraph` 必须由调用方传入；`GraphStore.get_version()` 形状匹配但未接线 |
| 回滚的逆向重放 | **未实现** | `rollback(target)` 只推进版本号 + 写历史 + 报区间条数，**不实际重放逆向操作**；「世界回到 v0」需后续实现 |
| 前端演化适配器的生产调用 | **未接入** | `applyStructuralOperations` / `applyVisualStates` / `createEvolutionVisualStore` 只有测试调用；`useAssembledScene.ts` 仍每次全量重装配 |
| 视觉五态到材质 | **未接入** | `statusVisual()` 五态写进 `renderParams`，但 `SceneCanvas` / `BuildingInstance` 未消费，`AssembledCity` 未传 `masteryStatus` |
| PG 模式全量测试的 21 项失败 | **既有串扰，未修** | `test_api.py` 10（静态城市 PG 无种子数据）/ `test_knowledge_plans.py` 10（MockAIProvider 单例复用旧 draft）/ `test_m331.py` 1（PG 模式触发 mock 断言）。M5.5 交付时同样存在，按 §八不扩大范围 |
| Token 节省比例 | **无法测量** | 无「优化前后对照」基线，不编造百分比 |
| Tool Calls / Files Read / Total Duration / Retry Count | **unavailable** | DSH 无对应宿主计数器 |

## 5. 已知限制（诚实口径）

1. 布局只有 `slot_ring`；其余三种策略会显式 422，不静默退化。
2. `world_blueprints.blueprint` 是单列 JSONB，大图谱需按 `world_objects` 分区读取。
3. `world_objects` 是蓝图的投影而非真源，依赖同事务 `sync_objects` 保持一致。
4. M5.2 草稿失败会复用同一 slug，历史失败留在 versions 里（当前态被覆盖）。
5. `ai_participated` 默认 false；只有真实 `_ask()` 成功才置 true，Mock 与真实路径严格区分。
6. **M5.4 资产全是程序化占位**（`uri: null`），没有真实 GLB。
7. **装配层与 M2 城区 ID 空间不通**：`sd-xxx`/`sb-xxx` 不是 `DistrictId` 联合；装配模式 `BuildingSpec.districtId` 填占位 `'core'`。
8. **M5.4 默认仍是静态城市**：`dataSource` 默认 `'static-city'`，要看装配结果需显式给 `?layout=lay-xxx` 或 `VITE_LAYOUT_ID`。
9. `layout` 单列 JSONB，>10k 建筑需按 `layout_results` 分版本读。
10. **M5.5 房间层来自 M5.2 草稿而非 M5.3 布局**：`SpatialLayoutResult.buildings[]` 无 `rooms`。草稿缺失时空间图只剩两层，`_load_sources` 只 `logger.info` 降级，不报错。
11. **`learning_records` 与 `learning_progress` 并存**：前者 M3.2 的 `users.id` FK 只读派生，后者 M5.5 的 owner 字符串真实读写。语义重复是刻意的。
12. **掌握度阈值有两套**：`mastery.mastery_level()` 用 `.2/.4/.6/.8`，`service._mastery_level()` 用 `.45/.65/.8/.95`。后者对外，前者供内部参考。
13. **`_replay` 与首次提交的 `verdicts[].label` 不对称**：首次返回 rubric 中文 label，重放返回维度 key。前端按 key 映射，不依赖文案。
14. **M5.6 三个版本号语义不同**：`revision`（行级乐观锁）/ `current_blueprint_version`（结构定义第几版）/ `current_evolution_version`（世界第几次变化）。混用会让「回滚到蓝图 v2」与「回滚到演化 v3」产生歧义。
15. **M5.6 回滚是追加不是删除**：`rollback(target)` 把 `current_evolution_version` 推到 `current+1`、写 `action="rollback"` 历史，原 evolve 记录原样保留。历史表 `uq_evolution_history_version` 保证一版本一行，回滚也占新版本号。
16. **M5.6 回滚幂等键含 `current`**：`rollback:{owner}:{world_id}:{target}:{current}`。同一目标在不同 current 下再回滚是**新的合法回滚**，只有同一 current 重复请求才重放 —— 刻意语义，不是 bug。
17. **`evolution_operations` 无分区无归档**：每次演化按操作数追加行，长期高频演化会线性膨胀，靠 `ix_evolution_operation_owner_world` 覆盖查询。
18. **`compare` 只比操作流水，不做净变化聚合**：同一实体在区间内 CREATE+DELETE 会出两条。要最终态对比需重放全部操作。
19. **演化幂等键含 `checksum`**：上游若改了无关字段（置信度、生成时间）导致 checksum 变，会产生重复 run；`_semantic_node`/`_semantic_relation` 已显式剔除运行期噪声。

## 6. 下一步

- 已完成：M5.6 World Evolution Engine（后端 339 passed mock / 演化专项 PG 24 passed / 前端 65 passed / tsc 0 / build 0 / Alembic 往返 EXIT 0 / §六 两 E2E 场景 6 项全绿）。**等待人工验收，不得自动启动 M5.7。** 交接见 `tasks/handoffs/M5.6.md`，完整报告见 `M5.6-DELIVERY.md`。
- 后续阶段：M5.7（按 `M5.6.md` §八，M5.6 不提前实现）。最可能的两个方向：①把 `applyStructuralOperations` / `applyVisualStates` 接进 `useAssembledScene.ts` 真实渲染入口，让五态在 3D 里可见；②把 `detect/knowledge` 的 before/after 快照接到 `GraphStore.get_version()`，做真实的图谱→布局→演化闭环。
- **每次任务开始读：`PROJECT_BRAIN.md` → 本文件 → 任务卡 → `MODULE_DEPENDENCIES.md`；完成后回写本文件（§1/§3/§4/§6）与 `CHANGELOG.md`，并写交接报告。**
