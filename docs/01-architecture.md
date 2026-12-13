# NEBULA CITY · 工程架构

> Your Knowledge. Your Universe.
> 版本 v1.0 · 阶段：架构与设计评审（编码前冻结）

---

## 0. 架构第一原则

| # | 原则 | 落到工程上的硬约束 |
|---|---|---|
| P1 | **知识是真相，3D 是投影** | 所有知识数据存 PG，3D 坐标/尺寸/材质只存 `space_objects`，两者通过 `node_id` 软关联，任一侧可独立重建 |
| P2 | **LLM 只产出 Schema，不产出几何** | LLM 输出必须过 Pydantic 校验；3D 由确定性布局算法从 `knowledge_nodes` 计算，LLM 至多建议 `district` 语义标签 |
| P3 | **模块化资产 + 程序化拼装** | 场景 = GLB 实例 + 变换矩阵；不允许为每个知识点单独建模 |
| P4 | **单体优先，同步可退化为异步** | 一期 FastAPI 单进程 + 一个任务队列表，不引入消息中间件 |
| P5 | **每个 AI 阶段可中断、可重放** | 走 `job_events` 事件流 + 阶段快照，失败只重跑当前阶段 |
| P6 | **3D 是可降级的一层** | WebGL 失败/低端机 → 2D 星图视图仍能完整学习（这是产品底线，不是备胎） |

---

## 1. 总体分层

```
┌─────────────────────────────────────────────────────────────┐
│  Layer 5  Shell / Routing / Auth / Global State             │
├─────────────────────────────────────────────────────────────┤
│  Layer 4  Page Modules (6 screens)                          │
│           Universe / Acquire / Plan / Explore / Learn / Train│
├─────────────────────────────────────────────────────────────┤
│  Layer 3  Feature Modules                                   │
│           knowledge · world · session · memory · sse        │
├─────────────────────────────────────────────────────────────┤
│  Layer 2  Render Engine (R3F)                               │
│           SceneGraph · AssetRegistry · LayoutRuntime        │
│           Picker · LOD · PostFX · PerfGovernor              │
├─────────────────────────────────────────────────────────────┤
│  Layer 1  Core (framework-free TS)                          │
│           api-client · schema(zod) · store(zustand) · util  │
└─────────────────────────────────────────────────────────────┘
            │ HTTP JSON + SSE          ▲ WebGL
┌───────────┴──────────────────────────┴──────────────────────┐
│  FastAPI                                                    │
│  api/ (routers)  →  services/ (domain)  →  repos/ (SQL)     │
│  ai/ (pipeline stages, prompts, validators)                 │
│  workers/ (job runner, single asyncio task)                 │
└───────────┬──────────────────────────┬──────────────────────┘
            │ SQLAlchemy 2.0 async     │ OpenAI-compatible HTTP
     ┌──────┴──────┐            ┌──────┴──────┐
     │ PostgreSQL  │            │ LLM Provider│
     │ + pgvector  │            │ Embedding   │
     └─────────────┘            └─────────────┘
```

**关键边界**：Layer 1 不 import React；Layer 2 不 import 任何 page 模块；Layer 3 不直接 fetch（只经 api-client）；后端 service 层不碰 `Request` 对象。

---

## 2. 前端模块架构

### 2.1 模块清单与职责

| 模块 | 路径 | 职责 | 禁止 |
|---|---|---|---|
| `app/` | `src/app` | 路由、Provider 组合、错误边界、主题 | 业务逻辑 |
| `pages/` | `src/pages` | 6 个页面容器，只做编排与布局 | 直接写 fetch、直接操作 scene |
| `features/knowledge` | `src/features/knowledge` | 目标输入、抓取结果、节点/边编辑、路线确认 | 渲染 3D |
| `features/world` | `src/features/world` | 星球/城市/建筑的数据视图、选中态、进入房间 | 直接写 Three 对象 |
| `features/session` | `src/features/session` | 学习会话、问答、卡片、进度 | 抢 3D 主循环 |
| `features/memory` | `src/features/memory` | 记忆物、训练题目、SM-2 排程 | 直接改 DB 语义 |
| `features/sse` | `src/features/sse` | EventSource 封装、断线重连、事件分发 | 解析业务语义 |
| `engine/` | `src/engine` | R3F 场景、资产、布局运行时、性能治理 | 感知页面路由 |
| `core/` | `src/core` | api-client、zod schema、store、utils | import React |

### 2.2 状态分层（避免全局 store 变成垃圾场）

| 层 | 载体 | 内容 | 生命周期 |
|---|---|---|---|
| L-A 服务端状态 | TanStack Query | 知识节点、世界快照、会话、题目 | 缓存 + 失效驱动 |
| L-B 会话内 UI 状态 | zustand（分 slice） | 选中对象、面板开合、相机模式、hover | 页面级，路由离开重置 |
| L-C 流式状态 | 专用 store `streamStore` | SSE 事件派生出的 job 进度 | job 结束即清 |
| L-D 渲染内部状态 | R3F 局部 ref / useFrame | 动画相位、LOD 当前级别、实例矩阵 | 只活在三帧循环内，不进 React state |

**硬规则**：每帧变化的量绝不进 React state；`useFrame` 里只做矩阵/材质写入。选中态变化频率低，才允许进 zustand。

### 2.3 路由表

| 路由 | 页面 | 前置条件 | 守卫行为 |
|---|---|---|---|
| `/` | Universe Home | 登录 | 未登录 → `/auth` |
| `/acquire` | 知识获取中心 | 登录 | — |
| `/plan/:jobId` | 知识规划中心 | job 存在 | job 404 → 空状态 + 返回 |
| `/explore/:planetId/:cityId` | 3D 世界探索 | 世界已生成 | 未生成 → 引导至 `/plan` |
| `/learn/:roomId` | 知识学习空间 | 房间已解锁 | 未解锁 → 锁定态 + 前置依赖列表 |
| `/train/:cityId` | 记忆训练中心 | 至少 1 个已学节点 | 无节点 → 空状态引导 |

### 2.4 组件分层约定

```
Page (数据编排)
 └ View (纯展示，props 驱动)
    └ Atom (设计系统组件，无业务)
```

一个组件超过 200 行或同时做「取数 + 交互 + 渲染」三者之二 → 拆。

---

## 3. 3D 渲染模块架构

### 3.1 引擎分层

```
engine/
├── canvas/
│   ├── SceneCanvas.tsx        // 唯一 <Canvas>，全局只有这一个
│   ├── CameraRig.tsx          // 轨道/飞行/第一人称三模式统一控制器
│   └── PostFX.tsx             // Bloom / Vignette / SMAA，按档位开关
├── scene/
│   ├── PlanetScene.tsx        // 星球级（L0）
│   ├── CityScene.tsx          // 城市级（L1）
│   ├── RoomScene.tsx          // 房间级（L2）
│   └── SceneSwitcher.tsx      // 层级切换 + 过渡动画
├── objects/
│   ├── Building.tsx           // 由 archetype + 参数生成
│   ├── KnowledgeArtifact.tsx  // 记忆物（晶体/碑/光球）
│   ├── RoadNetwork.tsx        // 依赖关系 → 曲线管道
│   └── InstancedProps.tsx     // 路灯/管道/植被，InstancedMesh
├── assets/
│   ├── AssetRegistry.ts       // 声明式资产清单 + 预加载队列
│   ├── useGltf.ts             // 带缓存、带引用计数的 useGLTF 包装
│   └── AssetFallback.tsx      // 缺资产时的程序化替代几何
├── layout/
│   ├── PlanetLayout.ts        // 星球 → 城市分布
│   ├── DistrictLayout.ts      // 城市 → 分区（按知识域聚类）
│   ├── BuildingLayout.ts      // 分区 → 建筑（按层级/重要性）
│   └── RoadBuilder.ts         // 依赖边 → 可通行路径
├── interaction/
│   ├── Picker.tsx            // raycast + 节流 + hover 意图判定
│   ├── FocusCamera.ts         // 点击 → 相机飞行
│   └── GizmoOverlay.tsx       // 选中环/标签（DOM 覆盖层非 3D）
├── perf/
│   ├── PerfGovernor.ts        // 采样 FPS → 调 LOD/后处理/实例数
│   └── QualityTier.ts         // high / medium / low / 2d-fallback
└── fallback/
    └── StarMap2D.tsx          // 无 WebGL 的 2D 星图，功能等价
```

