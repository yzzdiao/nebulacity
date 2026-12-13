# CHANGELOG — 变更时间线（倒序）

> **职责唯一**：只记「什么时候发生了什么变更」。当前状态去 `CURRENT_STATUS.md`，决策原因去 `ARCHITECTURE.md`。
> 只保留里程碑级条目，逐任务流水进 `tasks/handoffs/`。

---

## 2026-12-13 — M5.6 文档全量同步

- `docs/04-database.md` 新增 §13「M5.6 世界演化三表」：三表分工表、`evolution_runs` 16 列 / `evolution_operations` 15 列 / `evolution_history` 12 列逐列语义、5 索引 4 唯一 13 CHECK 汇总、第 9 支迁移链、**为何不塞 JSONB / 不复用 blueprint 版本表 / 不复用 world_objects 三态**的三方案否决论证。
- `docs/03-3d-world-spec.md` 新增 §14「M5.6 视觉演化」：五态参数表（实测 `materialTheme.ts:220-232`）、`applyVisualStates` 与 `applyStructuralOperations` 分工、旁路 store 契约、与 M5.4 装配层的衔接表；§13.5 的「statusVisual 三态未接真实学习数据」改为「已接，M5.6 扩五态」。
- `docs/02-ui-ux.md` 新增 §11「M5.6 学习态视觉演化」：五态用户可见表现、视觉态 vs 结构变化两个 UI 事件的对照表（**答错题不让楼消失**）、三条 UI 硬边界（未知 ID 不造楼 / 加载失败降级 not-started / 视觉态与主题正交）、五态状态矩阵；原 §11 反模式清单顺延为 §12。
- 根目录 `DATA_MODEL.md` 整体重写：25 → **34 张表**九阶段分组；新增 §1.1 **四个版本计数器对照表**（`revision` / `current_blueprint_version` / `latest_graph_version_no` / `current_evolution_version`）；幂等约束表补 M5.3/M5.5/M5.6 七行（含**作答幂等键是 `(owner,attempt_id)` 不是 `(owner,question_id)`**、演化幂等键含 `base_version`、`ck_evolution_operation_source` 双向约束）；迁移链补到第 9 支 `e7a3b91d2f04`；回滚陷阱补「`downgrade -1` 会删 `current_evolution_version` 列，重 upgrade 得 0 而非原版本号」与 PG 清演化数据顺序。
- `PROJECT_BRAIN.md` 口径修正：`DATA_MODEL.md` 25 → 34 张表、「实测 251 passed」→「实测 339 passed」、一句话状态从「M5.2 完成、M5.3 未开始」改为「M5.6 已交付、等待人工验收，不得自动启动 M5.7」。
- `CURRENT_STATUS.md` 已含 M5.6 全量实测读数（339/24 PG/65 前端/88 路由/34 表/head `e7a3b91d2f04`）+ 21 项 PG 既有串扰归类 + 19 条已知限制。
- README 前序已同步：目录链接、25 张表 → 34 张表、11 条演化端点表、测试 339/65、路由数/阶段规模/路线图。

## 2026-12-12 — M5.6 世界演化引擎交付

