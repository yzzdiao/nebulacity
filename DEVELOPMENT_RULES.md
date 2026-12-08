# DEVELOPMENT_RULES — 开发规则（增量上下文 / 测试 / 交接 / Token）

> **职责唯一**：所有阶段通用的「怎么做」。不记项目状态（去 `CURRENT_STATUS.md`），不记依赖矩阵（去 `MODULE_DEPENDENCIES.md`）。

---

## 1. 增量上下文策略（每次任务开始）

### 1.1 四层上下文（按层加载，不越层扫描）

| 层 | 只含内容 | 本项目落点 |
|---|---|---|
| **L0 项目规则** | 开发规范、技术栈、架构原则 | 本文件 §7 + `~/.dsh/AGENTS.md` + `docs/README.md` |
| **L1 项目索引** | 目录结构、模块职责、依赖关系、核心入口 | `PROJECT_BRAIN.md` / `MODULE_DEPENDENCIES.md` / `ARCHITECTURE.md` |
| **L2 当前任务上下文** | 当前模块直接依赖的文件 | 当前任务卡 `relevant_files` 段 |
| **L3 必要源码细节** | 遇到明确问题时才读的具体实现 | 按 `relevant_files` 定位，不逐文件扫全仓 |

禁止每次任务都扫描整个仓库。已有项目文档优先复用；不为执行任务临时创建大量重复文档。关键依赖信息不足时允许扩大读取，但要在任务卡 `scope` 里写明扩大原因。

### 1.2 先理解，再修改（改已有功能前的硬门）

1. 检查已有架构文档与当前状态（L0/L1）。
2. 检查当前阶段直接依赖的代码（L2）。
3. 明确「已有实现」与「待实现」边界。
4. 制定实施计划并写清 `scope`。
5. **计划明确后才开始编码。**

禁止没有检查现有代码就重新设计已有功能。强制复用清单见 `ARCHITECTURE.md` §7。

### 1.3 避免无效循环（断路规则）

禁止：反复读取没变化的文件 / 反复生成同一份架构方案 / 未发现新问题却重复改代码 / 每次修改都跑全量测试 / 为消除无关警告扩大范围 / 无失败证据反复重构正常代码 / 把简单问题升级成整模块重设计。

**两次失败断路**：同一问题连续两次修复失败 → ①停止盲目修改 ②分析根因 ③提供已尝试方案与失败证据 ④给出新方案 ⑤再继续。

固定启动顺序：
1. 读 `PROJECT_BRAIN.md`
2. 读 `CURRENT_STATUS.md`
3. 读 `tasks/` 中当前任务卡（九字段）
4. 查 `MODULE_DEPENDENCIES.md` 定直接依赖
5. 只读相关源码，不读无关历史文档
6. 已验证且未变模块不重新分析
7. 文档与代码冲突 → **代码为准，当场修文档**
8. 关键依赖信息不足时允许扩大读取，但要在任务卡 `scope` 里说明扩大原因

禁止：每次任务重读 52 份根目录 md、重跑全量审计、重述完整架构。

## 2. 三档测试策略（每次必须说明为什么跑）

| 档 | 命令示例 | 何时跑 | 证据 |
|---|---|---|---|
| **Quick Check** | `compileall -q app` + 当前模块单测 | 每次改完一段代码 | EXIT 0 / junitxml 计数 |
| **Module Check** | `pytest app/tests/test_world.py -q --junitxml` + 直接依赖模块测试 | 完成一个模块、合并前 | 专项 tests/fail/err/skip |
| **Full Audit** | `pytest -q --junitxml` + 双库 Alembic 往返 + `npx tsc --noEmit` | 阶段交付、改了 models/migration/跨模块契约 | 全量计数 + head + tsc |

硬规则：
- **测试未执行不能宣称通过**；**skip 非零必须查因**（多半是 venv 缺依赖被 `skipif` 吞掉）。
- pytest 汇总行在 pwsh 会被吞 → 用 `--junitxml` 读 XML 属性，不看 stdout。
- 绿灯只证明判据通过，不证明语义正确；关键结论要有语义断言。

## 3. 任务体系（tasks/）

每个任务卡九字段，缺一不可：
```
task_id / task_goal / scope / input_dependencies / relevant_files /
expected_output / acceptance_criteria / test_plan / risk_level
```
- 任务尽量独立；预计涉及大量互不相关功能 → 自动拆分。
- 不为省上下文把需独立验证的模块强行合并。
- 每个任务配交接报告模板（见 §5）。

## 4. 统一开发流程（M5.3 起所有阶段照此）

```
读项目索引 → 读当前任务 → 分析直接依赖 → 制定实施计划 → 增量开发
→ 增量测试 → 代码审查 → 更新知识库 → 输出交接报告
```

### 4.1 四阶段门（PLAN → IMPLEMENT → VERIFY → HANDOFF）

每个阶段必须**显式通过门**才进下一阶段，不跨阶段偷跑：

