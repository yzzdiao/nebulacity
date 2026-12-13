# NEBULA CITY · 第一阶段验收标准

> 原则：**每条标准都必须能被第三方在一个下午复现判定**。不接受「感觉不错」。
> 判定分三档：`PASS`（客观可测）/ `REVIEW`（需人工看，但给判定依据）/ `BLOCKER`（不通过则整体不验收）。

---

## A. 功能闭环（BLOCKER）

| # | 标准 | 判定方法 |
|---|---|---|
| A1 | 从零到城市：新建目标 → 加 ≥2 份资料 → 启动流水线 → 确认路线 → 生成世界，**全程不写代码、不改数据库** | 用 demo 账号手动走一遍，录屏 |
| A2 | 生成的图满足：8 ≤ 节点 ≤ 60，边端点全部存在，prerequisite 无环 | 跑 `GET /goals/{id}/graph`，脚本校验 |
| A3 | 学习闭环：进入 available 建筑 → 看内容 → 提问得到回答 → 提交复习评分 → 建筑状态变化 | 手走 + 截图对比前后 |
| A4 | 锁定语义正确：locked 建筑不可进入，且能列出缺失前置 | 点 3 个 locked 建筑，检查提示 |
| A5 | 刷新/重进不丢状态：任意页面 F5，数据一致 | 每页刷新后对比 |
| A6 | 世界可重建：删 1 节点 → rebuild → 城市少 1 栋且不报错 | 走一遍，对比 snapshot 计数 |

---

## B. AI 工作流质量（BLOCKER + REVIEW）

| # | 标准 | 阈值 | 判定 |
|---|---|---|---|
| B1 | Schema 一次通过率 | ≥ 85% | 跑 10 个不同目标，统计 `repair_log` 触发次数 |
| B2 | 边丢弃率 | ≤ 15% | 丢弃边 / 总边 |
| B3 | 节点粒度合理性（REVIEW） | 每个节点能被 3 分钟讲清 | 抽 20 个节点，人工判定「是不是章节标题」 |
| B4 | 溯源率 | ≥ 70% 节点有 `source_refs` | 统计 `unsourced` 占比 |
| B5 | 路线合法性 | 100% 满足拓扑序 | 校验器自动跑 10 次 |
| B6 | 生成耗时（20 节点） | ≤ 90s | 计时 |
| B7 | 单 job 成本 | ≤ 400k token | `llm_calls` 汇总 |
| B8 | 用户确认时的编辑量（REVIEW） | ≤ 1.5 次/节点 | 记录 demo 中手动改动次数 |

**B1 与 B5 任一不达标 → 不验收**（这两个是"AI 系统能不能用"的底线）。

---

## C. 3D 与性能（BLOCKER + REVIEW）

| # | 标准 | 阈值 | 判定 |
|---|---|---|---|
| C1 | 首屏（宇宙首页）可交互 | ≤ 3.5s（本地 dev） | Performance 面板 LCP / TTI |
| C2 | 进入城市可交互 | ≤ 4s | 计时（点击到可点击建筑） |
| C3 | 城市稳态帧率（high） | ≥ 50fps（M 系或同级独显） | Chrome FPS meter 30s |
| C4 | 城市 draw call | ≤ 45 | `renderer.info.render.calls` |
| C5 | GLB 总量 | ≤ 4MB | 构建产物统计 |
| C6 | 无 WebGL 时可用 | StarMap2D 能完成 A3 全流程 | 禁用 WebGL 走一遍 |
| C7 | 相机转场无跳变 | 相邻帧位移 < 1u | 录屏逐帧（REVIEW） |
| C8 | 建筑状态可辨（不依赖标签） | 灰度截图可区分 4 态 | 截图发 3 人盲测，≥ 2 人全对（REVIEW） |
| C9 | 无 z-fighting | 慢速环视 30s 无闪面 | 录屏（REVIEW） |
| C10 | 低档位仍可导航 | low 档完成 A3 | 手动降档走一遍 |

---

## D. 视觉与设计（REVIEW）

