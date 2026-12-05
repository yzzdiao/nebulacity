# NEBULA CITY · 第一阶段任务拆分

> 阶段目标：**跑通「一句话目标 → 可探索的 3D 城市 → 能学能复习」的完整闭环**，不做任何横向扩张。
> 周期：6 周（单人全职估算；两人并行 ≈ 4 周）
> 交付形态：单机运行（docker compose up），一个 demo 账号，一个 AI Engineering Planet / Agent City。

---

## 0. 阶段总览

| Sprint | 主题 | 产出（可验收的东西） | 依赖 |
|---|---|---|---|
| S0 | 地基（3 天） | 仓库骨架、docker compose、token 系统、路由壳 | — |
| S1 | 数据与 AI 骨架（1.5 周） | 目标/资料/任务 API、7 段流水线跑通、SSE 进度 | S0 |
| S2 | 2D 规划中心（1 周） | 知识图编辑 + 路线确认 + 前后端联调 | S1 |
| S3 | 3D 世界引擎（1.5 周） | 布局算法 + 城市可探索 + 状态视觉 | S1（可与 S2 并行） |
| S4 | 学习与训练（1 周） | 房间、对话、SM-2、训练流程 | S3 |
| S5 | 打磨与验收（0.5 周） | 性能、状态覆盖、错误恢复、验收清单 | 全部 |

---

## S0 · 地基（3 天）

| # | 任务 | 产出 | 验收 |
|---|---|---|---|
| S0-1 | 仓库骨架 | `apps/web` `apps/api` `packages/contracts` `assets-src` | `pnpm dev` + `uvicorn` 双起，首页能打开 |
| S0-2 | docker-compose | pg16 + pgvector、api、web | `docker compose up` 一条命令起全栈 |
| S0-3 | 设计 token | `design/tokens.css` + 字体加载 | Storybook 或 `/tokens` 页展示色板与字号 |
| S0-4 | 基础组件 8 个 | Button/Panel/Stepper/ProgressBar/Toast/EmptyState/ErrorBanner/IconButton | 组件页可交互 |
| S0-5 | 路由壳 + 布局 | TopBar + Sidebar + 6 个空页面路由 | 6 个路由可切，骨架可见 |
| S0-6 | API client + 错误规范 | `core/api` + RFC7807 解析 + `trace_id` | 后端 500 时前端显示 trace |
| S0-7 | Alembic 首版迁移 | 全部表结构 | `alembic upgrade head` 成功 |

**S0 出口标准**：`docker compose up` 后访问 `localhost:5173`，能看到深空底色的空壳页面，切 6 个路由都不报错。

---

## S1 · 数据与 AI 骨架（1.5 周）

### 1.1 后端

| # | 任务 | 关键实现 | 验收 |
|---|---|---|---|
| S1-1 | auth（register/login/me） | JWT + argon2 | 能注册登录，token 过期返回 401 |
| S1-2 | goals CRUD | 状态机校验 | 创建 → draft → gathering |
| S1-3 | sources（URL/text/PDF） | httpx + trafilatura + pypdf | 三种来源都能入 `raw_text`，失败有 status |
| S1-4 | jobs + job_stages + job_events | 建任务、写事件 | 手动插一条 job，`GET /jobs/{id}` 返回结构正确 |
| S1-5 | worker runner | asyncio 轮询 500ms、心跳、重启恢复 | kill 进程重启后 running job 变 queued 并续跑 |
| S1-6 | acquire stage | 分片、清洗 | 输入 3 个源，输出 3 个 bundle，token 数正确 |
| S1-7 | extract stage + 三道校验 | 提示词 v1、Pydantic、语义校验、repair | 用固定样本跑出 15-25 节点、无非法边 |
| S1-8 | relate stage | depth 计算、补边、DAG 检测 | 输出 depth 单调、无环 |
| S1-9 | plan stage + 约束求解 | 覆盖/拓扑/容量/时长 + 兜底 | 5 种输入样本，全部产出合法 route |
| S1-10 | SSE `/jobs/{id}/events` | 补发 + 实时 + 心跳 | 断线 10s 重连，事件不丢不重 |
| S1-11 | retry / cancel | 阶段级重跑、input_hash 复用 | extract 失败后 retry 只跑 extract |
| S1-12 | llm_calls 记账 | tokens/cost/latency | 跑完一个 job 能查出总成本 |