- 新增后端 `backend/app/evolution/` 10 文件 1,734 行：`schemas`（六版本常量 / 六枚举 / 稳定 ID / checksum 规范化）/ `detectors`（M5.6.1 图谱+布局 diff）/ `learning_detector`（M5.6.2 五态投影）/ `planner`（M5.6.3 六类操作排序 + 五项错误两项警告校验）/ `store`（协议 + 内存）/ `repository`（advisory lock + CAS 辅助）/ `pg_store` / `service`（438 行编排）/ `exceptions` / `__init__`。
- 新增 3 张表（31 → 34）：`evolution_runs` / `evolution_operations` / `evolution_history`；`worlds` 加 `current_evolution_version` 列；迁移 `e7a3b91d2f04_add_world_evolution_3_tables.py`，`down_revision="d9f2a71c3e60"`。
- 新增 11 条端点（82 → 88 路由）：`/evolution/{runs,runs/{slug},history,compare,version,detect/knowledge,detect/learning,prepare,execute,rollback,visual-state}`；读端点走 `EvolutionOwnerDep`，写端点走 `EvolutionWriterDep`（生产环境 `authenticated=False` 直接 403）。
- 新增前端 4 文件 780 行：`types/evolution.ts` 217 / `api/evolution.ts` 124 / `scene/evolutionAdapter.ts` 239 / `evolutionAdapter.test.ts` 200；`api/client.ts` 的失效前缀从 `LEARNING_CACHE_PREFIXES` 扩为 `WRITE_CACHE_PREFIXES` 并加 `/api/v1/evolution`；`materialTheme.statusVisual` 三态扩五态（新增 `due` / `weak` 与 `pulse` 字段）。
- 核心原则落地：**知识变化驱动结构变化，学习状态变化只驱动视觉表现**。`diff_learning_progress` 代码路径上只产 `VISUAL_STATE_UPDATE`、`entity_type` 恒为 `visual`，没有任何结构操作分支 —— 答错题不会删楼。
- 实测：后端全量 **339 passed / 0 failed / 0 error / 0 skip / 17.700s**；演化专项 mock 与 PG 各 **24 passed**（18 单元 + 6 E2E）；前端 **65 passed**（4 文件）；`tsc --noEmit` 0 error；`vite build` EXIT 0（1,261.59 kB / gzip 388.60 kB）；Alembic `downgrade -1` → `upgrade head` 往返 EXIT 0。
- 修的真 bug（6）：`service` 用 `o.__dict__.copy()` 而 `OperationRecord` 是 `@dataclass(slots=True)` 无 `__dict__`（回滚 100% 崩，改 `asdict`）；`planner.validate_plan` 读 snake_case `visual_state` 而检测器产 camelCase `visualState`（学习演化计划全部 `INVALID_VISUAL_STATE`，链路等于不通）；`prepare()` 的 `version=0` 占位 operations 与 `execute()` 撞 `uq_evolution_operation_run_seq`（内存 store 同键覆盖掩盖，只有 PG 暴露，加 `delete_operations_for_run`）；`pg_store.add_operations` 把 `created_at=''` 写进 DateTime 列；前端夹具用 `objects[0]` 当建筑（实际是 district）；端点 docstring 路由数写错。
- 已知取舍：**回滚是追加不是删除**（`rollback(target)` 把版本推到 `current+1`、写 `action="rollback"` 历史，原 evolve 记录保留，不重放逆向操作）；幂等键含 `current`，同一目标在不同 current 下回滚是新的合法回滚；AI 在演化链路零参与（只有确定性 planner，`validate_plan` 校验器已备但无 AI 生成路径）；前端 `applyStructuralOperations` / `applyVisualStates` 尚无生产调用点，`SceneCanvas` 未消费五态。

## 2026-12-10 — M5.5 空间学习交互引擎交付

- 新增后端 `backend/app/learning/` 12 文件 4,075 行：`schemas`（常量与 dataclass）/ `rubric`（七套评分维度）/ `mastery`（掌握度算法）/ `scheduler`（SM-2 变体）/ `space`（三层空间单元派生）/ `prompts`（提示词 + 本地兜底）/ `store`（协议 + 内存实现）/ `repository` / `pg_store` / `service`（1,129 行编排）/ `dto` / `exceptions`。
- 新增 4 张表（27 → 31）：`learning_progress` / `memory_cues` / `recall_questions` / `recall_attempts`；迁移 `d9f2a71c3e60_add_learning_loop_4_tables.py`，`down_revision="c4a91e2f7b08"`。
- 新增 12 条端点（65 → 82 路由）：`/learning/{space,dashboard,progress,progress/{node},cues/{node},questions/{node},attempts,review-queue}`；`main.py` CORS 补 `PATCH`（线索编辑用）。
- 新增前端 `navigation/`（3 文件 372 行）+ `ui/learning/`（7 文件 1,137 行）+ `state/useLearning.ts` + `api/learning.ts` + `types/learning.ts`；`api/client.ts` 新增 `apiWrite`（POST/PATCH/PUT，写成功后按前缀失效缓存）。
- `KnowledgeDetail.tsx` 末尾「学习进度系统尚未接入」静态提示替换为「进入学习闭环」入口；`App.tsx` 挂载 `LearningPanel`（默认关闭，无 `layoutId` 不出现按钮）；`styles.css` +约 790 行，五态视觉语义集中在 `.learn-state--*`。
- 实测：后端全量 **315 passed / 0 failed / 0 error / 0 skip / 17.991s**；前端 **56 passed**（3 文件）；`tsc --noEmit` 0 error；`vite build` EXIT 0（758 modules，1,261 kB / gzip 388 kB）；端到端脚本 15/15 走通 §六 11 条验收；Alembic 双库往返 EXIT 0。
- 修的真 bug（3）：`recall_attempts` 唯一键原为全局 `attempt_id`，两个用户同名即撞 `UniqueViolation` 500（改 `(owner, attempt_id)`）；`learningVisual()` 把 `nextReviewAt === null` 当「待复习」，刚答完题的节点全部闪脉冲；`navigationStore.emit()` 判据 `next.route !== undefined` 恒真，纯镜头变化也广播。
- 已知取舍：`learning_records`（M3.2）的 `user_id` 是 `users.id` FK UUID，与 owner 字符串体系不通，故新建 `learning_progress`（owner String(64) 无 FK），旧表保持只读派生不动；同一语义两张表，理由写在 `models/learning.py` 模块 docstring。