| # | 标准 | 判定 |
|---|---|---|
| D1 | 6 个页面均符合「3D 是核心，不是装饰」：任意页面截图 3D 占屏 ≥ 55% | 像素统计 + 目测 |
| D2 | 无 SaaS 味：无大圆角卡片堆叠、无彩色渐变按钮、无 emoji 图标作主图标 | 逐页清单核对 |
| D3 | 每页发光元素 ≤ 3 处（未选中时） | 截图清点 |
| D4 | 字体正确：标题用 Inter Tight/Söhne，正文 Inter，数据 JetBrains Mono，中文思源黑体 | DevTools 检查 computed font |
| D5 | 状态色一致：青=可交互/紫=掌握/琥珀=进行中/灰蓝=锁定 | 抽查 10 处 |
| D6 | 3D 标签卡不重叠、不出屏、自动避让 | 移动相机绕一圈，观察 |
| D7 | 转场完整：2D→3D 坍缩动画存在且流畅 | 录屏 |

**D1 / D2 是产品定位的验收线**（PRD 第 96-97 条约束）。

---

## E. 状态覆盖（BLOCKER）

30 个格子（6 页 × 5 状态）必须有明确表现，不允许"卡住"或"白屏"。

| 页面 | loading | empty | error | success | 特殊 |
|---|---|---|---|---|---|
| 宇宙首页 | 星尘→星球缩放 | 无目标引导 | 卡片+trace+重试 | 城市热点 | 2D 降级提示 |
| 获取中心 | 抓取脉冲 | 可继续提示 | 单源红标 | 转场 | too_long/needs_ocr |
| 规划中心 | 阶段进度带 | 节点<8 拦截 | 阶段级重试 | 2D→3D | 未溯源 ⚠ |
| 世界探索 | 地形+打印 | 空城引导 | 地形保留+错误条 | 全掌握亮起 | 降档提示 |
| 学习空间 | 环境光点亮 | 无记忆物 | 提问失败条 | 知识体转紫 | 晶壳锁定 |
| 训练中心 | 队列骨架 | 今日无复习 | 本地缓存重试 | 结算动画 | 退出确认 |

**判定**：逐格截图，形成 30 张检查表。任一格缺失 → 该项不通过。

---

## F. 错误恢复（BLOCKER）

| # | 场景 | 期望 | 判定 |
|---|---|---|---|
| F1 | 生成中断 SSE 10s | 自动重连，进度续上，事件不重不漏 | 拔网线 10s 再插 |
| F2 | 生成中关闭浏览器，5 分钟后重进 | 从断点继续，不重跑已完成阶段 | 实操 + 看 job 状态 |
| F3 | 生成中杀后端进程并重启 | running job 变 queued 并自动续跑 | kill -9 后观察 60s |
| F4 | LLM 返回非法 JSON | 自动 repair 一次；二次失败标阶段失败并提供重试 | 用 mock provider 注入坏输出 |
| F5 | LLM 超时 | 指数退避 3 次后标失败，不阻塞其他 job | 设 1ms 超时模拟 |
| F6 | 重复点「生成世界」 | 第二次返回 409 + 现有 world_id，前端跳转不报错 | 连点两下 |
| F7 | 布局算法异常 | 世界标 failed，知识图与路线完好，可重试 | 注入异常 |
| F8 | 提交复习评分时后端 500 | 本地缓存，重试队列，训练不中断 | 断开后端走训练 |

**F1–F4 任一失败 → 不验收**（这是"可持续使用"的基础）。

---

## G. 数据一致性（BLOCKER）

| # | 标准 | 判定 |
|---|---|---|
| G1 | `space_objects` 中 kind='building' 的数量 == 知识节点数 | SQL 对账 |
| G2 | 每条 prerequisite 边都有对应 road 对象 | SQL 对账 |
| G3 | 每个 building 都有 room | SQL 对账 |
| G4 | `worlds.version` 递增且旧版可查 | 重建 2 次后检查 |
| G5 | 知识节点无坐标字段（分离原则） | schema 检查 |
| G6 | 删除世界不影响知识图 | 删 world → 查 nodes 仍在 |
| G7 | `space_objects.state` 与 `reviews` 派生一致 | 抽查 5 个节点 |

---

## H. 无障碍与可用性（REVIEW）