### 1.2 前端

| # | 任务 | 验收 |
|---|---|---|
| S1-13 | `/acquire` 三步页 | 输入目标 + 3 种资料，能提交并跳 `/plan/:jobId` |
| S1-14 | `useJobStream` | 订阅后进度条随 stage 变化，断网后恢复 |
| S1-15 | `/plan/:jobId` 进度态 | 4 个阶段依次点亮，当前阶段有百分比与 message |

**S1 出口标准**：命令行 `curl` 走完 创建目标→加资料→启动流水线→SSE 收事件→拿 graph+route，全程无人工干预；前端能看到阶段进度。

---

## S2 · 2D 规划中心（1 周）

| # | 任务 | 关键实现 | 验收 |
|---|---|---|---|
| S2-1 | 知识图 SVG 渲染 | 力导向（d3-force 或自写）+ 分层布局 | 20 节点图渲染 < 200ms，边不重叠可辨 |
| S2-2 | 节点详情面板 | 四区块（摘要/要点/依据/关联） | 点节点 → 面板显示完整字段 |
| S2-3 | 编辑节点 | `PATCH /nodes/{id}` 乐观更新 | 改难度 → 图上节点描边即时变化 |
| S2-4 | 删除/新增节点 | 连带边处理 | 删节点后相关边消失，`world_stale` 提示出现 |
| S2-5 | 阶段泳道 | 拖拽改归属 | 拖节点到 Phase 2 → 后端 seq 更新，刷新后保持 |
| S2-6 | 校验与确认 | 前置校验 + `confirm` | 制造「某阶段无 core」→ 拦截并定位 |
| S2-7 | 未溯源节点标识 | `⚠` + hover 说明 | 无 source_refs 的节点可见标识 |
| S2-8 | 2D→3D 转场动画 | 图坍缩成俯视城市 | 录屏：连续无跳帧，1.8s 完成 |

**S2 出口标准**：从「AI 生成完」到「点确认」的全流程可走完，所有编辑操作刷新后不丢，确认时校验生效。

---

## S3 · 3D 世界引擎（1.5 周，可与 S2 并行）

| # | 任务 | 关键实现 | 验收 |
|---|---|---|---|
| S3-1 | Blender 资产 15 个 | 见 03 文档 §8 | `gltf-transform inspect` 面数/大小达标，three 预览无黑面 |
| S3-2 | 布局算法 `build_layout` | 域聚类→螺旋→Poisson→道路 | 单测：同 seed 输出逐字节相同；无 AABB 相交 |
| S3-3 | `WorldSnapshot` 接口 + 落库 | materialize 事务 | 生成后 DB 内 object 数 = 建筑+道路+记忆物 |
| S3-4 | SceneCanvas 单例 + 分层 | 一个 Canvas，SceneSwitcher | 路由切换不重建 WebGL 上下文（`renderer.info.programs` 不增长） |
| S3-5 | 星球 L0 | Points 星空 + 星球 shader + 热点 | 首页 60fps，球体边缘大气可见 |
| S3-6 | 城市 L1：terrain/district | 色块 + 光墙 + 地面文字 | 分区可辨，文字可读 |
| S3-7 | 建筑 instanced + 参数化 | 按 variant 分组，per-instance color | 20 建筑 draw call ≤ 20 |
| S3-8 | 道路 + 流动光带 | 曲线 ribbon + shader | 方向与 prerequisite 一致 |
| S3-9 | 记忆物 instanced | 5 类，悬浮动画 | 位置固定，点击命中 |
| S3-10 | 状态视觉 | 4 状态材质/动画 | 灰度截图仍可区分（V3） |
| S3-11 | Picker + 标签卡 | 节流 raycast + DOM 跟随 | hover 200ms 内出标签，移动中不误触 |
| S3-12 | 相机三模式 | orbit/fly/focus | 转场无跳变（V7） |
| S3-13 | PerfGovernor + 降档 | FPS 采样 + 档位切换 | 手动降 low 后 dc 下降，FPS 回升 |
| S3-14 | StarMap2D 降级 | 无 WebGL 时 | 禁用 WebGL 后仍可导航到房间 |
| S3-15 | 建筑"打印"入场 | stagger scale.y | 录屏：n×40ms 依次升起 |

**S3 出口标准**：`/explore` 打开后能看到城市，20 栋建筑按状态显示不同颜色与动画，点击能选中并出标签，帧率 high 档 ≥ 50。