### 3.2 唯一 Canvas 原则

全站**只有一个** `<Canvas>`，在 `app` 层常驻（页面切换时不卸载 WebGL 上下文）。页面切换只换 scene 子树。理由：多个 Canvas 会反复创建/销毁上下文，造成卡顿与显存碎片，且无法做跨页面的相机过渡。

### 3.3 数据 → 场景的转换点

**唯一转换函数**：`worldSnapshot → SceneDescriptor`（纯函数，纯 TS，可单测）。

```
WorldSnapshot (后端返回的纯数据)
   ↓ buildSceneDescriptor()  ← 唯一允许的转换点
SceneDescriptor {
  planet: { radius, palette, atmosphere }
  cities: [{ id, anchor, radius, districts: [...] }]
  districts: [{ id, kind, footprint, buildings: [...] }]
  buildings: [{ id, nodeId, archetype, transform, params, state }]
  roads: [{ from, to, kind, points }]
  artifacts: [{ id, nodeId, kind, transform }]
}
   ↓ 渲染层只读 SceneDescriptor，不再回查知识数据
```

好处：布局可单测、可离线快照、可换渲染后端（未来 Unity/WebGPU 不改数据层）。

### 3.4 资产注册表（声明式）

```ts
// assets/manifest.ts
export const MANIFEST = {
  'bld.core':      { url: '/glb/building-core.glb',      tier: 'high', bytes: 820_000 },
  'bld.lab':       { url: '/glb/building-lab.glb',       tier: 'high', bytes: 640_000 },
  'bld.archive':   { url: '/glb/building-archive.glb',   tier: 'high', bytes: 700_000 },
  'bld.bridge':    { url: '/glb/building-bridge.glb',    tier: 'medium', bytes: 410_000 },
  'prop.pipe':     { url: '/glb/prop-pipe.glb',          tier: 'all', instanced: true },
  'prop.lamp':     { url: '/glb/prop-lamp.glb',          tier: 'all', instanced: true },
  'artifact.cube': { url: '/glb/artifact-cube.glb',      tier: 'all' },
  'artifact.shard':{ url: '/glb/artifact-shard.glb',     tier: 'all' },
} as const;
```

加载策略：进入城市 → 只预加载该城市用到的 archetype；低档位直接跳过 `tier:'high'` 的细节模型，用 `AssetFallback` 生成同包围盒的凸壳。

### 3.5 交互链路（点击到入房）

```
PointerDown ──► Picker.raycast (节流 80ms, 仅可见层)
            ──► 命中 buildingId
            ──► zustand.select({ kind:'building', id })
            ──► GizmoOverlay 显示选中环 + DOM 标签卡（含 node 摘要）
用户点「进入」─► prefetch roomSnapshot
            ──► SceneSwitcher.transition('room')  // 相机穿越 + 淡入
            ──► RoomScene 挂载（建筑外壳降级为背景）
```

双击直接进入；单击只选中并浮出标签卡。移动中不接受点击（相机飞行 > 200ms 时屏蔽），避免误触。

### 3.6 性能治理（PerfGovernor）

每 1s 采样 `renderer.info` + 帧耗时，连续 3 个窗口低于阈值则降档：

| 档位 | DPR | 阴影 | 后处理 | 实例上限 | 距离剔除 |
|---|---|---|---|---|---|
| high | 2.0 | PCFSoft 2048 | Bloom+Vignette+SMAA | 3000 | 300u |
| medium | 1.5 | PCF 1024 | Bloom | 1500 | 180u |
| low | 1.0 | off | off | 600 | 120u |
| 2d | — | — | — | — | 切 StarMap2D |

降档只降不升（避免抖动）；用户手动锁定档位优先于自动。

---

## 4. 后端模块架构

### 4.1 分层

```
apps/api/
├── main.py                  // app 工厂、CORS、lifespan(启动 job runner)
├── core/
│   ├── config.py            // pydantic-settings
│   ├── db.py                // async engine, session factory
│   ├── security.py          // JWT
│   ├── errors.py            // 统一异常 → RFC7807
│   └── logging.py           // structlog JSON
├── api/v1/
│   ├── auth.py  goals.py  sources.py
│   ├── jobs.py  plans.py  worlds.py
│   ├── rooms.py sessions.py  reviews.py
│   └── deps.py              // 依赖注入：db, current_user, rate_limit
├── services/
│   ├── goal_service.py
│   ├── ingest_service.py     // 抓取/解析/切片
│   ├── extract_service.py    // LLM 抽节点/边 + 校验 + 修复
│   ├── plan_service.py       // 路线编排 + 拓扑排序
│   ├── world_service.py      // 布局 → space_objects 落库
│   ├── session_service.py    // 学习会话/问答
│   └── review_service.py     // SM-2 排程
├── ai/
│   ├── provider.py           // OpenAI-compatible client（重试/超时/成本记账）
│   ├── prompts/              // 版本化提示词（v1/*.txt + 元信息）
│   ├── schemas/              // Pydantic 输出契约
│   ├── stages/               // acquire → extract → relate → plan → confirm → layout
│   └── validators/           // schema 校验 + 引用完整性 + 语义修补
├── workers/
│   ├── runner.py             // asyncio 单循环拉取 pending job
│   ├── handlers.py           // 每种 job_type 一个 handler
│   └── events.py             // 事件写入 + 内存广播给 SSE
├── repos/                    // 只做 SQL，无业务判断
└── models/                   // SQLAlchemy 2.0 mapped classes
```

### 4.2 为什么是「任务表 + 单 asyncio worker」而不是 Celery

| 维度 | 任务表 + asyncio | Celery/Redis |
|---|---|---|
| 一期规模 | 单机、并发 ≤ 5 job | 过重 |
| 部署 | 一个进程 | 多两个服务 |
| 观测 | 直接查表 | 需要 Flower |
| 迁移成本 | handler 签名统一后可直接换队列 | — |

**契约先行**：`handlers.py` 的签名 `async def handle(job: Job, ctx: JobCtx) -> dict` 保持不变，二期换 Arq/Celery 只换 runner。

### 4.3 Job 执行模型

```
POST /goals/{id}/pipeline
  → 创建 job(type=pipeline, status=queued) + 6 条 stage 记录
  → runner 轮询（500ms）领取 → status=running
  → 逐 stage：写 job_events(stage_start) → 执行 → 写 stage_snapshot → job_events(stage_done)
  → 任一 stage 失败：job.status=failed_at_stage，保留上游 stage 结果
  → 全部完成：job.status=succeeded
```