| 阶段 | 进阶段条件 | 出门证据（缺一不可） |
|---|---|---|
| **PLAN** | 已读 L0/L1/L2、已定直接依赖 | 实施计划 + 任务卡 `scope` + 风险等级 |
| **IMPLEMENT** | PLAN 门已过 | 只改 `scope` 内文件；无越界重构；关键实现有注释理由 |
| **VERIFY** | IMPLEMENT 门已过 | 按 §2 选测试档并说明为何；有 junitxml 计数；skip 已查因 |
| **HANDOFF** | VERIFY 门已过 | §5 交接报告七项齐全 + 知识库回写完成 |

门未通过时**停在原地说明卡在哪**，不靠「差不多」推进。VERIFY 失败回到 IMPLEMENT，不允许跳过 VERIFY 直接 HANDOFF。
## 5. 交接机制（任务完成后必做）

更新：`CURRENT_STATUS.md`（§1/§3/§4/§6）、`CHANGELOG.md`（倒序追加）、受影响的 `ARCHITECTURE.md`/`DATA_MODEL.md`/`MODULE_DEPENDENCIES.md`。

交接报告七项（写入 `tasks/handoffs/TASK_ID.md`）：
1. 完成内容　2. 修改文件　3. API 变化　4. 数据模型变化
5. 测试结果（含命令+计数+skip）　6. 未解决问题　7. 下一任务所需上下文

下一任务**直接读交接报告**，不重审全项目。

## 6. Token / 时间优化（已在本项目验证的手段）

| 手段 | 怎么用 | 证据 |
|---|---|---|
| 一次性审计脚本 | 多目录统计写一个 `.py` 跑一次，不逐文件 `read` | 本阶段 `_audit_meff.py` 一次拿到包行数/测试数/表/路由/迁移链 |
| junitxml 读计数 | `pytest --junitxml` 后 `[xml]` 读属性 | 避免 pwsh 吞汇总行反复重跑 |
| 摘要块复用 | 大任务用 `compress` 存结论，后续 `search_context` 精准取 | 本会话把 373.9K 原文压到 9.4K 摘要 |
| 默认关闭接缝 | 新能力用默认参数接入，不传时行为逐字节不变 | M5.1 `semantic_plan=None` |
| 分层测试 | 改聚类只跑聚类测试，不跑全量 | `MODULE_DEPENDENCIES.md` §3 查表 |
| 显式模型 | 响应禁裸 `dict`/`list[dict]`，避免运行期 500 返工 | `WorldObjectSummary` 修复记录 |

### 6.1 Token 输出控制（每次回复只报六项）

1. 改了什么
2. 为什么改
3. 关键实现（只给签名/判据，不贴大段源码）
4. 测试结果（命令 + 计数）
5. 尚存问题
6. 下一步

禁止：每次重复输出完整架构、长篇背景、已确认无误的模块复述。回答要短，证据要全（计数、路径、错误原文）。

### 6.2 八项观测指标（能测才填，不能测标 `unavailable`）

| 指标 | DSH 可测来源 | 本次读数 |
|---|---|---|
| Input Tokens | `acp_cache` grand ledger / `acp_status` billed input | 405.22M 累计 / 本会话 208,119 |
| Output Tokens | `acp_cache` | 3.89M 累计 |
| Cache Tokens | `acp_cache`（hit 96.4% HEALTHY） | 390.68M cached |
| Tool Calls | 无宿主计数器 | `unavailable` |
| Files Read | 无宿主计数器 | `unavailable` |
| Test Duration | pytest `--junitxml` 的 `time` 属性 | 18.665s（M5.2 全量实测，非本任务） |
| Total Duration | 无任务级计时器 | `unavailable` |
| Retry Count | `edit` 失败重试可人工数，但无统一计数器 | `unavailable` |

**计量口径**：以上是会话累计或特定任务实测，不是优化前后对照。**Token 节省比例标记为「无法测量」，不编造百分比**；累计账单不能当 A/B 对照。

### 6.3 模型与任务分配策略（按任务性质选，不为省钱降质）

| 任务类型 | 推荐深度 | 理由 |
|---|---|---|
| 检索 / 索引查询 / 格式转换 | 快速模型或工具直出 | 结构明确，不需推理 |
| CRUD / 常规端点 / 样板测试 | 常规模型 | 契约已定，照模板实现 |
| 核心算法 / 事务边界 / 安全校验 / 失败根因 | 深度推理模型 | 错误代价高，需跨模块因果推断 |

原则：优先用缓存、schema 精简、增量读取、压缩控输入；**不靠换廉价模型压固定开销**，不为省 Token 删必要验证。

## 7. 工程硬约束（沿用项目既有教训）

- FastAPI 禁止 `Annotated[T, Header(default=None)]`；default 写在 `=` 上。
- Alembic 手工改 `upgrade()` 必须补 `downgrade()`；FK 未命名会生成 `drop_constraint(None,...)`。
- pwsh 不支持 here-doc（`python - <<'PY'`）；多行 Python 落临时 `.py`。
- 改 py 源码只用 `write`/`edit`，不用 PowerShell 文本替换（会破坏 UTF-8 中文）；改完 Markdown 用 Python 检查控制字符 `ord(ch)<32`。
- 确定性 ID 用 sha256 派生，禁内置 `hash()` / `random`；稳定标识不含坐标/序号/时间。
- 校验器判据设在事实层，不设在格式层。
- `git status` 在仓库根目录跑；不主动 commit/push（除非明确要求）。