---

## S4 · 学习与训练（1 周）

| # | 任务 | 关键实现 | 验收 |
|---|---|---|---|
| S4-1 | 房间落库 + `GET /rooms/{id}` | layout + artifacts | 每建筑一房间，5 个记忆物 |
| S4-2 | RoomScene | 穹顶 + 知识体 + 环绕记忆物 | 进入有 1.1s 演出，无黑屏 |
| S4-3 | 穿门转场 | 相机 fly + 建筑淡出 | 无跳变，城市可回退 |
| S4-4 | 右侧详解面板 | 折叠分区 + 锚点联动 | 点记忆物 → 面板滚到对应段 |
| S4-5 | 会话 + 问答 | `POST /sessions/{id}/messages` | 提问返回基于节点上下文的回答 |
| S4-6 | 锁定态 | 前置未完成 → 423 + 晶壳 | 点锁定建筑显示前置列表可跳转 |
| S4-7 | 状态推进 | enter → in_progress；reviews≥2 → mastered | 进入后建筑变琥珀，复习 2 次变紫 |
| S4-8 | SM-2 | `POST /reviews` + 排程 | grade 0/2/4/5 的下次间隔符合公式 |
| S4-9 | 训练队列 | `GET /train/queue` | 到期才入队，逾期天数正确 |
| S4-10 | 训练答题区 | 全屏 + 四档评分 + 快捷键 | `1-4` 可评分，`Space` 显示答案 |
| S4-11 | 结算与建筑升级动画 | 训练完触发 | 建筑状态变化的动画可见 |

**S4 出口标准**：从城市点进任一 available 建筑 → 看内容 → 提问 → 标记已学 → 去训练 → 评分 → 回城市看到建筑变琥珀，全链路走通。

---

## S5 · 打磨与验收（0.5 周）

| # | 任务 | 验收 |
|---|---|---|
| S5-1 | 状态矩阵全覆盖 | 6 页 × 5 状态的 30 个格子逐个走查（见 08 文档） |
| S5-2 | 错误恢复演练 | 断 SSE、杀后端、LLM 超时、浏览器关闭后重进 |
| S5-3 | 性能达标 | 首屏 LCP、进城市时间、帧率 |
| S5-4 | 无障碍 | 键盘遍历、reduced-motion、对比度 |
| S5-5 | 文档 | README（启动/环境变量/已知限制）+ 架构图同步 |
| S5-6 | 演示脚本 | 5 分钟完整 demo 路径（写死一条最顺的路） |

---

## 依赖图

```
S0 ──┬──► S1 ──┬──► S2 ──┐
     │         │          ├──► S5
     └─────────┴──► S3 ──► S4 ──┘
                        (S3 可与 S2 并行；S4 依赖 S3 的 RoomScene)
```

---

## 风险与预案

| 风险 | 概率 | 影响 | 预案 |
|---|---|---|---|
| LLM 结构化输出不稳定（schema 通过率 < 85%） | 高 | S1 延期 | 提示词内嵌 schema + repair 一次 + 降级策略（丢非法边）；接受 20 节点变 15 节点 |
| Blender 资产来不及 | 中 | S3 延期 | 先用程序化几何（box/cylinder 组合）+ 材质，S5 再换 GLB；接口不变（archetype 字符串） |
| R3F 性能不达标 | 中 | 体验差 | 提前在 S3-4 就接 PerfGovernor；保底降 2D |
| 布局算法出现建筑重叠 | 中 | 视觉硬伤 | Poisson-Disk 加"外扩环"重试；单测强制无相交 |
| 计划阶段约束求解产出非法路线 | 中 | 卡住流程 | 兜底方案（按 depth 分桶）保证永不失败 |
| 范围蔓延（想做多星球/协作/多模态） | 高 | 无法交付 | 本文档 §13 与 03 文档 §11 为硬边界，新增需求一律进二期清单 |

---

## 一期工作量估算

| 模块 | 人日 |
|---|---|
| S0 地基 | 3 |
| S1 后端 + AI | 10 |
| S2 规划中心 | 6 |
| S3 3D 引擎 | 11 |
| S4 学习训练 | 7 |
| S5 打磨 | 3 |
| Blender 资产 | 4 |
| **合计** | **44 人日** |

单人 6 周（含缓冲），双人 4 周。