幂等：每个 stage 有 `input_hash`（上游产物 hash + 提示词版本）。重跑时 hash 相同直接复用快照，不重新调模型。

### 4.4 抓取（Acquire）子模块

| 来源 | 实现 | 失败策略 |
|---|---|---|
| URL | httpx + trafilatura 正文抽取 | 超时 15s，失败标 `unreachable` 不阻塞 |
| 文本/Markdown | 直通 | — |
| PDF | pypdf 抽文本（一期不做 OCR） | 扫描版标 `needs_ocr` |
| 用户手写提纲 | 直通 | — |

**一期不做**：全站爬虫、YouTube 字幕、自动搜索。用户给什么吃什么，AI 只做「不够就追问」——这个边界让一期可在 6 周内交付。

---

## 5. AI 工作流架构

### 5.1 阶段流水线（7 段）

| # | Stage | 输入 | 输出（Pydantic） | 模型档 | 可否跳过 |
|---|---|---|---|---|---|
| 1 | `acquire` | sources[] | `SourceBundle[]`（纯文本+元数据） | 无 LLM | 否 |
| 2 | `extract` | SourceBundle | `KnowledgeDraft{nodes[], edges[]}` | 强模型 + JSON mode | 否 |
| 3 | `relate` | KnowledgeDraft | `KnowledgeGraph`（补边/去重/分层） | 强模型 | 可（直连 extract 结果） |
| 4 | `plan` | KnowledgeGraph + 目标 | `LearningRoute{phases[], order[]}` | 强模型 | 否 |
| 5 | `confirm` | 用户操作 | `ConfirmedPlan`（人工编辑后的定稿） | 无 LLM | **用户必过** |
| 6 | `layout` | ConfirmedPlan | `WorldLayout`（分区/坐标/路径） | **确定性算法** | 否 |
| 7 | `materialize` | WorldLayout | `space_objects` 落库 | 无 LLM | 否 |

### 5.2 契约要点

- **节点 ID 由后端生成**（ULID），LLM 只填 `temp_id`，服务端做映射。杜绝模型编造/复用 ID。
- **边的两端必须存在于 nodes**，校验失败 → 一次自动修复（把非法边丢回模型让它重选端点），仍失败则丢弃该边并记 `repair_log`。
- **数量护栏**：`8 ≤ nodes ≤ 60`（一期；超出按重要度截断 + 标记 `truncated`）。防止 400 节点把城市撑爆。
- **每个节点必须带**：`title`、`summary(≤120字)`、`difficulty(1-5)`、`domain`、`source_refs[]`。缺 `source_refs` 的节点标 `unsourced`，UI 上必须可见——这是「可验证」的落地。
- **提示词版本化**：`ai/prompts/v1/extract.md` + `meta.json{version, model, temperature, schema_hash}`，写入 `job_events` 以便回溯。

### 5.3 结构化输出三段式保障

```
LLM raw → ①JSON 提取（容忍 markdown fence）
        → ②Pydantic 校验（类型/范围/必填）
        → ③语义校验（引用完整、无环、数量区间、去重）
        → 任一失败：带错误信息重问一次（repair prompt）
        → 二次失败：降级策略（extract 降级为「只保留合法节点」）
```

### 5.4 确定性布局（唯一允许「生成世界」的地方）

```
输入：KnowledgeGraph + LearningRoute
1. 域聚类：按 domain 分桶 → 每个 domain = 一个 district
2. 分区定位：district 按 phase 顺序沿螺旋排布（保证路线感）
3. 建筑指派：difficulty → archetype（1-2 基础楼 / 3-4 实验楼 / 5 核心塔）
4. 建筑落位：district 内 Poisson-Disk 采样，冲突则外扩环
5. 道路：edges → 每 district 内 MST + 跨区主干道（连接 district anchor）
6. 记忆物：每个 node 一个 artifact，贴在所属建筑入口
7. 输出坐标全部量化到 0.5u 网格（避免浮点抖动）
```

全程无 LLM，纯函数，同一图必得同一城（可快照对比）。

---

## 6. 数据库（概览，详见 04）

核心表：`users` `goals` `sources` `jobs` `job_stages` `job_events` `knowledge_nodes` `knowledge_edges` `learning_routes` `worlds` `cities` `districts` `space_objects` `rooms` `sessions` `messages` `artifacts` `reviews`。

**分离原则落地**：
- `knowledge_nodes` 只有认知属性，**无坐标字段**
- `space_objects` 只有空间属性（`node_id` + transform + archetype），**无知识内容**
- 删除世界重建 → 只删 `worlds/cities/districts/space_objects`，知识不丢；反之亦然

---

## 7. API 设计（概览，详见 05）

- 统一前缀 `/api/v1`
- 资源式 REST + 一个 SSE 通道 `/api/v1/jobs/{job_id}/events`
- 错误体 RFC7807：`{type, title, status, detail, trace_id}`
- 长任务一律返回 `202 + {job_id}`，不阻塞
- 分页：`?cursor=&limit=`（不用 offset，避免生成中数据漂移）

---

## 8. 目录结构

```
nebulacity/
├── apps/
│   ├── web/
│   │   ├── src/
│   │   │   ├── app/{router.tsx, providers.tsx, layout/}
│   │   │   ├── pages/{universe,acquire,plan,explore,learn,train}/
│   │   │   ├── features/{knowledge,world,session,memory,sse}/
│   │   │   ├── engine/{canvas,scene,objects,assets,layout,interaction,perf,fallback}/
│   │   │   ├── core/{api,schema,store,utils}/
│   │   │   ├── design/{tokens.css, primitives/}
│   │   │   └── main.tsx
│   │   ├── public/glb/
│   │   └── vite.config.ts
│   └── api/
│       ├── app/  (上文 4.1 结构)
│       ├── migrations/            // alembic
│       ├── tests/
│       └── pyproject.toml
├── packages/
│   └── contracts/                 // 由后端 openapi 生成的 TS 类型 + zod
│       ├── openapi.json
│       └── src/types.ts
├── assets-src/                    // Blender 源文件（不进前端包）
│   ├── buildings/  props/  artifacts/
│   └── export.py                  // 批量导出 + Draco 压缩约定
├── docs/                          // 本套文档
├── docker-compose.yml             // pg + api + web(dev)
└── Makefile
```

**contracts 单向生成**：`make contracts` → 后端导出 openapi → openapi-typescript → 前端类型。前端不手写后端 DTO。

---

## 9. 关键技术选型及理由

| 领域 | 选择 | 理由 | 放弃项及原因 |
|---|---|---|---|
| 3D 框架 | R3F + Drei | 声明式与 React 状态天然对齐；Drei 提供 OrbitControls/LOD/Instances | 裸 Three：命令式状态同步成本高；Babylon：生态与 React 集成弱 |
| 状态 | TanStack Query + zustand | 服务端/客户端状态分离 | Redux：模板负担；Context 全量：重渲染失控 |
| Schema | Pydantic v2 + zod（双端） | 后端权威、前端校验同源语义 | 只靠 TS 类型：运行时无保护 |
| ORM | SQLAlchemy 2.0 async | 类型友好、成熟迁移链 | Tortoise：生态小 |
| 向量 | pgvector | 一期规模无需独立向量库，少一个组件 | Milvus/Qdrant：运维成本 |
| 图关系 | PG 递归 CTE + 邻接表 | 图规模 ≤ 数千节点，CTE 足够 | Neo4j：PRD 明确不做 |
| 任务 | 任务表 + asyncio | 一期够用、可观测 | Celery/Redis：多两个服务 |
| 实时 | SSE | 单向推送足够、穿透代理友好 | WebSocket：双向需求不存在 |
| 构建 | Vite | 快、R3F 生态默认 | Next SSR：3D 客户端渲染为主，SSR 收益低 |
| 样式 | CSS 变量 token + 少量 utility | 设计系统可控，避免原子类污染 3D 覆盖层 | 重型 UI 框架：视觉会被拉平 |

