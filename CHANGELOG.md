# CHANGELOG — 变更时间线（倒序）

> **职责唯一**：只记「什么时候发生了什么变更」。当前状态去 `CURRENT_STATUS.md`，决策原因去 `ARCHITECTURE.md`。
> 只保留里程碑级条目，逐任务流水进 `tasks/handoffs/`。

---

## 2026-12-08 — M-Efficiency.2 PART 0：DeepSeek Agent Efficiency Protocol 落规范

- **仅改** `DEVELOPMENT_RULES.md`；不改业务功能、数据库、M1–M5.2 代码。
- §1 增 L0–L3 四层上下文表、先理解再修改硬门、无效循环断路（两次失败断路）。
- §4 增 PLAN→IMPLEMENT→VERIFY→HANDOFF 四阶段门（每门有出门证据，VERIFY 不可跳过）。
- §6 增 Token 输出控制六项、八项观测指标（无计数器标 `unavailable`）、模型/任务分配策略。
- **观测读数**：Input 405.22M 累计 / 本会话 208,119；Output 3.89M；Cache 390.68M（hit 96.4%）；Tool Calls / Files Read / Total Duration / Retry Count `unavailable`。节省比例「无法测量」（无对照基线）。

## 2026-12-08 — M-Efficiency.1：AI Development OS 初始化

- **新增** 7 份项目知识库文档：`PROJECT_BRAIN.md` / `ARCHITECTURE.md` / `DATA_MODEL.md` / `MODULE_DEPENDENCIES.md` / `DEVELOPMENT_RULES.md` / `CURRENT_STATUS.md` / `CHANGELOG.md`（本文件）。
- **新增** `tasks/` 任务体系（模板 + M5.3 拆分任务卡 + 交接报告模板）。
- **不改** 任何业务功能、数据库结构、M1–M5.2 代码；无新微服务。
- **审计取证**（一次性脚本，非逐文件读取）：HEAD `cbb3bfa` / 326 tracked files / 25 表 / 56 路由 / 6 支迁移链 / 12 测试文件 251 用例 / 前端约 5,992 行。
- **验证**：本次只建规范，`compileall`/`pytest` 沿用 2026-12-08 起点实测（251 passed，见 `CURRENT_STATUS.md`）；Token 节省比例无法测量（缺对照基线）。

## 2026-12-08 — M5.2 世界规划器交付（HEAD `cbb3bfa`）

- 新增 `world_planning/` 15 文件 5,682 行 + `models/world_planning.py`（2 表）+ API 9 端点 + migration `b7d3e9f24a15`。
- 新增 `M5.2-DELIVERY.md` / `M5.2-INTERVIEW-REVIEW.md` / `M5.2-PLAN.md`。
- 实测：专项 25 passed、全量 **251 passed**、双库迁移往返 EXIT 0；路由 47→56、表 23→25。
- 修的真 bug：PATCH 键名 camelCase vs snake_case；Mock 伪装 AI（`ai_participated`）；`RelationView.slug` 命名；`GraphVersionSource` runtime_checkable。

## 2026-12-07 — M5.1 世界蓝图交付（HEAD `88bb089`）

- 新增 `world/` 10 文件 + `models/world.py`（3 表）+ API 8 端点 + migration `8f21c4d7ab90`。
- 新增 `M5.1-DESIGN.md` + `docs/m5.1-blueprint-sample.json`。
- 实测：专项 25 passed、全量 226 passed、`tsc` 0 error；路由 39→47、表 20→23。
- 修的真 bug：坐标量化零头、碰撞解算参数、`_pick_hubs` 层级塌缩、store 解包变量名、裸 dict 响应模型、未实现布局策略静默退化。

## 2026-12-06 — M4.5 持久化加固（HEAD `6741394`）

- M4.1–M4.4 数据底座从进程内存换成 PostgreSQL；15 项 PG 集成测试；Alembic 真 bug（`downgrade` 漏 drop `groundings`）。
- 固化「省时硬规则」到 `~/.dsh/AGENTS.md`。

## 2026-12-05 — M4.1–M4.4 知识生产链（HEAD `dcee346`）

- AI 能力层、知识计划、采集引擎、知识图谱；56+31+26+24 项用例。

## 起步 — M1–M3.3 原型（HEAD `d5b81d8`）

- 3D 记忆城市原型：33 栋静态城市、`SceneCanvas` / `BuildingInstance` / `InteriorScene` / `CameraRig`、4 区 72 知识节点。
