# CURRENT_STATUS — 当前状态快照

> **职责唯一**：记录「此刻」的验证状态、已知限制与下一步。只保留最新事实，历史流水进 `CHANGELOG.md`。
> 最后更新：2026-12-08（M-Efficiency.2 PART 0 规范落地）

---

## 1. 工作区与版本

| 项 | 实测值 | 取证方式 |
|---|---|---|
| Git HEAD | `cbb3bfa`（M5.2 规划器） | `git rev-parse --short HEAD` |
| 分支 | `main` | `git branch --show-current` |
| tracked files | 326 | `git ls-files \| Measure-Object` |
| 审计时未跟踪 | `M-Efficiency.1.md` / `M-Efficiency.2.md` / `backend/_audit_meff.py` | `git status --porcelain` |
| 编译 | `compileall -q app` EXIT 0 | 2026-12-08 实测 |
| 全量测试 | **251 passed / 0 failed / 0 error / 0 skip / 16.144s** | `pytest -q --junitxml` |
| API 路由 | `/api/v1` 共 **56**（health 1 + cities 3 + districts 1 + buildings 2 + knowledge 2 + ai 3 + knowledge-plans 8 + acquisition-jobs 7 + sources 2 + knowledge-evidence 1 + knowledge-graphs 9 + worlds 8 + world-planning 9） | 启动 `app.main.app` 实测 |
| 数据库表 | **25**（M3.2 的 9 + M4.3 的 3 + M4.4 的 6 + M4.5 的 2 + M5.1 的 3 + M5.2 的 2 + `alembic_version`） | `Base.metadata.tables` |
| Alembic head | `b7d3e9f24a15` | 双库五步往返全 EXIT 0 |
| 前端类型检查 | `npx tsc --noEmit` 0 error | M5.1/M5.2 阶段实测 |

## 2. 模块与规模（2026-12-08 一次性审计，非逐文件读取）

**后端 `backend/app/`**（文件数 / 行数）
```
world_planning    15 / 5,682     ← M5.2 规划器
tests             14 / 5,623     ← 12 个 test_*.py，244 个用例函数（251 个用例）
world             10 / 3,765     ← M5.1 蓝图
acquisition       25 / 3,480
knowledge_plans    9 / 3,145
knowledge_graph   12 / 2,602
api               25 / 2,582
ai                13 / 1,653
models             7 / 1,368
repositories       5 /   822
core               7 /   770
schemas           10 /   314
services           7 /   218
data               2 /   256
(top-level)        2 /    83
```

**前端 `apps/web/src/`**：api 8 / 464 行，data 6 / 861，engine 20 / 2,345，state 1 / 187，types 2 / 547，ui 8 / 1,282，top-level 3 / 306。约 5,992 行。

## 3. 已验证（VERIFICATION:VERIFIED）

| 阶段 | 结论 | 证据 |
|---|---|---|
| M1–M3 | 原型与静态城市完成 | 33 栋静态城市、`cityData.ts`、`SceneCanvas.tsx` 在盘 |
| M4.1 | AI 能力层 56 项用例 | `test_ai.py` 49 cases |
| M4.2–M4.5 | 知识生产链落 PG + 加固 | `test_knowledge_plans.py` 31 / `test_acquisition.py` 26 / `test_knowledge_graph.py` 24 / `test_persistence.py` 15；双库往返 |
| M5.1 | 世界蓝图可复现可版本化 | `test_world.py` 25 passed；23 表→后来 25；Alembic `8f21c4d7ab90` |
| M5.2 | 规划器可审核可确认 | `test_world_planning.py` 25 passed；251 全量；Alembic `b7d3e9f24a15` |

## 4. 已实现但未验证 / 未实现（VERIFICATION:UNVERIFIED）

| 项 | 状态 | 说明 |
|---|---|---|
| 真实在线 Provider 的规划生成 | **未验证** | 25 项里仅 1 项使用 `MockAIProvider` 验证结构化路径；无真实计费端到端用例 |
| Voronoi / Grid / Manual 布局策略 | **未实现** | `layout_strategy` 非 `slot_ring` 一律 422；其余是枚举占位，见 `M5.1-DESIGN.md` |
| 万级节点分区加载 / LOD / InstancedMesh | **未实现** | M5.3/M5.4 性能阶段；当前 `blueprint` 单列 JSONB |
| M5.3 程序化布局引擎 | **未开始** | `M5.3.md` 任务书已读，实现未动 |
| Token 节省比例 | **无法测量** | 本会话 `acp_status` 可报 billed input / cached 等总量，但无「优化前后对照」基线，不编造百分比 |
| Tool Calls / Files Read / Total Duration / Retry Count | **unavailable** | DSH 无对应宿主计数器，按 PART 0 口径标 unavailable |

## 5. 已知限制（诚实口径）

1. 布局只有 `slot_ring`；其余三种策略会显式 422，不静默退化。
2. `world_blueprints.blueprint` 是单列 JSONB，大图谱需按 `world_objects` 分区读取。
3. `world_objects` 是蓝图的投影而非真源，依赖同事务 `sync_objects` 保持一致。
4. M5.2 草稿失败会复用同一 slug，历史失败留在 versions 里（当前态被覆盖）。
5. `ai_participated` 默认 false；只有真实 `_ask()` 成功才置 true，Mock 与真实路径严格区分。

## 6. 下一步

- 当前任务：M-Efficiency.2 PART 0 —— DeepSeek Agent Efficiency Protocol 已落进 `DEVELOPMENT_RULES.md`（§1/§4/§6），交接见 `tasks/handoffs/M-EFF-02.md`。**PART 1–5 未执行**（用户明确限定只执行 PART 0）。
- 后续阶段：M5.3 Procedural Layout Engine，已拆 11 张任务卡，见 `tasks/M5.3/TASKS.md`（依赖顺序 01→02/03→04/05→06→…→11）；按新四阶段门推进。
- **每次任务开始读：`PROJECT_BRAIN.md` → 本文件 → 任务卡 → `MODULE_DEPENDENCIES.md`；完成后回写本文件（§1/§3/§4/§6）与 `CHANGELOG.md`，并写交接报告。**