---

## 10. 性能优化方案

### 10.1 前端渲染

| 手段 | 目标 | 实现 |
|---|---|---|
| 资产分级 + 懒加载 | 首屏 < 3s | 只加载当前层级 GLB；`Suspense` + 骨架 |
| InstancedMesh | 同屏对象 ≤ 30 draw call | 路灯/管道/晶体全部实例化，矩阵在 `useLayoutEffect` 一次写入 |
| LOD | 远处建筑降面 | Drei `<Detailed>`，3 级 |
| 视锥 + 距离剔除 | 不可见不渲染 | R3F 默认视锥；额外按 district 分组 `visible` 切换 |
| 材质合并 | 减少状态切换 | 同材质建筑合并为 geometry group |
| 后处理按档位 | 低端机保 30fps | PerfGovernor 动态关 Bloom |
| 冻结静态场景 | 省 GPU | 相机静止 2s 后 `frameloop="demand"` 暂停渲染 |
| DOM 标签虚拟化 | 大量标签不卡 | 只渲染视野内前 20 个标签 |

### 10.2 后端 / AI

| 手段 | 实现 |
|---|---|
| 阶段快照复用 | `input_hash` 命中直接跳过 |
| 提示词瘦身 | 只传必要上下文；extract 分片处理长文本（按 8k token 切片，结果合并去重） |
| 并发受限 | `asyncio.Semaphore(3)` 限制 LLM 并发，避免 429 |
| 成本记账 | 每次调用写 `llm_calls{tokens_in, tokens_out, cost}`，可按 job 汇总 |
| 缓存 embedding | `(text_hash, model)` 唯一索引，命中复用 |
| 查询优化 | 世界快照一次查询 + join，避免 N+1；`space_objects` 按 `city_id` 分区索引 |

### 10.3 首屏预算（一期验收指标）

| 指标 | 目标 |
|---|---|
| 宇宙首页 LCP | ≤ 2.5s（本地 dev 环境放宽到 3.5s） |
| 进入城市可交互 | ≤ 4s（含 GLB） |
| 城市稳态帧率 | high ≥ 50fps / medium ≥ 40fps（M 系列或同级独显） |
| 世界生成（20 节点） | ≤ 90s，其中布局 < 200ms |

---

## 11. 错误处理与任务恢复

### 11.1 错误分类与响应

| 类别 | 例 | 前端表现 | 后端行为 |
|---|---|---|---|
| 校验错 4xx | schema 不合法 | 字段级高亮 | RFC7807，不重试 |
| 权限 401/403 | token 过期 | 静默刷新一次，失败跳登录 | — |
| 冲突 409 | 世界已存在 | 提示「已生成，前往查看」 | 返回已有 id |
| 上游失败 502 | LLM 超时/限流 | 阶段卡显示「重试」 | 指数退避 3 次（1s/4s/16s），仍失败标 stage failed |
| 内部 500 | 未捕获 | 全局错误边界 + trace_id | 落 `error_log`，job 标 failed |

### 11.2 恢复路径表

| 中断点 | 恢复方式 | 用户可见行为 |
|---|---|---|
| 浏览器关闭（生成中） | 重进 `/plan/:jobId` 重连 SSE，补发 `since_event_id` 之后的事件 | 进度条从断点继续，不重跑 |
| SSE 断线 | 指数退避重连（1s→30s 上限），带 `Last-Event-ID` | 顶部细条提示「重连中」 |
| LLM 阶段失败 | 阶段级重试按钮 → `POST /jobs/{id}/retry?stage=extract` | 只重跑该阶段 |
| 服务重启（job running） | 启动时把所有 `running` 且 `heartbeat_at` 超 60s 的 job 重置为 `queued` | 自动续跑，事件流补 `job_resumed` |
| 布局算法异常 | 回滚世界为 `draft`，保留知识图 | 「世界重建」入口 |
| 数据不一致 | `POST /worlds/{id}/validate` 返回 diff，人工确认重建 | 明确列出哪个 node 缺对象 |

### 11.3 幂等与并发

- 世界生成：`worlds(goal_id)` 唯一约束，重复请求返回 409 + 现有 id
- 阶段重试：`input_hash` 相同则快照复用，但允许 `force=true` 强制重跑
- 用户编辑计划 vs 后台生成：计划确认后锁定 `learning_routes.locked_at`，生成中拒绝编辑返回 423

---

## 12. 可观测性

| 层 | 手段 |
|---|---|
| 前端 | 关键交互打点（进入城市/入房/开始训练）；`web-vitals` 上报 |
| 后端 | structlog JSON，每请求 `trace_id`；慢查询 > 200ms 记 warn |
| AI | 每次调用记 tokens/耗时/模型/提示词版本；阶段耗时瀑布 |
| 任务 | `job_events` 即天然链路日志，可在 `/plan/:jobId` 的「技术详情」展开 |

一期不做：Prometheus/Grafana/分布式追踪。用日志 + 表即可，接入点留好。

---

## 13. 一期明确不做（防蔓延）

- 多用户实时协作 / 分享链接
- 移动端适配（仅保证 1280 宽以上可用）
- 多星球并行（只做 1 个 AI Engineering Planet）
- 语音输入、TTS 朗读
- Neo4j、微服务、K8s
- LLM 直接生成 3D 资产（美术资源由 Blender 手工资产库提供）

---

## 14. 实现现状（M4.5 · 持久化与跨模块契约）

### 14.1 三个 Protocol 取代具体类依赖

跨模块依赖从「import 具体实现」改成「依赖 Protocol」：

| Protocol | 文件 | 方法数 | 实现 |
|---|---|---|---|
| `PlanStorePort` | `backend/app/knowledge_plans/store.py` | 3 | `PlanDraftStore`（内存）/ `PgPlanDraftStore` |
| `AcquisitionStorePort` | `backend/app/acquisition/store.py` | 21 | `InMemoryAcquisitionStore` / `PgAcquisitionStore` |
| `GraphStore` | `backend/app/knowledge_graph/store.py` | 11 | `InMemoryGraphStore` / `PgGraphStore` |

`PlanStorePort` 刻意只声明 3 个方法（`get` / `list_for_owner` / `versions`）——契约面越大，跨模块就越容易顺手用上「只有内存实现才有」的便捷方法。

### 14.2 deps 层按后端切换

```python
_store = PlanDraftStore()             # mock 后端，进程内
@lru_cache(maxsize=1)
def _pg_store() -> PgPlanDraftStore:  # postgres 后端，进程级复用
    ...

def get_plan_store() -> PlanStorePort:
    return _pg_store() if _use_postgres() else _store
```

端点签名不变：它们要的是 Protocol，具体实现由 `REPOSITORY_BACKEND` 决定。

### 14.3 启动恢复

`lifespan` 启动即调 `recover_jobs()`：

- `status='running'` → `failed` + `error_code='process_restarted'`（上个进程已退出，任务不可能自己走完）
- `status='pending'` → 只计数，**不自动重跑**（避免重启瞬间打光外呼配额，等人工 retry）

### 14.4 事务边界在 Store，不在 Service