| # | 标准 |
|---|---|
| H1 | 纯键盘可完成：进城市 → 选建筑 → 进入 → 答题 → 评分 |
| H2 | 焦点环可见（2px 青，offset 2px） |
| H3 | `prefers-reduced-motion` 下无相机飞行、无脉冲（改瞬移+淡入） |
| H4 | 正文对比度 ≥ 7:1，次要 ≥ 4.5:1 |
| H5 | 所有 3D 交互元素有 DOM 等价物（Tab 可达） |
| H6 | 无仅靠颜色传达的信息（状态有形状/文字辅助） |

---

## I. 工程质量（REVIEW）

| # | 标准 |
|---|---|
| I1 | `make contracts` 无 diff（OpenAPI 与 TS 类型同步） |
| I2 | 后端 service 层有单测：布局算法、SM-2、约束求解、校验器 |
| I3 | 布局算法有「同输入同输出」快照测试 |
| I4 | 无 `any`（前端）与无 `# type: ignore`（后端）新增 |
| I5 | `docker compose up` 一条命令可起全栈 |
| I6 | README 含：环境变量、启动步骤、已知限制、demo 路径 |

---

## J. 一期明确不验收（防误解）

以下**不作为**一期验收项，出现即记录到二期：

- 移动端布局
- 多用户/分享/协作
- 多星球
- 语音/TTS
- LLM 实时生成 3D 资产
- RAG 全文问答
- 增量学习（加资料后合并图）
- 导出/导入知识图

---

## K. M5.6 世界演化专项（新增，BLOCKER + REVIEW）

M5.6 引入「世界会变」这件事，它给验收带来一个新的风险：**变化本身可能被滥用**。所以这一节的核心判据不是「能不能变」，而是「该变的变了、不该变的没变」。

### K1. 两类变化必须分离（BLOCKER）

| # | 标准 | 判定方法 |
|---|---|---|
| K1.1 | 学习状态变化**不产生**任何结构操作 | 构造「连续答错 5 次」的进度序列 → 跑 `detect_learning` → 断言 `changes[].operation` **全部**为 `VISUAL_STATE_UPDATE`，且 `entity_type` 恒为 `visual` |
| K1.2 | 学习状态变化**不写** `learning_progress` | 跑完 `visual-state` 端点后，对比 `learning_progress` 表的行数与字段值未变 |
| K1.3 | 答错题后建筑仍在 | 前端 `applyVisualStates` 收到 `weak` 后，`scene` 的对象数不变、`skipped=0` |
| K1.4 | 知识变化**才**产生结构操作 | 新增一个图谱节点 → 跑 `detect_knowledge` → 断言出现 `CREATE`，且 `source="knowledge"` |
| K1.5 | 数据库层也挡得住 | `ck_evolution_operation_source` 存在且拒绝非法值；学习来源的操作只能是 `VISUAL_STATE_UPDATE` |

**K1.1–K1.5 任一失败 → 不验收**。这是 M5.6 的存在理由，破坏它等于没做。

### K2. 执行原子性与并发防覆盖（BLOCKER）

| # | 标准 | 判定方法 |
|---|---|---|
| K2.1 | 单事务全写 | PG 模式：故意让 `add_history` 抛异常 → 断言 `evolution_operations` 与 `worlds.current_evolution_version` **均未变**（无半成品） |
| K2.2 | 版本 CAS 生效 | 两个 run 同 `base_version` 并发 execute → 一个成功、一个 `EVOLUTION_VERSION_CONFLICT`(409)，不能都成功 |
| K2.3 | advisory lock 真的加了 | `EvolutionRepository.acquire_lock` 在事务内执行 `pg_advisory_xact_lock`；锁键用 `blake2b` 而非内置 `hash()` |
| K2.4 | 过期请求被拒 | `base_version` 与 `current` 不符时 409，不静默应用 |
| K2.5 | 幂等（同键同版本） | 相同 `idempotency_key` 二次 `execute` → `replayed=True`，不产生第二组 operations |
| K2.6 | 幂等（换版本不重放） | 同变更在 `base_version+1` 上再提交 → 生成**新** `idempotency_key`（键含 base_version），不是重放 |