## 2026-12-09 — M5.4 3D 资产与场景装配引擎交付

- 新增前端装配层 `apps/web/src/scene/` 9 模块 1,876 行 + `engine/scene/` 3 组件 437 行 + `types/layout.ts`(235) + `api/layouts.ts`(47) + `state/useAssembledScene.ts`(123) + 测试 2 文件 982 行。
- 九模块：A 资产注册表 / B 资产选择器 / C 场景装配 / D 对象注册表 / E 主题与光照 / F R3F 适配 / G 异步加载 / H 性能与 LOD / I 版本与增量。
- 新增 `M5.4-DELIVERY.md`、`tasks/handoffs/M5.4.md`；前端首次具备测试基础设施（vitest + jsdom + RTL）。
- 实测：`tsc --noEmit` 0 error；`vitest run` **40 passed**（28 + 12）；`vite build` EXIT 0（745 modules，1,233 kB / gzip 379 kB）；后端全量 **283 passed** 不回归。无新表、无新路由（仍 27 表 / 65 路由 / head `c4a91e2f7b08`）。
- 修的真 bug（3）：`themeSignature()` 无参调用只哈希全局表 → 换主题时 Scene Version 认不出视觉变化；`useAssembledScene` 用几何哈希 `layout.layoutId` 当对外 ID（应为 store slug）；测试夹具 3 处签名/参数错。
- 兼容保证：`dataSource` 默认 `'static-city'`，旧 33 栋静态城市路径逐字保留；资产全为程序化占位（`uri: null`），加载器能力用 mock loader 验证。

## 2026-12-09 — M5.3 程序化布局引擎交付

- 新增 `layout/` 16 文件 3,192 行 + `models/layout.py`（2 表）+ API 9 端点 + migration `c4a91e2f7b08`。
- 新增 `M5.3-DELIVERY.md`、`tasks/handoffs/M5.3.md`；两份测试 `test_layout.py`(21) + `test_layout_persistence.py`(11)。
- 实测：专项 32 passed、全量 **283 passed**、双库迁移往返 10 次 EXIT 0、`tsc` 0 error；路由 56→65、表 25→27。
- 性能基准（真实）：`n=100` placement 5.1ms + collision 13.2ms；`n=500` 20.6 + 243.4ms；`n=1000` 52.7 + 772.9ms。
- 修的真 bug（6）：`_summary` 用几何哈希当对外 ID（`LayoutNotFoundError` 6 用例同根）、`layout_version` 取引擎值不升版、`@dataclass(slots=True)` 无 `__dict__`、`pydantic 2.13` 的 `model_dump_json` 不接 `sort_keys`、ORM/migration 缺 `idempotency_key` 列、`_translate` 只认 `LayoutError` 致草稿不存在返 500。
- 仅 `slot_ring` 纳入主链；道路为 2D 网格 A\*；`layout` 单列 JSONB。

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