`commit_draft_atomic` 在 `unit_of_work` 内完成「预检版本冲突 → 校验绑定 → 清旧节点 → 建节点/关系/绑定/冲突 → 建版本 → 改草稿状态」。校验前置在**任何写入之前**：`not decision.can_commit` 直接抛异常，一个字节都不落库。

### 14.5 归属解析收敛

```
Authorization: Bearer <jwt>   ─┐
X-Plan-Owner: <name>          ─┴→ resolve_identity(...) → OwnerIdentity(owner, authenticated, source, subject)
```

`AUTH_MODE=header`（默认）：有 Authorization 用它，否则用 `X-Plan-Owner`，都没有则 `anonymous`。
`AUTH_MODE=jwt`：只认 HS256 验签通过的 token，无 token 一律匿名，**不回退 X-Plan-Owner**。
`ENVIRONMENT=production` + `AUTH_MODE=header` → 启动即 `RuntimeError`。

`repository.py` 层的**每个查询都把 owner 放进 WHERE**，越权在数据访问层就被挡住，不靠 Service 记得过滤。


---

## 15. M5.2 规划层架构（实现现状，实测为准）

### 15.1 分层与依赖方向（单向无环）

```
API      endpoints/world_planning.py（只 DTO + 异常翻译）
         deps_world_planning.py（Annotated[T, Depends(f)] 注入）
   ↓
Service  world_planning/service.py::PlanningService（九步编排 + 状态机）
   ↓
Domain   context / prompts / clustering / districts / buildings / spatial / validator / assembler
   ↓
Persist  store.py（Protocol + 内存）/ repository.py（只 flush）/ pg_store.py（短事务）
   ↓
Model    app/models/world_planning.py（2 张表）
```

硬边界：`app/world_planning/*` 不 import 知识图谱的写接口；只读面经 `GraphVersionSource`（仅 `get_version` / `list_versions`）注入，类型层面保证「规划不写知识库」。AI Provider 不写库，`_ask()` 只返回建议对象。

### 15.2 与 M5.1 的三处加法式接缝

1. `SemanticPlan.room_plan`（`dict[str, list[str]]`，默认空）—— 规划层指定「哪栋楼收哪些成员节点」。
2. `layout._split_by_room_plan()` —— 房间分配先按规划分组，再轮流填未规划者；三条防御保证不丢节点、不重复归属、不引用不存在的节点。
3. `builder.assemble_blueprint(semantic_plan=...)` —— 可选参数，不传时 M5.1 行为逐字节不变。

实测接缝后 `test_world.py` 25 项仍全绿；静态城市与 `SceneCanvas` / `BuildingInstance` / `InteriorScene` / `CameraRig` 均未触碰。

### 15.3 持久化与幂等

`world_plan_drafts` + `world_plan_versions` 双表快照（同 M4.5 计划草稿模式）；`owner` 为字符串非 FK；`UNIQUE(owner, slug)` + `UNIQUE(owner, idempotency_key)` 双保险；`revision` 乐观锁；每个 Store 方法短事务，不跨请求持锁。

---

## 16. M5.4 前端装配层架构（实现现状，实测为准）

### 16.1 四层职责（单向，每层只认识下一层）

```
API      api/layouts.ts（只 HTTP + 错误解析）
   ↓ 原始 JSON
Adapter  scene/adapter.ts（JSON → 领域形状；不碰 three）
   ↓ SpatialLayoutResult
Assembly scene/assembly.ts（领域 → RenderSceneData；不 import three）
   ↓ RenderSceneData
Render   engine/scene/AssembledCity.tsx + engine/SceneCanvas.tsx（→ 组件 → Mesh）
```

**为什么 Adapter 与 Assembly 拆成两层**：Adapter 处理「后端的 JSON 长什么样」，Assembly 处理「场景该怎么组织」。M5.1 的 `blueprintAdapter.ts` 就是因为两者耦合，改渲染需求要动 DTO 解析。M5.4 分开后，`layers`/`diff`/`themeSignature` 这些装配概念不会渗进 DTO 层。

**为什么不 import three**：装配是纯数据变换，40 项测试在 Node/jsdom 下跑，不启 WebGL。若 `assembly.ts` 依赖 three，"数据对不对"就无法脱离浏览器验证。

### 16.2 九模块与文件映射

| 模块 | 文件 | 关键约束 |
|---|---|---|
| A Asset Registry | `scene/assetRegistry.ts` | 程序化资产 `uri: null`；重复 `assetId` 抛错 |
| B Asset Selector | `scene/assetSelector.ts` | 评分 0.65 尺寸 + 0.30 标签 + 0.05 版本；`minScore=0.45`；兜底链两级 |
| C Scene Assembly | `scene/assembly.ts` | 七步；`themeOverride` 优先于资产材质；布局 warning 一条不吞 |
| D Scene Object Registry | `scene/objectRegistry.ts` | `sceneObjectId = ${entityType}:${entityId}`；**无 three UUID** |
| E Material & Lighting | `scene/materialTheme.ts` | 五主题；只改 4 个 glow 槽位；`applyThemeToPool` 就地改不 new |
| F R3F Adapter | `scene/adapter.ts` + `engine/scene/*` | Mesh 不发 HTTP；`useFrame` 不 setState |
| G Async Asset Loading | `scene/assetLoader.ts` | 缓存/超时(8s)/重试(2次)/fallback/`disposeAll`；URI 白名单 |
| H Performance & LOD | `scene/perfStats.ts` + `scene/lod.ts` + `engine/scene/ScenePerfBridge.tsx` | **DPR 只由 `PerfGovernor` 管**；`ScenePerfBridge` 只读 `gl.info.render` 与 `delta` |
| I Versioning & Incremental | `scene/assembly.ts`（`SceneVersion` / `diffScene` / `assemblePartial`） | 六段指纹；`objectFingerprint` 不含 `renderState`/`visible` |

### 16.3 状态流与回退

```
App.tsx  readLayoutId()（?layout= > VITE_LAYOUT_ID > null）
   ↓ layoutId 非空才 enabled
useAssembledScene  idle → loading → ready | error
   ↓ 契约前置：isCompatibleLayout（主版本）+ hasUsableCoordinateContract（axisUp='y' & groundPlane='xz'）
   ↓ setLayout({ ...detail.layout, layoutId: detail.summary.layoutId })   ← 几何哈希换 store slug
assembleScene → RenderSceneData
   ↓
SceneCanvas  dataSource === 'assembled-layout' ? <AssembledCity/> : 静态城市分支
   ↓ status === 'error'
App 自动 setDataSource('static-city')（不白屏）
```

**竞态防护**：`useAssembledScene` 用 `seqRef` + `AbortController`，迟到的旧响应直接丢弃（同 `CityDataContext.loadBuildingDetail` 的模式）。

### 16.4 三条硬边界（写进 `MODULE_DEPENDENCIES.md`）

- `scene/*` **不 import three**；一切 three.js 调用关在 `engine/` 里。
- `assembly.ts` 是**唯一**把 `SpatialLayoutResult` 转成 `RenderSceneData` 的地方。
- `engine/scene/*` 不发 HTTP、`useFrame` 不 `setState`；数据只从 props 来，交互只往回调走。

### 16.5 旧路径兼容

`SceneCanvas` 新增 4 个 props 全可选（`dataSource` / `assembledScene` / `onSelectBusinessId` / `onSceneReport`），`BuildingInstance` 新增 2 个全可选（`businessId` / `businessDistrictId`）。不传时走原有分支，`userData` 条件展开保证与 M2 逐字相同。`CameraRig` / `InteriorScene` / `DeepSpace` / `CityProps` / `RoadNetwork` / `PerfGovernor` **一行未改**。