### K3. 版本历史与回滚（BLOCKER）

| # | 标准 | 判定方法 |
|---|---|---|
| K3.1 | 回滚是追加 | `rollback(0)` 后 `current_version = 旧的 + 1`，`evolution_history` 行数 +1，原 `evolve` 行仍在 |
| K3.2 | 一版本一行 | `uq_evolution_history_version` 存在；重复写同版本被拒 |
| K3.3 | compare 按区间取操作 | `/compare?from=1&to=3` 只返回 `version > 1 AND version <= 3` 的操作 |
| K3.4 | 回滚幂等键含 current | 同目标同 current 重复回滚 → replayed；同目标不同 current → 新的合法回滚（`replayed=False`） |
| K3.5 | **回滚不重放逆向操作** | 明确记录为已知边界：`rollback` 只推进版本号 + 写历史 + 报条数，世界状态不会真的退回（见 `CURRENT_STATUS.md` §4） |

K3.5 是**已知未实现**而非缺陷，验收时按「记录在案」处理，不计 FAIL。

### K4. 前端视觉演化（REVIEW）

| # | 标准 | 判定方法 |
|---|---|---|
| K4.1 | 只用业务 ID | `applyVisualStates` / `applyStructuralOperations` 全路径无 `object.uuid` 出现 |
| K4.2 | 不重建 Canvas | 应用视觉态后 `SceneCanvas` 的相机 `position` / `quaternion` 引用不变；React 组件不生重挂载 |
| K4.3 | 未知 ID 不造楼 | 传入不存在的 `buildingId` → 计入 `skipped`，`scene` 对象数不变 |
| K4.4 | 加载失败降级 | `renderState==='failed'` 的对象视觉态降为 `not-started`，计入 `fallbackCount` |
| K4.5 | 资源释放 | `store.release()` 后 `listenerCount()===0`，快照清空 |
| K4.6 | 五态可见差异 | `due` 与 `weak` 有 `pulse=true`，`mastered`/`learning`/`not-started` 为 `false`；参数值与 `materialTheme.ts:220-232` 一致 |
| K4.7 | 学习交互不被打断 | 应用视觉态期间，已打开的答题面板状态（选中项、输入）不重置 |

K4.2 / K4.7 当前是**单元级断言**，没有真起浏览器截图比对——按 `CURRENT_STATUS.md` §4「演化闭环的浏览器 E2E：未实现」记录。

### K5. 效率与成本的诚实口径（REVIEW）

| # | 标准 |
|---|---|
| K5.1 | 报告的每个数字都带测量命令与时间戳，拿不到就写 `unavailable` |
| K5.2 | 不把「文件行数」当「节省比例」；无优化前后对照基线就不写百分比 |
| K5.3 | Mock 结果与真实 Provider 结果严格分列，不混写 |

---

## 验收结论模板

```
NEBULA CITY 一期验收
日期：____  执行人：____

A 功能闭环      [ ] PASS  [ ] FAIL   备注：
B AI 质量       [ ] PASS  [ ] FAIL   B1通过率 __%  B5合法 __/10
C 3D 性能       [ ] PASS  [ ] FAIL   FPS __  DC __  GLB __MB
D 视觉设计      [ ] PASS  [ ] FAIL
E 状态覆盖      [ ] PASS  [ ] FAIL   __/30 格
F 错误恢复      [ ] PASS  [ ] FAIL   __/8
G 数据一致性    [ ] PASS  [ ] FAIL
H 无障碍        [ ] PASS  [ ] FAIL
I 工程质量      [ ] PASS  [ ] FAIL

K M5.6 两类变化分离  [ ] PASS  [ ] FAIL   K1.1–K1.5 __/5
K M5.6 执行原子性    [ ] PASS  [ ] FAIL   K2.1–K2.6 __/6
K M5.6 版本与回滚    [ ] PASS  [ ] FAIL   K3.1–K3.4 __/4（K3.5 记未实现）
K M5.6 前端视觉演化  [ ] PASS  [ ] FAIL   K4.1–K4.6 __/6（K4.2/K4.7 仅单元级）

结论：  [ ] 通过   [ ] 有条件通过（列出待修项）   [ ] 不通过
```
