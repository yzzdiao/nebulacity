# CURRENT_STATUS — 当前状态快照

> **职责唯一**：记录「此刻」的验证状态、已知限制与下一步。只保留最新事实，历史流水进 `CHANGELOG.md`。
> 最后更新：2026-12-10（M5.5 空间学习交互引擎交付）

---

## 1. 工作区与版本

| 项 | 实测值 | 取证方式 |
|---|---|---|
| Git HEAD | `8e24ea8`（Efficiency 协议文档） | `git rev-parse --short HEAD` |
| 分支 | `main` | `git branch --show-current` |
| tracked files | 343 | `git ls-files \| Measure-Object` |
| 审计时未跟踪 | `M-Efficiency.1.md` / `M-Efficiency.2.md` / `M5.4.md` / `M5.5.md` | `git status --porcelain` |
| 后端编译 | `compileall -q app` EXIT 0 | 2026-12-09 实测 |
| 后端全量测试 | **315 passed / 0 failed / 0 error / 0 skip / 17.991s**（含 PG 容器） | `pytest -q --junitxml` |
| 前端类型检查 | `npx tsc --noEmit` 0 error | 2026-12-09 实测 |
| 前端测试 | **56 passed / 0 failed**（3 文件，4.17s） | `npx vitest run` |
| 前端构建 | `vite build` EXIT 0，758 modules，`index-*.js` 1,261 kB / gzip 388 kB | 2026-12-10 实测 |
| API 路由 | `/api/v1` 共 **82**（M5.4 的 65 + M5.5 学习 12 + 既有计数差） | 启动 `app.main.app` 实测 |
| 数据库表 | **31**（M3.2 的 9 + M4.3 的 3 + M4.4 的 6 + M4.5 的 2 + M5.1 的 3 + M5.2 的 2 + M5.3 的 2 + M5.5 的 4 + `alembic_version` 实为 32） | `Base.metadata.tables` |
| Alembic head | `d9f2a71c3e60`（M5.5 学习四表） | 双库五步往返全 EXIT 0 |

## 2. 模块与规模（2026-12-10 实测）

**后端 `backend/app/`**（文件数 / 行数）
```
layout            16 / 3,192     ← M5.3 布局引擎
world_planning    15 / 5,682     ← M5.2 规划器
tests             18 / 7,891     ← 16 个 test_*.py（315 个用例）
learning          12 / 4,075     ← M5.5 学习闭环
world             10 / 3,765     ← M5.1 蓝图
acquisition       25 / 3,480
knowledge_plans    9 / 3,145
knowledge_graph   12 / 2,602
api               26 / 3,000
ai                13 / 1,653
models             9 / 1,808
repositories       5 /   822
core               7 /   770
schemas           10 /   314
services           7 /   218
data               2 /   256
(top-level)        2 /    83
```

**前端 `apps/web/src/`**（M5.4 后，实测）
```
engine    23 / 2,816   ← 含 scene/ 三个接线组件 437 行
navigation 3 /   372   ← M5.5 导航状态机（纯函数 + 旁路订阅）
ui/learning 7 / 1,137  ← M5.5 六个学习面板 + 共享视觉件
scene     11 / 2,858   ← 9 个模块 1,876 行 + 2 个测试文件 982 行
data       6 /   815
types      3 /   760
api        9 /   482
ui         7 /   374
state      2 /   300
(top-level) 3 /   381
```
约 13,815 行（M5.4 后约 8,586 行，M5.5 净增约 5,229 行）。

## 3. 已验证（VERIFICATION:VERIFIED）

| 阶段 | 结论 | 证据 |
|---|---|---|
| M1–M3 | 原型与静态城市完成 | 33 栋静态城市、`cityData.ts`、`SceneCanvas.tsx` 在盘 |
| M4.1 | AI 能力层 56 项用例 | `test_ai.py` 49 cases |
| M4.2–M4.5 | 知识生产链落 PG + 加固 | `test_knowledge_plans.py` 31 / `test_acquisition.py` 26 / `test_knowledge_graph.py` 24 / `test_persistence.py` 15；双库往返 |
| M5.1 | 世界蓝图可复现可版本化 | `test_world.py` 25 passed；Alembic `8f21c4d7ab90` |
| M5.2 | 规划器可审核可确认 | `test_world_planning.py` 25 passed；251 全量；Alembic `b7d3e9f24a15` |
| M5.3 | 布局确定性可复现可校验 | `test_layout.py` 21 + `test_layout_persistence.py` 11 = 32 passed；283 全量；Alembic `c4a91e2f7b08`；双库往返 10 次 EXIT 0；`n=100/500/1000` 性能基准实测 |
| M5.4 | 布局 → 渲染数据装配可复用可增量 | `scene.test.ts` 28 + `scene.wiring.test.ts` 12 = 40 passed；`tsc --noEmit` 0；`vite build` EXIT 0；后端 283 全量不回归 |
| M5.5 | 学习闭环八模块全量落地 | `test_learning.py` + `test_learning_persistence.py` 使后端 **315 passed**；`learning.test.ts` 16 项使前端 **56 passed**；`tsc --noEmit` 0；`vite build` EXIT 0；端到端 15/15 走通 §六 11 条验收；Alembic `d9f2a71c3e60` |

## 4. 已实现但未验证 / 未实现（VERIFICATION:UNVERIFIED）