---

## 17. M5.5 学习闭环架构（实现现状，实测为准）

### 17.1 后端分层（单向，纯函数与 IO 严格分开）

```
api/v1/endpoints/learning.py   只做 HTTP：路径参数、Query 校验、异常翻译
   ↓
api/v1/deps_learning.py        owner / store / service 装配（PG 与内存双实现切换）
   ↓
learning/service.py            编排：取数、校验、幂等、事务边界、DTO 组装（1,129 行）
   ↓
learning/{space,mastery,scheduler,rubric,prompts}.py   纯函数：无 IO、无 store、无 AI
learning/{store,repository,pg_store}.py                持久化：协议 + 两实现
   ↓
layout/store.py（只读 run.layout）+ world_planning/store.py（只读草稿 room_groups）
ai/services/ai_service.py（只读，不写库）
```

**为什么四个算法模块必须无 IO**：掌握度、复习调度、评分权重、空间派生这四件事是产品语义的核心，必须能被穷举单测。它们一旦 import 了 store 或 AI，「算得对不对」就变成「跑起来才知道」。当前 `mastery.py`(198 行) / `scheduler.py`(292 行) / `rubric.py`(166 行) / `space.py`(239 行) 全部只依赖标准库与 `schemas.py` 的常量。

### 17.2 八模块与文件映射

| 模块 | 文件 | 关键约束 |
|---|---|---|
| A Spatial Navigation | `apps/web/src/navigation/navigationState.ts`(253) + `navigationStore.ts` + `useNavigation.ts` | 纯函数 reducer；五级层级；`camera-settled` 序号不匹配即丢弃（可中断）；只在四个引用变化时广播 |
| B Knowledge Space Interaction | `backend/app/learning/space.py`(239) | 城区→建筑→房间三层；`unit_id` 去重保留 `node_refs` 更多者；建筑 `node_ref` 用 `source_node_ref`（不是 `building_id`，草稿重排会变） |
| C Spatial Memory Encoding | `learning/prompts.py`(374) + `service.py::generate_cue/update_cue` | 五字段结构化校验；失败保留原内容并回 `fallbackReason`；`provider/model` 仅在 `ai_participated` 时写入 |
| D Active Recall Engine | `learning/rubric.py`(166) + `prompts.py::GRADING_SYSTEM` | 七题型七套维度；**模型只判 `met`/`partial`/`missed`，总分由后端按写死权重算**；`must_hit` 未命中封顶 0.4 |
| E Learning Progress Engine | `learning/mastery.py`(198) | `MasteryInput` **类型上无时长字段**；`evidence × volume + prior × (1-volume)` 再乘复习一致性；单次影响 `1/Σw` 可算 |
| F Spaced Repetition Engine | `learning/scheduler.py`(292) | SM-2 变体；`quality_of` 六档；ease 钳 `[1.3, 2.8]`；间隔钳 `[1, 180]`；**每次影响都写 reason**，末条恒为风险+优先级 |
| G Learning UI Integration | `apps/web/src/ui/learning/`(7 文件 1,137) + `types/learning.ts::learningVisual` | 五态唯一入口；`.learn-state--{not-started,learning,mastered,weak,due}` |
| H Learning Record & Data Integrity | `learning/service.py::submit_attempt` + `models/learning.py` | 幂等检查在调模型**之前**；一次 `unit_of_work` 写 progress + attempt；`(owner, attempt_id)` 唯一 |

### 17.3 提交答题的完整链路（唯一的写路径）

```
find_attempt(attempt_id, owner)   命中 → _replay 原样返回（不调模型、不改掌握度）
→ get_question(question_id)       题与 node_ref 不匹配 → 422；多选题空答案 → 422
→ _evaluate()                     多选走 auto_grade_choice（零 AI 调用）
                                  其余走 AI 只取维度判定 + 证据摘录
                                  模型失败/维度为空 → local_grading 词面兜底
→ rubric.evaluate()               后端按 RUBRIC_TEMPLATES 权重算分；mustHit 未命中封顶 0.4
→ _recent_scores()                最近 8 次已评分成绩（倒序加权）
→ mastery.compute_mastery()       evidence → volume → base → consistency → score → status
→ scheduler.plan_review()         质量分 → ease → 间隔 → 优先级 → 风险 → reasons[]
→ store.save_progress()           整行写：计数/掌握度/复习计划一次落地
→ store.create_attempt()          答题记录留档（evaluation + review_snapshot）
```

**三条不可越界的顺序**：幂等在模型之前（重试不产生模型调用）、评分在掌握度之前（失败不污染掌握度）、掌握度在复习计划之前（计划要用新掌握度）。

### 17.4 前端数据流

```
App.tsx  layoutId（?layout= > VITE_LAYOUT_ID > null）
   ↓ layoutId 非空才渲染「学习闭环」入口
LearningPanel（Tab：城市状态 / 记忆线索 / 主动回忆 / 进度与复习）
   ↓
state/useLearning.ts       useLearningSpace / useLearningDashboard / useLearningNode
   ↓                       attemptIdRef 持幂等键，交卷成功即清空
api/learning.ts → api/client.ts（apiGet 读 / apiWrite 写）
   ↓
navigation/useNavigation.ts → navigationStore（useSyncExternalStore 旁路，不用 Context）
```

**为什么导航不用 Context**：镜头命令是高频的（每帧都可能 `camera-settled`），Context 一变整棵树重渲染。`navigationStore` 用 `useSyncExternalStore` + 两套 listener 集合（`subscribeNavigation` / `subscribeCamera`），且只在 `location`/`history`/`route`/`routeIndex` 四个引用变化时广播结构变化 —— 纯镜头相位变化只通知 `useCameraPhase()`。

**导航态与学习态物理隔离**：`navigation/*` 里一个字段都不含掌握度/答题/复习；`useLearning.ts` 不 import `navigationStore`。§七 第 5 条不靠约定，靠 import 图。

### 17.5 五态视觉语义（唯一映射入口）

```ts
learningVisual(progress): 'not-started' | 'learning' | 'mastered' | 'weak' | 'due'
```

优先级：`due`（`nextReviewAt` 真实存在且已过期）> `weak`（`masteryScore < 0.5` 且已开始）> `mastered` > `learning` > `not-started`。

**修掉的缺陷**：初版把 `nextReviewAt === null` 当作「待复习」，导致刚答完题（后端还没排下一次复习）的节点全部闪脉冲动画。现在只有真实存在的过期时刻才算 `due` —— 这是「视觉状态必须与真实学习状态对应」（§三 G）的具体落实。

### 17.6 四条硬边界（写进 `MODULE_DEPENDENCIES.md` §5.4）

- **导航状态与学习状态不共享 store**：两个 store 互不 import。
- **`MasteryInput` 没有时长字段**：学习时长只在 `ProgressRecord.learning_duration_ms` 累加展示，类型层面无法进入掌握度。
- **AI 只产候选，不写库**：`CueContent` / `QuestionBatch` / `GradingResult` 都是待校验候选；落库一律经 `service.py` 重新分配 ID/序号/权重。
- **分数只能由 `rubric.evaluate()` 算**：LLM 只给维度判定与证据，权重在 `RUBRIC_TEMPLATES` 写死，前端不重算总分。

### 17.7 旧路径兼容

`KnowledgeDetail` 只新增一个可选 prop `onStartLearning`：不传时渲染「学习闭环需要先打开一个已生成的布局」提示，传了才渲染按钮。`App.tsx` 的 `learningOpen` 默认 `false`，`layoutId` 为空时不渲染任何学习入口 —— **静态城市路径（默认）与 M5.4 装配路径逐字未变**。后端 12 条端点全部新增，无既有端点签名改动。

---

## 18. M5.6 世界演化引擎架构（实现现状，实测为准）

### 18.1 核心原则与其物理实现方式

M5.6 的原则是两句话：**知识变化驱动世界结构变化，学习状态变化驱动世界表现变化**。这两句在代码里的落地方式是「一个检测器只产一类操作」，而不是靠注释与约定：

| 变化来源 | 检测器 | 产出的 `operation` | 产出的 `entity_type` |
|---|---|---|---|
| 知识图谱 / 布局 | `evolution/detectors.py` | `CREATE` / `UPDATE` / `DELETE` / `RELINK` / `REPOSITION` | `district` / `building` / `room` / `anchor` / `route` |
| 学习状态 | `evolution/learning_detector.py` | **只有** `VISUAL_STATE_UPDATE` | **只有** `visual` |

`learning_detector.py::diff_learning_progress` 的每个返回分支都硬编码 `operation="VISUAL_STATE_UPDATE"` 与 `entity_type="visual"`，代码里没有「如果掌握度掉到 0 就删楼」这类分支可以走。想加新视觉态是往五态枚举里加值；想加结构操作得先改这个文件的 `operation=` 字面量 —— 那是显眼的、必须评审的动作。

**答错题永远不会删楼**，靠的是这段代码没有删楼的路径，不是靠 code review 提醒。

### 18.2 后端分层（六个模块 + 三个纯函数）

```
api/v1/endpoints/evolution.py     只做 HTTP：Body 校验、owner 一致性、异常翻译
   ↓
api/v1/deps_evolution.py          owner / writer 闸门 / store / service 装配
   ↓
evolution/service.py              编排（438 行）：检测 → 规划 → 校验 → prepare 幂等 → 单事务执行 → 历史 → 回滚
   ↓
evolution/detectors.py            纯函数 201 行：图谱与布局的结构 diff
evolution/learning_detector.py    纯函数 138 行：学习进度 → 五态视觉投影
evolution/planner.py              纯函数  97 行：六类操作排序 + 五项 error / 两项 warning 校验
   ↓
evolution/{store,repository,pg_store}.py   持久化：协议 + 内存实现 + PG 实现
core/uow.py                                 PG 路径的单事务边界
models/{evolution,world}.py                 三张新表 + worlds.current_evolution_version
```

**三个纯函数模块零 IO**：`detectors` / `learning_detector` / `planner` 只依赖标准库与 `schemas.py` 的常量。六个检测/规划分支能在无数据库、无 AI 的情况下穷举单测 —— 当前 `test_evolution.py` 的 e01–e03 就是这么跑的。

**`service.py` 是唯一同时持有 store 与 session_factory 的模块**：执行器要在**一个事务**里做四件事（锁 → CAS 更新 worlds → 写 operations → 写 history），而 `store` 的每个方法各自开短事务（M5.3/M5.5 的既有约定）。所以 PG 路径必须绕过 store，直接拿 `session_factory` 起 UoW 用 `repository`。

> **实测坑**：`_use_pg` 的判据是 `session_factory is not None`，不是 `isinstance(store, PgEvolutionStore)`。`deps_evolution.py` 因此必须传 `get_session_factory()`（一个 sessionmaker 工厂），**不能传当场那个 `session`**。传 session 会被判定成内存模式，`_execute_memory` 会写出「非事务」的执行结果 —— 单测能过，并发下会覆盖。

### 18.3 六模块与文件映射

| 模块 | 文件 | 关键约束 |
|---|---|---|
| M5.6.1 Knowledge Change Detector | `evolution/detectors.py`(201) | 稳定键用 `source_ref`/`slug`/`canonical_name`，不用数组下标；只比语义字段（`canonical_name`/`category`/`difficulty`/`definition`），运行期噪声（置信度、生成时间）显式剔除，否则 checksum 抖动会产生重复 run |
| M5.6.2 Learning State Change Detector | `evolution/learning_detector.py`(138) | 五态优先级 `due > weak > mastered > learning > not-started`；`due` 要求 `attempts > 0` 且真实过期；**只产 `VISUAL_STATE_UPDATE`**；阅读时长不参与 |
| M5.6.3 World Evolution Planner | `evolution/planner.py`(97) | 排序固定 `DELETE→CREATE→RELINK→REPOSITION→UPDATE→VISUAL_STATE_UPDATE`（先删后建避免 ID 冲突、视觉最后以免中间态闪错色）；五项 error 两级 warning；**校验器同时接受 `visualState` 与 `visual_state`** |
| M5.6.4 Incremental Evolution Executor | `evolution/service.py::_execute_pg`(438) | 单 UoW + `pg_advisory_xact_lock` + CAS `WHERE current_evolution_version = base_version`；`rowcount != 1` 抛 409；**三件套缺一不可** |
| M5.6.5 Evolution Version & History | `evolution/service.py::rollback`/`history`/`compare` + `models/evolution.py` | 回滚是 `current + 1` 新版本 + `action="rollback"` 历史，**原 evolve 记录不删**；`uq_evolution_history_version` 保证一版本一行 |
| M5.6.6 Visual Evolution Adapter | `apps/web/src/scene/evolutionAdapter.ts`(239) | 两条独立入口（视觉态 / 结构态）互不调用；不 import three；未知 `buildingId` 记 `skipped` 不建楼；`createEvolutionVisualStore` 同版本不通知 |

### 18.4 一次完整演化的九步链路

```
detect_knowledge()    → diff_graph_snapshots + diff_layouts_for_evolution → ChangeSet(含 checksum)
detect_learning()     → diff_learning_progress → ChangeSet(全 VISUAL_STATE_UPDATE)
→ plan_changes()      六类操作排序，每条带 seq（从 1 连续）
→ validate_plan()     五项 error 两项 warning；有 error 则 422，不进 prepare
→ prepare()           idempotency_key_for(owner,world,base_version,checksum) → ensure_run("detected")
                      + add_operations(version=0 占位，供审计与回放)
→ execute()           ① status=="applied" → replay 短路（不推进版本、不调任何外部）
                      ② 请求 base_version 必须等于 record.base_version
                      ③ current_version 必须等于 base_version（否则 409）
                      ④ 单事务内：
                           pg_advisory_xact_lock(owner, world_id)
                           get_world(必须存在，否则 424)
                           UPDATE worlds SET current_evolution_version=target
                             WHERE id=? AND current_evolution_version=base_version
                           rowcount != 1 → 409 版本冲突
                           delete_operations_for_run（清 version=0 占位）
                           add_operations(version=target) + add_history(evolve, success)
                           update_run(status="applied", applied_at)
→ rollback(target)    0 <= target < current → 写 current+1 + history(rollback)；原记录保留
```

**为什么锁和 CAS 都要**：`pg_advisory_xact_lock` 解决「两个请求同时进入事务」，CAS 解决「拿到锁之后仍然读到旧版本」（例如锁释放后前一个事务已提交但本事务的快照仍指向旧值）。只做锁，在连接池跨进程场景下仍可能覆盖；只做 CAS，并发冲突会变成高频 409 噪音。两者一起用才是「既不覆盖、也不频繁失败」。