| 项 | 状态 | 说明 |
|---|---|---|
| 真实 GLB 资产加载 | **未验证** | 15 条资产的 `uri` 全为 `null`，几何由 8 个基本体拼出；加载器的缓存/超时/重试/释放能力用 mock loader 测过，**无真实文件可加载** |
| 真实在线 Provider 的规划生成 | **未验证** | 25 项里仅 1 项使用 `MockAIProvider` 验证结构化路径；无真实计费端到端用例 |
| Voronoi / Grid / Manual 布局策略 | **未实现** | `layout_strategy` 非 `slot_ring` 一律 422；其余是枚举占位，见 `M5.1-DESIGN.md` |
| InstancedMesh 分区加载 | **未实现** | 装配层已产出 `layers.static/dynamic/interactive` 与 LOD 档位，但未把同类建筑合并成 InstancedMesh；留待后续性能阶段 |
| 非 `slot_ring` 的城区布局策略 | **未接入主链** | `GRID`/`ORGANIC`/`CUSTOM` 有实现函数但 `build_layout` 未调用；`WALL`/`RADIAL` 仅枚举占位 |
| 布局的垂直/室内路径 | **未实现** | 道路是 2D 网格 A\*（`cell=6.0`）；M5.5 只做「房间作为学习单元」，**没有室内几何与垂直交通** |
| 装配层的浏览器 E2E | **未实现** | 15 项测试里「建筑点击高亮镜头聚焦详情面板 E2E」用单元级断言覆盖（`focusPoint` + `buildingSpec`），**没有真起浏览器跑 CDP** |
| 学习闭环的浏览器 E2E | **未实现** | `test_t17` 用 `TestClient` 走通 12 个端点的完整闭环（15 个断言段），但**没有真起浏览器点面板**；前端 16 项是纯函数与状态机单测 |
| 真实 Provider 的线索/出题/评分 | **未验证** | 三个 AI 路径都在 `MockAIProvider` 下验证，且 Mock 的默认 JSON 对这三个 schema 必然校验失败 → **走的是本地兜底分支**；`queue_text` 注入正确形状的成功路径有覆盖，无真实计费端到端用例 |
| 掌握度算法的预测效力 | **未验证** | `m5.5.mastery.v1` 是加权正确率 × 样本饱和 × 复习一致性，**没有用真实学习数据回归过**；无标注数据，无法证明它比随机更准 |
| Token 节省比例 | **无法测量** | 无「优化前后对照」基线，不编造百分比 |
| Tool Calls / Files Read / Total Duration / Retry Count | **unavailable** | DSH 无对应宿主计数器 |

## 5. 已知限制（诚实口径）

1. 布局只有 `slot_ring`；其余三种策略会显式 422，不静默退化。
2. `world_blueprints.blueprint` 是单列 JSONB，大图谱需按 `world_objects` 分区读取。
3. `world_objects` 是蓝图的投影而非真源，依赖同事务 `sync_objects` 保持一致。
4. M5.2 草稿失败会复用同一 slug，历史失败留在 versions 里（当前态被覆盖）。
5. `ai_participated` 默认 false；只有真实 `_ask()` 成功才置 true，Mock 与真实路径严格区分。
6. **M5.4 资产全是程序化占位**（`uri: null`），没有真实 GLB。
7. **装配层与 M2 城区 ID 空间不通**：`sd-xxx`/`sb-xxx` 不是 `DistrictId` 联合；装配模式 `BuildingSpec.districtId` 填占位 `'core'`，城区着色靠 `renderParams.accent`。
8. **M5.4 默认仍是静态城市**：`dataSource` 默认 `'static-city'`，要看装配结果需显式给 `?layout=lay-xxx` 或 `VITE_LAYOUT_ID`；装配失败自动回退。
9. `layout` 单列 JSONB，>10k 建筑需按 `layout_results` 分版本读。
10. **M5.5 房间层来自 M5.2 草稿而非 M5.3 布局**：`SpatialLayoutResult.buildings[]` 只有 11 个字段、没有 `rooms`；房间名与 `node_refs` 只在 `PlanningDraftContent.buildings[].room_groups`。所以草稿被删或 `room_groups` 为空时，空间图只剩城区+建筑两层（`_load_sources` 只 `logger.info` 降级，不报错）。
11. **`learning_records` 与 `learning_progress` 并存**：前者是 M3.2 的 `users.id` FK 表（只读派生、无写入端点），后者是 M5.5 的 owner 字符串表（真实读写）。语义重复是刻意的——改前者要放宽 M3 的 FK 与 CHECK，破坏已验收契约。
12. **掌握度阈值有两套**：`mastery.mastery_level()` 用 `.2/.4/.6/.8`，`service._mastery_level()` 用 `.45/.65/.8/.95`。后者对外（`ProgressDTO.masteryLevel`），前者供内部参考。**两套并存是既有事实，未合并**。
13. **`_replay` 与首次提交的 `verdicts[].label` 不对称**：首次提交返回 rubric 中文 label，重放返回维度 key（`core_fact` 这类）。前端按 key 做样式映射，不依赖 label 文案。

## 6. 下一步

- 已完成：M5.5 Spatial Learning Interaction Engine（后端 315 passed / 前端 56 passed / tsc 0 / build 0 / 双库往返 10 步全 EXIT 0 / 端到端 15 段断言走通 §六 11 条验收）。**等待人工验收，不得自动启动 M5.6。**交接见 `tasks/handoffs/M5.5.md`。
- 后续阶段：M5.6 World Evolution Engine（按 `M5.5.md` §七 第 8 条，**M5.5 不提前实现**）。
- **每次任务开始读：`PROJECT_BRAIN.md` → 本文件 → 任务卡 → `MODULE_DEPENDENCIES.md`；完成后回写本文件（§1/§3/§4/§6）与 `CHANGELOG.md`，并写交接报告。**