**为什么 `prepare` 与 `execute` 共用 `(run_id, seq)`**：`prepare` 落 `version=0` 的占位操作是审计需要（能回答「计划了什么」），`execute` 落 `version=target` 的真实操作。两者都用同一个 `seq` —— 所以 PG 会撞 `uq_evolution_operation_run_seq`。内存 store 的「同键覆盖」语义掩盖了这个冲突，**只有 PG 专项能暴露**。修法是 `execute` 在 `add_operations` 前先调 `repository.delete_operations_for_run()`。

### 18.5 三类版本号（不可混用）

| 字段 | 表 | 含义 | 谁推进 |
|---|---|---|---|
| `revision` | `world_blueprints` / `world_planning_drafts` 等 | 行级乐观锁，防同版本覆盖 | 每次写该行 |
| `current_blueprint_version` | `worlds` | 结构定义第几版（蓝图换代） | M5.1 生成蓝图 |
| `current_evolution_version` | `worlds`（M5.6 新增） | 世界第几次变化（演化次数） | M5.6 执行器 CAS |

**为什么必须分开**：一次演化可能只改视觉状态、不动结构（`current_blueprint_version` 不变但 `current_evolution_version` 前进）；一次蓝图重生成可能不产生任何用户可见的演化。混用一个版本号会让「回滚到蓝图 v2」与「回滚到演化 v3」产生语义歧义 —— 到底回滚的是结构定义还是世界状态。

### 18.6 前端数据流（两条独立通道）

```
视觉态（学习驱动）：
POST /evolution/visual-state ──→ applyVisualStates(scene, response)
                                  只改受影响建筑 renderParams（五态）
                                  未变对象保持原引用（引用相等即不重渲染）
                                  failed 降级 not-started；未知 buildingId 记 skipped
                                ──→ createEvolutionVisualStore（useSyncExternalStore 旁路）
                                ──→ R3F 按 renderParams 走 statusVisual 五态

结构态（知识驱动）：
detect → prepare → execute ──→ applyStructuralOperations(scene, nextLayout, operations, registry)
                                  只走 CREATE/UPDATE/DELETE/RELINK/REPOSITION
                                  VISUAL_STATE_UPDATE 与 entityType==='visual' 一律忽略并计数
                                ──→ assemblePartial 局部替换受影响实体
```

**两条通道互不调用**：视觉入口不产结构操作，结构入口不碰视觉字段。这是 §18.1 那条原则在前端的对应物 —— 后端靠「检测器不产结构操作」，前端靠「适配器分开两个函数」。

**不重建 Canvas、不动相机**：`applyVisualStates` 返回新的 scene 数据对象（纯数据，不改 Three 实例），`SceneCanvas` / `CameraRig` / `InteriorScene` 一行未改；`createEvolutionVisualStore` 在版本号相同时不通知订阅者，避免无意义重渲染。

**`createEvolutionVisualStore` 与 `navigationStore` 同构**：都是 `useSyncExternalStore` 旁路，不进 React Context。两者互不 import —— 镜头变化不触发视觉态订阅，视觉态变化不触发镜头命令。

### 18.7 五个真缺陷（实测发现，全部已修）

按「不修就会在生产上以错误方式静默运行」排序：

1. **`service.py::rollback` 用 `o.__dict__.copy()`**。`OperationRecord` 是 `@dataclass(slots=True)`，**没有 `__dict__`** → `AttributeError`，回滚 100% 崩。内存与 PG 都崩，但只有跑到 rollback 才暴露。修：`dataclasses.asdict(o)`。
2. **`planner.validate_plan` 只读 snake_case `visual_state`**。学习检测器产的是 camelCase `visualState`（出站用）→ 学习演化计划**永远 `INVALID_VISUAL_STATE`**，即「学习状态驱不动视觉」这条主链路在代码层面不通。修：`payload.get("visualState") or payload.get("visual_state")`。
3. **`prepare` 与 `execute` 撞 `uq_evolution_operation_run_seq`**。`prepare` 落 `version=0` 占位，`execute` 再插同 `(run_id, seq)` → PG `UniqueViolation`。**内存 store 同键覆盖掩盖了这个 bug，mock 模式 18 项全绿也发现不了** —— 只有 PG 专项能暴露。修：`repository.delete_operations_for_run()` + executor 先调用。
4. **`pg_store.add_operations` 把 `created_at=''` 写进 DateTime 列**。`OperationRecord.created_at` 默认空串，PG 拒绝空串 → 整条 operations 插入失败。修：空值时 `pop` 掉交给 `server_default`。
5. **前端测试夹具用 `objects[0]` 当建筑**。实测 `objects[0]` 是 district（城区先排序），断言「建筑变色」实际断言的是城区 —— **位置断言把测试固定到了实现顺序上**。修：按 `entityType === 'building'` 语义过滤。

另有两个 P0 级环境/契约问题：数据库停在 `d9f2a71c3e60` 导致 `worlds` 缺 `current_evolution_version` 列（`alembic upgrade head` 即修）；`test_evolution.py` 的 PG 夹具 insert world 时漏 `graph_id`/`config_signature`（NOT NULL）。

### 18.8 九条硬边界（写进 `MODULE_DEPENDENCIES.md` §6.4）

- 学习检测器不产结构操作（加视觉态可以，加结构分支必须先评审）。
- 演化引擎不写 `learning_*` 表。
- `node_ref` 映射不到真实建筑时跳过，不建楼。
- 执行器必须 `unit_of_work` + `advisory_lock` + CAS 三件套齐全，不拆短事务。
- `prepare` 与 `execute` 共用 `(run_id, seq)`，改这里必须跑 PG 专项。
- `EvolutionWriterDep` 覆盖 `detect/learning` 与 `visual-state`（判据是「是否处理私有数据」，不是「是否写库」）。
- `body.owner` 只作来源校验，绝不据此落库。
- 回滚幂等键含 `current`，同一目标在不同 current 下是新的合法回滚。
- `evolutionAdapter.ts` 不 import three（纯数据变换，jsdom 可测）。

### 18.9 未实现与已知限制

| 项 | 状态 | 说明 |
|---|---|---|
| 演化规划的 AI 建议 | **未实现** | M5.6.3 要求「AI 建议必经校验」，`validate_plan` 的五项 error / 两项 warning 已就位，但 planner 是纯确定性排序器，**链路零 AI 调用**。校验器是给未来 AI 路径预埋的闸门 |
| 快照自动拉取 | **未实现** | `detect/knowledge` 的 `beforeGraph`/`afterGraph` 必须由调用方传入；`GraphStore.get_version()` 形状匹配但未接线 |
| 回滚的逆向重放 | **未实现** | `rollback(target)` 只推进版本号 + 写历史 + 报区间条数，**不实际重放逆向操作**。「世界回到 v0」需后续实现 |
| 前端适配器生产调用 | **未接入** | `applyStructuralOperations` / `applyVisualStates` / `createEvolutionVisualStore` 只有测试调用；`useAssembledScene.ts` 仍每次全量重装配 |
| 五态到材质 | **未接入** | `statusVisual()` 五态写进 `renderParams`，但 `SceneCanvas` / `BuildingInstance` 未消费，`AssembledCity` 未传 `masteryStatus` |
| `compare` 净变化聚合 | **未实现** | 只比操作流水，CREATE 后 DELETE 出两条 item |
| 浏览器端演化 E2E | **未实现** | `test_evolution_e2e.py` 是 service 层全链路 + 适配器纯函数；五态是否真显示成金色/青色只有返回值断言，无截图比对 |
