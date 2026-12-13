# NEBULA CITY

> **Your Knowledge. Your Universe.** — 把知识体系映射成一座可以走进去的 3D 城市。

[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript&logoColor=white)](apps/web)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=white)](apps/web)
[![Three.js](https://img.shields.io/badge/Three.js-r169-000000?logo=three.js&logoColor=white)](apps/web)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.136-009688?logo=fastapi&logoColor=white)](backend)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](backend)
[![Tests](https://img.shields.io/badge/tests-283%20backend%20%C2%B7%2040%20frontend-2ea043)](backend/app/tests)

NebulaCity 是一个**空间记忆学习平台**。传统知识库把内容堆成列表，NebulaCity 把它摊成城市：每个城区是一个知识域，每栋建筑是一个知识主题，点击建筑进入内部房间阅读、作答、留下学习记录。核心假设很朴素——**空间位置是人类最古老的记忆编码方式**，把抽象知识挂到具体方位、建筑形态和路径依赖上，比线性列表更容易被回忆。

本项目是**可运行的工程原型**：前端是可交互的 WebGL 城市场景（非设计稿），后端是带真实 PostgreSQL 持久化、Alembic 迁移和集成测试的 FastAPI 服务。

![城市场景总览](apps/web/.shots/verify.png)

---

## 目录

- [AI 能力层](#ai-能力层)
  - [M4 代码总览](#m4-代码总览)
  - [M5.3–M5.5 代码总结](M5.3-M5.5-CODE-SUMMARY.md)
  - [M5.6 交付报告](M5.6-DELIVERY.md)
  - [四条贯穿全层的硬约束](#四条贯穿全层的硬约束)
- [核心设计决策](#核心设计决策)
- [系统架构](#系统架构)
- [技术栈](#技术栈)
- [数据模型](#数据模型)
- [API 参考](#api-参考)
- [快速开始](#快速开始)
- [配置项](#配置项)
- [测试与验收](#测试与验收)
- [目录结构](#目录结构)
- [渲染性能与画质档位](#渲染性能与画质档位)
- [已知边界](#已知边界)
- [路线图](#路线图)
- [设计文档](#设计文档)

---

## AI 能力层

M4 起后端在原有 9 个只读世界端点之上，多了三层 AI 能力，外加 M4.5 一层横切加固。前几层共用一套 `AIService` / Provider 基础设施（M4.1 建立），不另建 Client：

| 层 | 交付 | 端点 | 存储 |
|---|---|---|---|
| M4.1 AI Provider + 结构化输出 | 可插拔 `mock` / `openai_compatible` Provider、重试/退避/总超时、Schema 收口 | `POST /ai/playground`、`GET /ai/config`、`GET /ai/playground/schemas` | 无状态 |
| M4.2 知识计划生成 | 目标→领域→节点→关系→阶段五阶段流水线，Kahn 拓扑校验 | `POST /knowledge-plans/generate`、`GET/PATCH /knowledge-plans/{id}` 等 8 个 | **PG**（2 张表，M4.5 起） |
| M4.3 知识获取与证据引擎 | Discovery→Fetch→Parse→Chunk→Evidence→Verify→Grounding 七阶段 | `POST/GET /acquisition-jobs` 等 10 个 | **PG**（4 张表，M4.5 起） |
| M4.4 知识图谱 | 计划 + 证据 → 可审核草稿 → 九项校验 → 原子提交 → 版本快照 | `POST /knowledge-graphs/build` 等 9 个 | **全落 PG**（6 张表） |
| M4.5 持久化与契约收口 | Plan / Job / 证据 / 图谱全落 PG；三套 ID 统一；证据绑定六项校验；统一 owner 解析（header / JWT） | 端点零新增，行为收紧 | 全层 20 张表 |
| M5.1 世界蓝图 | `GraphVersion.snapshot` → 确定性布局 → 可复现、可校验、可版本化的 `WorldBlueprint`（区/楼/房/锚/连接五层 + `traceIndex` 反查） | `POST /worlds` 等 8 个 | **PG**（3 张表） |
| M5.2 世界规划 | 图谱 → AI 语义建议（可降级为规则）→ 可审核 `PlanningDraft` → 十二项强制校验 → 确认后才产 `WorldBlueprint` | `/world-planning` 9 个 | **PG**（2 张表） |
| M5.3 程序化布局 | `PlanningDraftContent` → 城区/建筑落位、AABB+OBB 碰撞、A\* 物理路径、八项质量指标、增量 diff | `/layouts` 9 个 | **PG**（2 张表） |
| M5.4 场景装配层 | `SpatialLayoutResult` → `RenderSceneData`；资产注册表/选择器/对象注册表/五主题/异步加载/LOD/增量 | 端点零新增（纯前端） | 无表 |
| M5.5 学习闭环 | 空间单元派生 → 线索 → 题目 → 交卷评分 → 掌握度 → SM-2 变体复习排程 → 复习队列 | `/learning` 12 个 | **PG**（4 张表） |
| M5.6 世界演化 | 知识变化驱动结构、学习变化只驱动视觉；规划 → 校验 → 单事务执行（lock+CAS）→ 版本历史 → 回滚追加 | `/evolution` 11 个 | **PG**（3 张表 + `worlds` 一列） |

M4.3 的核心契约：**模型产出只是候选**。每条 claim 必须引用真实 chunk，服务端四项校验（source 存在 / chunk 归属 / 摘录存在 / location 匹配）全过才落证据，Grounding 四状态 `supported` / `partially_supported` / `unsupported` / `conflicting` 由规则算出，不采信模型自报置信度。

M4.4 把前两层接起来，并把「可信」做成硬约束：草稿里的 `evidence_id` 必须能在 M4.3 的真实证据集合里查到（**不用草稿自证**，否则伪造 ID 会自证清白），九项校验（引用 / 关系类型 / 重复 / 自环 / DAG 无环 / 证据存在 / claim 一致 / 计划存在 / 归属）全过才允许 `commit`；`commit` 在**一个事务**里写版本、节点、关系、绑定、冲突，任何一步失败整体回滚。冲突不消除——`supported` 与 `unsupported` 的相反论断同时入库，标记 `fact_conflict` 留待人工裁决。

Discovery 默认不注册任何 Provider——没有真实搜索 Key 时只跑 Mock 候选或手动 URL，**绝不伪装成真实互联网搜索**。

### M4 代码总览

五个阶段合计 **62 个 Python 文件 / 10,621 行**，加 **152 项测试**（当时全项目 283 项；M5.6 交付后全项目 **339 项**）。M5.1 再加 13 个生产文件（`app/world/` 10 + `models/world.py` + `deps_world.py` + `endpoints/worlds.py`）/ 3,799 行，加迁移 191 行与测试 498 行合计 4,488 行、25 项测试。M5.2 再加 15 个生产文件（`app/world_planning/` 15，含 `service.py` 925 行）/ 5,676 行，加 `models/world_planning.py`（148 行）、两个 API 装配文件（92 + 301 行）、迁移 164 行与测试 541 行合计 6,922 行、25 项测试。M5.3 再加 16 个生产文件（`app/layout/` 16）/ 3,192 行，加 `models/layout.py`（128 行）、两个 API 装配文件（76 + 248 行）、迁移 209 行与测试 841 行合计 4,694 行、32 项测试。M5.5 加 12 个后端文件（`app/learning/` 12）/ 3,377 行与 12 个前端文件，迁移 210 行、测试 1,200 行，32 + 16 项测试。M5.6 加 10 个后端文件（`app/evolution/` 10）/ 1,734 行、`models/evolution.py`（174 行）、两个 API 装配文件（67 + 238 行）与 4 个前端文件（780 行），迁移 196 行、测试 863 + 200 行，24 + 9 项测试。

| 阶段 | 目录 | 文件 / 行数 | 测试 | 核心文件 |
|---|---|---|---|---|
| M4.1 | `app/ai/` | 13 / 1,486 | 56 | `services/ai_service.py` 310 · `structured.py` 159 · `providers/openai_compatible.py` 230 |
| M4.2 | `app/knowledge_plans/` | 9 / 2,865 | 31 | `service.py` 568 · `validation.py` 405 · `store.py` 311 · `schemas.py` 303 |
| M4.3 | `app/acquisition/` | 25 / 3,344 | 26 | `store.py` 288 · `worker.py` 249 · `schemas.py` 178 · `fetching/fetcher.py` 155 |
| M4.4 | `app/knowledge_graph/` | 12 / 2,458 | 24 | `service.py` 346 · `pg_store.py` 400 · `repository.py` 316 · `binding.py` 226 |
| M4.5 | `*/pg_store.py` · `*/repository.py` · `core/security.py` · `deps_owner.py` | 8 / 2,097 | 15 | `knowledge_plans/pg_store.py` 432 · `acquisition/repository.py` 426 · `acquisition/pg_store.py` 371 · `core/security.py` 262 |
| M5.1 | `app/world/` | 10 / 3,407 | 25 | `schemas.py` 706 · `layout.py` 546 · `mapping.py` 516 · `store.py` 395 · `service.py` 391 |
| M5.2 | `app/world_planning/` | 15 / 5,676 | 25 | `service.py` 925 · `schemas.py` 689 · `buildings.py` 495 · `store.py` 458 · `validator.py` 445 |
| M5.3 | `app/layout/` | 16 / 3,192 | 32 | `schemas.py` 461 · `collision.py` 346 · `store.py` 324 · `service.py` 312 · `pg_store.py` 269 · `engine.py` 243 |
| M5.6 | `app/evolution/` | 10 / 1,734 | 24 | `service.py` 438 · `schemas.py` 256 · `store.py` 224 · `detectors.py` 201 · `pg_store.py` 172 · `repository.py` 156 · `learning_detector.py` 138 |

M5.1 另加前端两个契约文件（`apps/web/src/types/blueprint.ts` 422 行、`data/blueprintAdapter.ts` 246 行）、迁移 `8f21c4d7ab90`（191 行）、`models/world.py`（181 行）。M5.2 另加迁移 `b7d3e9f24a15`（164 行）、`models/world_planning.py`（148 行）与 API 两个装配文件，完全复用 M5.1 的 `WorldBlueprint` schema。M5.3 另加迁移 `c4a91e2f7b08`（209 行）、`models/layout.py`（128 行）与 API 两个装配文件，复用 M5.2 的 `PlanningDraftContent` 与 `world.mapping` 的关系映射表。**M5.3 之前前端 3D 引擎一行未改（连续两个阶段）。**

**M5.4 是第一次动前端**——但它动的不是引擎，是**在引擎旁边加一层装配层**：`apps/web/src/scene/`（9 个模块，1,876 行）把 M5.3 的 `SpatialLayoutResult` 转成与渲染器无关的 `RenderSceneData`，`engine/scene/`（3 个组件，437 行）再把它接到既有 `SceneCanvas`；旧静态城市路径逐字保留（`dataSource` 默认 `'static-city'`，不传参数时行为与 M5.3 交付时完全一致）。测试另计 982 行（`scene/__tests__/` 2 文件）。

| 模块（M5.4） | 文件 | 行数 | 职责 |
|---|---|---|---|
| A 资产注册表 | `scene/assetRegistry.ts` | 193 | 八类资产 × 13 项元数据；程序化资产 `uri: null` 也有稳定 `assetId` |
| B 资产选择器 | `scene/assetSelector.ts` | 162 | 类型映射 → 尺寸/标签/版本打分 → 程序化兜底，**缺模型不阻塞整城** |
| C 场景装配 | `scene/assembly.ts` | 443 | 布局 → `RenderSceneData`；Static/Dynamic/Interactive 三层；`diffScene` / `assemblePartial` |
| D 对象注册表 | `scene/objectRegistry.ts` | 191 | `building:sb-x` 业务 ID，**禁用 three.js UUID 当主键** |
| E 主题与光照 | `scene/materialTheme.ts` | 203 | 五主题；只改四个 glow 槽位，不重建材质（避免 shader 重编译） |
| F R3F 适配 | `scene/adapter.ts` + `engine/scene/*` | 141 + 437 | `API DTO → RenderSceneData → 组件 → Mesh`；Mesh 不发请求 |
| G 异步加载 | `scene/assetLoader.ts` | 286 | 缓存 / 超时 / 重试 / 失败 fallback / `disposeAll`；单资产失败不崩全城 |
| H 性能与 LOD | `scene/perfStats.ts` + `scene/lod.ts` | 169 + 88 | 三档 LOD + 视野粗筛 + 指标记录；**DPR 仍只由 PerfGovernor 管** |
| I 版本与增量 | `scene/assembly.ts` 的 `SceneVersion`/`diffScene` | — | 六段指纹；未变对象原样复用，相机不被重置 |

配套的 API 层与模型：`api/v1/endpoints/` 四个端点文件（ai 104 / knowledge_plans 303 / acquisition 125 / knowledge_graph 131 行）、四个 `deps_*.py` 装配文件（60–73 行）、`models/acquisition.py` 142 行 + `models/knowledge_graph.py` 192 行。

三层数据流串起来是这样：

```
知识目标
  │  M4.2 五阶段：目标分析 → 领域拆解 → 节点 → 关系 → 阶段编排
  ▼
KnowledgePlanDraft（plan_drafts / plan_versions 两张表，Kahn 拓扑校验）
  │
  │  M4.3 七阶段：Discovery → Fetch → Parse → Chunk → Evidence → Verify → Grounding
  ▼
Grounded Claims（每条挂在真实 chunk 上，四状态判定）
  │
  │  M4.4：normalize → dedup 建议 → 关系映射 → 九项校验 → 人工审核 → 原子 commit
  ▼
GraphVersion 快照（PG 持久化，可回查任意历史版本）
```

M4.1 是底座，不在这条流水线上：它提供 `AIService.generate(schema=...)` 这个统一出口，M4.2 / M4.3 / M4.4 都只调它，谁都不自己建 HTTP Client。所有模型调用共用同一套重试、退避、总超时、JSON 模式降级与 Schema 收口。

### 四条贯穿全层的硬约束

1. **模型产出只是候选**。M4.2 的节点要先过 12 类校验（含 Kahn 查环），M4.3 的 evidence 要过四项校验，M4.4 的草稿要过九项校验。任何一层不过就不落库。
2. **服务端不信模型自报**。`confidence` 是 `low/medium/high` 三档离散值，由服务端按「信任源数量 + 独立摘录条数 + 冲突情况」用规则算出，不采信模型输出里的置信度数字。
3. **冲突保留双方**。Grounding 遇到 `supported` 与 `unsupported` 并存时不取其一，标 `conflicting`；M4.4 把相反论断一起入库标 `fact_conflict`，留给人裁决。
4. **不伪装**。没有搜索 Provider 就明说不注册、不假装搜到了；PDF/DOCX 没装解析器就返 501、不拿假解析器硬读；跨模块 ID 类型不匹配就报 `EXISTS` / `PERSIST` 并让整次提交失败、不伪造能过校验的假 UUID。

---

## 核心设计决策

六个决策撑起了整个工程，每个都写在这一层是因为它们解释了代码为什么长这样。

| 决策 | 实现方式 | 理由 |
|---|---|---|
| **知识与空间分离** | `knowledge_nodes` 不含任何坐标；`buildings` 的几何参数不含任何内容；两者经 `building_knowledge` 关联 | 重建世界不丢知识，改写知识不炸世界。同一份知识可以换一种空间编排重新呈现 |
| **LLM 不产出几何** | 模型只输出结构化 Schema，布局由确定性算法算 | 可测试、可复现、成本可控、出问题能定位到规则而不是"模型今天心情不好" |
| **人工确认卡在中间** | 知识路线必须确认后才能生成世界 | 城市里的每栋楼都是用户点头过的，不是模型臆想的 |
| **5 类建筑原型 × 参数化** | 五种 `BuildingKind` 复用同一批几何生成器，靠 position/height/footprint/variant 分化 | 不用为一栋楼单独建模，资产量恒定，城市规模不增加资产成本 |
| **世界生成一次，学习无数次** | 高频路径只改 `learning_records` 与知识状态 | 学一次不该重建一次城市 |
| **知识变化改结构，学习变化只改表现** | 演化引擎里 learning 来源的操作只允许 `VISUAL_STATE_UPDATE`，`learning_progress` 不被写入；建筑增删只能来自知识图谱/布局 diff | 「今天状态差」和「知识库变了」是两条因果链，在存储层物理分开，不靠调用方自觉 |

派生原则：**后端是唯一真源**。前端所有城区、建筑、知识、关系统一来自 API，静态种子数据只在首帧兜底与 Mock 模式下使用。

---

## 系统架构

```
┌──────────────────────────────────────────────────────────────┐
│  Browser — React 18 + React Three Fiber                      │
│                                                              │
│  App.tsx            UI 状态机（focus / viewMode / tier）      │
│  ├─ CityDataProvider  服务端状态：加载、错误、详情、重试        │
│  ├─ SceneCanvas       单一 <Canvas>，层级在场景内切换           │
│  │   ├─ District / Building / Interior   由 spec 参数驱动      │
│  │   ├─ RoadNetwork + SkyBridges         由关系权重驱动        │
│  │   └─ PerfGovernor                     唯一 DPR 控制点       │
│  └─ UI 层            BrandHeader / DistrictPanel / Inspector │
│                      Legend / KnowledgeDetail / PerfHud       │
└───────────────────────────┬──────────────────────────────────┘
                            │ HTTP · JSON · camelCase
                            │ 统一信封 {code,message,data}
┌───────────────────────────▼──────────────────────────────────┐
│  API — FastAPI · /api/v1 · 88 路由（9 世界 + 30 AI + 8 世gen + 9 规划 + 9 布局 + 12 学习 + 11 演化）· OpenAPI │
│  Controller 只做参数接收 + Service 调用 + 响应包装              │
└───────────────────────────┬──────────────────────────────────┘
                            │ 依赖注入（条件装配）
┌───────────────────────────▼──────────────────────────────────┐
│  Service — 业务规则 · 关系权重 · 世界聚合 · 404 语义            │
└───────────────────────────┬──────────────────────────────────┘
                            │ Repository 接口 + UnitOfWork
              ┌─────────────┴─────────────┐
       ┌──────▼──────┐            ┌───────▼────────┐
       │  Mock 仓储   │            │  PG 仓储        │
       │  零连接      │            │  SQLAlchemy 2   │
       └─────────────┘            └───────┬────────┘
                                          │
                                  ┌───────▼────────┐
                                  │  PostgreSQL 16  │
                                  │  Alembic 迁移   │
                                  └────────────────┘
```

分层职责边界是硬约束：

- **Controller** 不含业务判断，只接参数、调 Service、包 `ApiResponse`。
- **Service** 拥有全部业务规则；跨表事务统一交给 `UnitOfWork`，仓储只 `flush` 不 `commit`。
- **Repository** 只做「行 ↔ Schema」映射，不返回 ORM 对象，不拼业务判断。
- **Schema 经 `CamelModel` 输出 camelCase**，与前端 DTO 同名同形，前端零字段映射成本。

---

## 技术栈

**前端**：React 18 · TypeScript 5.6（strict + `noUnusedLocals`）· Vite 5 · React Three Fiber 8 · drei 9 · postprocessing 6 · 自研程序化几何（无外部 GLB 依赖）

**后端**：Python 3.14 · FastAPI 0.136 · Pydantic 2.13 · SQLAlchemy 2.0 · Alembic 1.20 · psycopg 3.2（binary）· PostgreSQL 16 · pytest 9

**工程**：pnpm · OpenAPI 自描述 · 结构化错误码 · 分层测试（单元 / API / 集成）

不用 TanStack Query 的原因：全站 9 个只读 GET，量级不值得引入状态库，`client.ts` 里 60 行缓存 + 并发去重 + `AbortController` 足够，且可控。

---

## 数据模型

九张表，UUID4 主键，每表额外一个 `slug` 唯一键承载对外字符串 ID（API 只暴露 slug，主键不外泄）。

```
users ─┬─< cities ─< districts ─┬─< buildings ─< building_knowledge >─┐
       │                        │                                    │
       │                        └─< knowledge_nodes <─────────────────┘
       │                                    │  ▲
       │                                    │  └── knowledge_relations
       │                                    │        (source / target / kind / weight)
       └─< learning_records >────────────────┘
                    │
                    └── learning_sources
```

| 表 | 职责 | 关键约束 |
|---|---|---|
| `users` | 学习者 | slug 唯一 |
| `cities` | 城市（星球下的可探索单元） | `owner_id` FK；`config` 存统计快照 |
| `districts` | 城区（知识域） | `city_id` FK CASCADE；`accent` 驱动该区全部霓虹色 |
| `buildings` | 建筑（知识主题的空间化身） | `district_id` FK CASCADE；CHECK 约束 `height` / `footprint` 正数 |
| `knowledge_nodes` | 知识节点（纯内容，无坐标） | `metadata` JSONB 存难度、要点、区属；FK RESTRICT |
| `building_knowledge` | 建筑 ↔ 知识关联，**唯一真源** | 复合主键；CHECK `order_index >= 0` 保序 |
| `knowledge_relations` | 知识间依赖（前置 / 相关） | `kind` CHECK 枚举；`weight` 0–1 |
| `learning_records` | 学习状态与复习排程 | `node_id` FK CASCADE |
| `learning_sources` | 知识点来源资料 | `node_id` FK CASCADE |

三个刻意选择：

1. **`building_knowledge` 是关联的唯一真源**。早期版本把 `knowledge_node_ids` 双写进 `buildings.visual_config`，两处一旦不同步就静默错乱；现在 `visual_config` 只管视觉，关联只读关联表。
2. **FK 分流**：视觉侧（城市→城区→建筑、知识→记录）用 CASCADE，删掉就干净消失；内容侧（建筑→知识关联）用 RESTRICT，删知识前必须先解绑，避免悄悄丢内容。
3. **`order_index` 保序**：一个建筑关联多个知识点时的阅读顺序是产品语义，不能靠插入顺序碰运气。

### AI 能力层新增表（M4.3 – M5.6，共 25 张）

M4.1 无表。M4.3 加 3 张、M4.4 加 6 张、M4.5 加 2 张、M5.1 加 3 张、M5.2 加 2 张、M5.3 加 2 张、M5.5 加 4 张、M5.6 加 3 张，加上 M3.2 的 9 张合计 **34 张**：

| 阶段 | 表 | 职责 |
|---|---|---|
| M4.3 | acquisition_jobs | 获取任务（owner / 状态机 / 幂等键 / attempt / 阶段 / 错误） |
| M4.3 | source_chunks | 来源切分块（(source_id, content_hash) 与 (source_id, ordinal) 双唯一） |
| M4.3 | knowledge_evidence | 校验通过的证据（(job_id, claim_hash, chunk_id) 唯一） |
| M4.4 | graph_drafts | 图谱草稿（status 六值 / revision 乐观锁 / content + changes + validation + trace） |
| M4.4 | graph_versions | 版本快照（(graph_id, version_no) 唯一，commit 时写入） |
| M4.4 | graph_nodes | 正式节点（canonical_name / aliases / 定义 / 解释 / 分类 / 难度） |
| M4.4 | graph_relations | 六类关系（(graph_id, source, target, type) 唯一，CHECK 无自环） |
| M4.4 | graph_evidence_bindings | 节点 → 证据绑定（evidence FK RESTRICT，不静默丢溯源） |
| M4.4 | graph_conflicts | 冲突记录（5 类冲突 × 3 种处理状态，冲突双方并存） |
| M4.5 | plan_drafts | 知识计划草稿（(owner, slug) 与 (owner, idempotency_key) 双唯一，status 五值 + revision 乐观锁） |
| M4.5 | plan_versions | 计划版本快照（(draft_id, version) 唯一，每次生成/编辑/确认都留一份） |
| M5.1 | worlds | 世界（(owner, slug) 唯一，slug 由 (owner, graphId, configSignature) 派生；configSignature 决定「同图谱可生成多风格世界」） |
| M5.1 | world_blueprints | 蓝图快照（(world_id, blueprint_version) 唯一，整份 JSONB + generationMetadata + checksum + stale_reason） |
| M5.1 | world_objects | 空间对象投影（(world_id, stable_id) 唯一，first/last/removedInVersion 三态；graph_node_id FK **SET NULL**） |
| M5.2 | world_plan_drafts | 世界规划草稿（(owner, slug) 幂等；(owner, idempotencyKey) 唯一；status 五态 + revision 乐观锁 + validation/metadata/generationConfig JSONB） |
| M5.2 | world_plan_versions | 规划版本快照（draft_id FK CASCADE；(draft_id, version) 唯一；每次 save/confirm/reject 落一份不可变快照） |
| M5.3 | layout_runs | 布局运行（(owner, slug) 幂等；(owner, idempotency_key) 唯一；status 四态 + latestVersion 乐观锁 + config/quality/layout JSONB） |
| M5.3 | layout_results | 布局版本结果（(run_id, version) 唯一；layout + validation + quality + checksum 各一份不可变快照） |
| M5.5 | learning_progress | 学习进度（(owner, node_ref) 唯一；masteryScore 0–1 / confidence 0–1 / correct+incorrect ≤ attemptCount 三重 CHECK；status 三态） |
| M5.5 | memory_cues | 空间记忆线索（(owner, node_ref) 唯一；revision 单调递增；source 只认 ai / user；confirmed 由用户置位） |
| M5.5 | recall_questions | 主动回忆题目（question_id 唯一；(owner, node_ref, question_type, seq) 唯一；question_type 七值 CHECK；difficulty 1–5） |
| M5.5 | recall_attempts | 答题记录（attempt_id 全局唯一；(owner, attempt_id) 唯一做幂等；grading_status 三态；evaluation / review_snapshot JSONB） |
| M5.6 | evolution_runs | 演化运行（(owner, slug) 与 (owner, idempotency_key) 双唯一；base/target 版本对 + status 六态 + changeSet/plan JSONB） |
| M5.6 | evolution_operations | 演化操作（(run_id, seq) 唯一；六类 operation + source 只认 knowledge / learning；before/after/version 三列留证据） |
| M5.6 | evolution_history | 演化历史（**(owner, world_id, current_version) 唯一**；previous/current 版本对 + executed_operations + execution_status；回滚追加不删） |

M5.6 另在既有 `worlds` 表加一列 `current_evolution_version`（`ck_world_evolution_version` 保证 ≥ 0）。它和 `current_blueprint_version` **刻意分开**：蓝图版本记「重新生成整座城」，演化版本记「知识/学习变化驱动的增量演化」，两者各自独立前进。


M5.5 刻意选择：**新建 `learning_progress` 而不复用 M3.2 的 `learning_records`**。后者的 `user_id` 是 `users.id` 的 FK UUID，而 M4 之后全项目统一走 owner 字符串（`X-Plan-Owner` / JWT sub），两套体系不通；强行插会 FK 违反，放宽又会破坏 M3 已定的约束语义。代价是同一语义存在两张表，`learning_records` 保持只读派生（`derive_learning_records()` 恒返回 `not-started`），真源只有 `learning_progress`。

M5.6 刻意选择：**学习变化不写结构，只投影视觉态**。答错题绝不能让建筑消失——`evolution_operations` 里学习来源的操作只允许 `VISUAL_STATE_UPDATE`，`check_evolution_operation_source` 与 `learning_detector.diff_learning_progress()` 双向保证；`learning_progress` 表本身不被演化引擎写入。这样「我今天状态差」和「知识库变了」两条因果链在存储层就物理分开，不需要靠调用方自觉。

刻意选择：**不改 knowledge_relations**。它的 kind CHECK 只有 prerequisite / related / extends 三值，而 M4.4 需要六类语义关系；改约束会破坏已上线的世界数据，所以新建 graph_relations 独立承载，并在 builder.map_relation() 里做三值→六值的显式映射（prerequisite→prerequisite、
related→related_to、extends→implements）。

---

## API 参考

世界数据九个端点全部 `GET`；AI 能力层另加 30 个端点（3 AI + 8 知识计划 + 10 获取引擎 + 9 知识图谱）；M5 六期再加 49 个（8 世界 + 9 世界规划 + 9 布局 + 12 学习 + 11 演化），合计 **88 个**，全部走 `/api/v1`。统一响应信封：

```json
{ "code": 0, "message": "ok", "data": { } }
```

统一错误体（`code` 与 HTTP 状态一致，前端按 `code` 分支而不是猜文案）：

```json
{ "detail": { "code": 404, "message": "城市不存在：xxx" } }
```

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 存活探针，返回 app 名与版本 |
| GET | `/cities` | 城市列表 |
| GET | `/cities/{city_id}` | 城市详情：城区列表 + 统计快照 |
| GET | `/cities/{city_id}/world` | **世界聚合快照**：建筑 + 知识 + 关系 + 统计，一次拿齐 |
| GET | `/districts/{district_id}` | 城区详情与建筑清单 |
| GET | `/buildings/{building_id}` | 建筑详情（几何参数 + 声明关联） |
| GET | `/buildings/{building_id}/knowledge` | 该建筑关联的知识节点，按 `order_index` 有序 |
| GET | `/knowledge/{knowledge_id}` | 知识节点详情 |
| GET | `/knowledge/{knowledge_id}/relations` | 知识关系图（出入边） |

AI 能力层端点（M4.1–M4.4）：

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/ai/playground` | 调试结构化输出，指定 schema 与模型 |
| GET | `/ai/config` / `/ai/playground/schemas` | 当前 Provider 配置与可用 Schema |
| POST | `/knowledge-plans/generate` | 五阶段生成知识计划草稿（202，轮询） |
| GET | `/knowledge-plans` / `/knowledge-plans/{id}` | 草稿列表与详情 |
| PATCH | `/knowledge-plans/{id}` | 编辑草稿 |
| POST | `/knowledge-plans/{id}/confirm` / `/reject` | 确认 / 拒绝草稿 |
| GET | `/knowledge-plans/{id}/versions` / `/order` | 版本历史与拓扑顺序 |
| POST | `/acquisition-jobs` | 创建获取任务（202，后台流水线） |
| GET | `/acquisition-jobs` / `/{id}` | 任务列表与状态/阶段/结果摘要 |
| GET | `/acquisition-jobs/{id}/sources` / `/grounding` | 来源清单与证据判定 |
| POST | `/acquisition-jobs/{id}/retry` / `/cancel` | 重试失败任务 / 取消 |
| GET | `/sources/{id}` / `/sources/{id}/chunks` | 来源详情与切分结果 |
| GET | `/knowledge-evidence/{id}` | 单条证据详情 |
| POST | `/knowledge-graphs/build` | 计划 + 证据构建图谱草稿（200，返回 draft + validation） |
| GET | `/knowledge-graphs/drafts/{id}` | 草稿详情（含 content / changes / validation / trace） |
| GET | `/knowledge-graphs/drafts/{id}/changes` | 草稿变更摘要 |
| GET | `/knowledge-graphs/drafts/{id}/conflicts` | 冲突清单（含 fact / definition / scope / version / outdated） |
| POST | `/knowledge-graphs/drafts/{id}/validate` | 重新跑九项校验（不落库） |
| PATCH | `/knowledge-graphs/drafts/{id}` | 编辑草稿（`expectedRevision` 乐观锁，冲突 409） |
| POST | `/knowledge-graphs/drafts/{id}/commit` | 原子提交：写版本/节点/关系/绑定/冲突 |
| GET | `/knowledge-graphs/{graph_id}/versions` | 版本列表（递增 `versionNo`） |
| GET | `/knowledge-graphs/{graph_id}/versions/{id}` | 版本快照（完整节点/关系/绑定） |

M5.5 学习闭环端点（12 条，全部带 `X-Plan-Owner` 或 JWT 做 owner 隔离）：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/learning/space?layoutId=` | 三层空间地图（城区/建筑/房间）+ 每单元进度 + 统计；房间来自 M5.2 草稿 `roomGroups` |
| GET | `/learning/dashboard?layoutId=` | 仪表盘：统计 + 薄弱节点 + 待复习 + 近期掌握 |
| GET | `/learning/progress` | 进度列表（`dueOnly` / `limit` ≤500 / `offset`） |
| GET | `/learning/progress/{node_ref}` | 单节点进度；**未学过返回零值快照，不返 404** |
| GET | `/learning/cues/{node_ref}` | 记忆线索；无则 `data: null` |
| POST | `/learning/cues/{node_ref}` | 生成线索（`regenerate` / `hint`）；AI 失败落本地兜底并回 `fallbackReason` |
| PATCH | `/learning/cues/{node_ref}` | 编辑线索（PATCH 语义：只改传了的字段，revision 单调 +1，source 变 `user`） |
| GET | `/learning/questions/{node_ref}?includeAnswer=` | 题目列表；`includeAnswer=false` 时清空参考答案与正确选项 |
| POST | `/learning/questions/{node_ref}?layoutId=` | 出题（`questionTypes` 七选 / `perType` 1–3 / `regenerate` / `difficulty` 1–5） |
| POST | `/learning/attempts?layoutId=` | 交卷评分（`attemptId` 幂等键；重复提交原样重放，不调模型、不改掌握度） |
| GET | `/learning/attempts?nodeRef=&limit=` | 答题历史 |
| GET | `/learning/review-queue?layoutId=&limit=` | 复习队列（按 priority 降序，含 risk / daysUntil / reasons） |

评分边界：**模型只对 rubric 的每个维度给 `met` / `partial` / `missed` 与证据摘录，总分由后端 `rubric.evaluate()` 按模板权重算**；`mustHit` 维度未命中时总分封顶 0.4。模型不可用或输出校验失败时走 `local_grading()` 按关键点词面匹配兜底，可复现、可申诉，不产生「随机掌握度」。

M5.6 世界演化端点（11 条，读 5 写 6）：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/evolution/runs?worldId=` | 演化运行列表（`updated_at` 倒序） |
| GET | `/evolution/runs/{run_slug}` | 单次运行详情（changeSet + plan + 状态） |
| GET | `/evolution/history?worldId=` | 演化历史（每次 execute / rollback 各一条） |
| GET | `/evolution/compare?worldId=&from=&to=` | 版本区间内的操作差异 |
| GET | `/evolution/version?worldId=` | 世界当前演化版本 |
| POST | `/evolution/detect/knowledge` | 图谱/布局快照对比 → `ChangeSet` |
| POST | `/evolution/detect/learning` | 学习进度前后对比 → 只含 `VISUAL_STATE_UPDATE` 的 `ChangeSet` |
| POST | `/evolution/prepare` | `ChangeSet` → 排序后的 `EvolutionPlan` + 十二项校验报告 |
| POST | `/evolution/execute` | 执行计划（单事务内 advisory lock + `WHERE current_evolution_version = base_version` 条件更新） |
| POST | `/evolution/rollback` | 回滚到历史版本（**追加新版本，不删历史**） |
| POST | `/evolution/visual-state` | 当前视觉态投影（只读学习表，不写回） |

演化侧两条硬边界：**写端点要求真实认证**——`deps_evolution.require_evolution_writer` 在生产环境检查 `identity.authenticated`（header 自称在 dev 放行、生产 403）；**幂等键纳入 base_version**——`idempotency_key_for(owner, world_id, base_version, change_checksum)`，旧版本的重放不会被误认成新请求。

`/world` 存在的原因很直接：首屏需要城市、建筑、知识、关系四份数据，拆成四个请求会让三维场景起势变成瀑布流，还会出现「楼在但知识没到」的半渲染态。

城市隔离：`world` 的三个列表查询都带 `city_id` 过滤，多城市共库时互不串数据（建筑按 `city → district` 归属过滤，知识按 `metadata->>'district_slug'` 归属过滤，关系要求起点在城内）。

OpenAPI 文档：后端启动后 `/docs`。

---

## 快速开始

### 前置

- Node.js ≥ 20 + pnpm
- Python ≥ 3.11
- Docker（仅 PG 模式需要）

### 1. 起数据库

```bash
docker run -d --name nebulacity-postgres \
  -e POSTGRES_USER=nebulacity \
  -e POSTGRES_PASSWORD=local_dev_password \
  -e POSTGRES_DB=nebulacity \
  -p 5434:5432 postgres:16
```

首次还要建测试库：

```bash
docker exec nebulacity-postgres psql -U nebulacity -d nebulacity \
  -c "CREATE DATABASE nebulacity_test;"
```

### 2. 起后端

```bash
cd backend
python -m venv .venv && . .venv/Scripts/activate     # Windows
pip install -r requirements.txt
cp .env.example .env                                 # 按需改 DSN
alembic upgrade head
python -m scripts.seed                               # 可重复执行，幂等
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

灌完数据后 `/api/v1/cities/nebulacity/world` 应返回 33 栋建筑 / 72 个知识节点 / 69 条关系。

### 3. 起前端

```bash
cd apps/web
pnpm install
cp .env.example .env.local
pnpm dev                                             # http://127.0.0.1:5273
```

打开页面即刻进入城市场景，点击建筑展开侧边 Inspector 与知识详情。

### Mock 模式（零数据库）

不装 Docker、只想看前端：

```bash
# backend/.env
REPOSITORY_BACKEND=mock
# apps/web/.env.local
VITE_USE_MOCK_DATA=true
```

`REPOSITORY_BACKEND=mock` 时后端**一个数据库连接都不建**（依赖注入层直接短路），可跑全部 API 测试。前端 `VITE_USE_MOCK_DATA` 只在 `DEV` 生效，右上角出现 `MOCK DATA` 角标；生产构建永远走真实 API，不会静默回退到假数据。

`ENVIRONMENT=production` 配 `REPOSITORY_BACKEND=mock` 会在启动时直接 `RuntimeError`，把"上线忘了切库"变成启动期错误而不是运行期幽灵数据。

---

## 配置项

`backend/.env`：

| 变量 | 默认 | 说明 |
|---|---|---|
| `ENVIRONMENT` | `development` | `production` 强制要求 PG |
| `API_PREFIX` | `/api/v1` | 路由前缀 |
| `REPOSITORY_BACKEND` | `mock` | `mock` / `postgres` |
| `DATABASE_URL` | — | 方言必须是 `postgresql+psycopg://` |
| `TEST_DATABASE_URL` | — | 集成测试库，与开发库分开 |
| `NEBULA_ALEMBIC_DSN` | 回落到 `DATABASE_URL` | 迁移目标库可单独指 |
| `CORS_ALLOW_ORIGINS` | 本地 5173 / 5273 | JSON 数组 |
| `AI_PROVIDER` | `mock` | `mock` / `openai_compatible`；production 下 mock 启动即报错 |
| `AI_BASE_URL` / `AI_MODEL` / `AI_API_KEY` | — | `openai_compatible` 时三项必填；base_url 写到 `/v1` |
| `AI_JSON_MODE` | `auto` | `auto` 先试 native 失败降级 prompt；`native` / `prompt` 固定 |
| `AI_TIMEOUT` / `AI_TOTAL_TIMEOUT` / `AI_MAX_RETRIES` | 30 / 90 / 2 | 单次超时 / 总预算 / 最大重试次数 |
| `AI_ALLOWED_MODELS` / `AI_PLAYGROUND_ENABLED` | `[]` / `true` | Playground 模型白名单与开关（production 强制关） |
| `AUTH_MODE` | `header` | `header` 信任 `X-Plan-Owner`（开发用）；`jwt` 只认 `Authorization: Bearer`。production 配 `header` 启动即报错 |
| `AUTH_JWT_SECRET` | — | `AUTH_MODE=jwt` 时必填，否则启动报错；HS256 验签，只依赖标准库 |
| `AUTH_JWT_ISSUER` / `AUTH_JWT_AUDIENCE` | — | 配置后强制校验 `iss` / `aud` |
| `AUTH_JWT_CLAIM` | `sub` | 用户名取自哪个 claim，取到的值过 `[A-Za-z0-9_-]{1,64}` 白名单，非法降级 `anonymous` |

完整样例见 [backend/.env.example](backend/.env.example)。M4.3 无独立开关：复用上面的 AI 配置与 `X-Plan-Owner` 隔离头，抓取大小/超时/切分预算集中在 `app/acquisition/config.py`。M4.4 同样无独立开关：复用 `AI_PROVIDER`（仅用于可选的 LLM 去重建议）与 `X-Plan-Owner`，图谱草稿/版本/节点/关系/绑定/冲突**全部落 PostgreSQL**，不依赖额外变量。

`apps/web/.env.local`：

| 变量 | 默认 | 说明 |
|---|---|---|
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | 后端地址 |
| `VITE_USE_MOCK_DATA` | 未设 | `true` 时 DEV 走静态数据 |

---

## 测试与验收

```bash
cd backend
# 必须用项目内 venv，禁止系统 Python
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH="."
python -m pytest -q                              # 339 项全量
python -m pytest -q app/tests/test_persistence.py # 15 项 M4.5 PG 持久化与契约
python -m pytest -q app/tests/test_world.py       # 25 项 M5.1 蓝图映射/布局/增量/API
python -m pytest -q app/tests/test_world_planning.py # 25 项 M5.2 聚类/城区/楼/关系/校验/AI/Draft/API
python -m pytest -q app/tests/test_layout.py      # 21 项 M5.3 坐标/城区/建筑/碰撞/道路/质量/增量/性能
python -m pytest -q app/tests/test_layout_persistence.py # 11 项 M5.3 持久化/版本/幂等/隔离/API
python -m pytest -q app/tests/test_learning.py      # 32 项 M5.5 学习闭环（导航/映射/线索/题目/评分/掌握度/复习/幂等/隔离）
python -m pytest -q app/tests/test_evolution.py     # 18 项 M5.6 演化引擎（检测/规划/校验/执行/幂等/回滚/视觉态/隔离/PG）
python -m pytest -q app/tests/test_evolution_e2e.py # 6 项 M5.6 端到端场景（知识演化全链路 / 学习视觉恢复）
python -m pytest -q app/tests/test_knowledge_graph.py # 24 项：图谱/校验/提交/版本/API/PG
python -m pytest -q app/tests/test_acquisition.py # 26 项：获取/证据/任务/API/Migration
python -m pytest -q app/tests/test_m331.py        # 7 项 PG 集成
python -m compileall -q app                       # 语法闸门
```

- **339 项全绿**（M4.1 的 56 项 AI + M4.2 的 31 项知识计划 + M4.3 的 26 项获取 + M4.4 的 24 项图谱 + M4.5 的 15 项持久化 + M5.1 的 25 项世界蓝图 + M5.2 的 25 项世界规划 + M5.3 的 32 项程序化布局 + M5.5 的 32 项学习闭环 + M5.6 的 24 项演化 = 290 项能力层，余下 49 项为世界 API / 分层 / 错误码 / PG 集成）：路由、信封、错误码、分层依赖、Mock/PG 仓储、重试退避、状态机、SSRF/文件/Chunking/Evidence/Grounding、图谱九项校验/提交原子性/版本快照、**跨进程持久化 / 15 步业务闭环含重启 / 证据绑定六项校验 / 无悬空外键 / owner 三层隔离 / 迁移约束真实存在 / 演化单事务 lock+CAS / 回滚追加不删历史**。
- 集成测试用 `skipif` 探活，PG 不在时自动跳过而不是红一片——**看到 skipped 非零必须查因**，多半是 venv 缺依赖。

前端（M5.4 起有测试基础设施：vitest + jsdom）：

```bash
cd apps/web
npx vitest run        # 65 项：28 装配层 + 12 接线/兼容/主题 + 16 学习闭环 + 9 演化适配
npx tsc --noEmit      # 类型闸门（strict + noUnusedLocals）
npx vite build        # 生产构建
```

- **65 项全绿**（`scene/__tests__/scene.test.ts` 28 + `scene/__tests__/scene.wiring.test.ts` 12 + `ui/learning/__tests__/learning.test.ts` 16 + `scene/__tests__/evolutionAdapter.test.ts` 9）：资产注册表/选择器/兜底/装配/契约/业务 ID/对象注册表/主题/增量/加载缓存/资源释放/LOD/加载失败/旧 33 建筑兼容/相机聚焦 + 演化适配五态映射/增量 diff/视觉态旁路/资源释放。
- `vite build` 产物 `index-*.js` 约 1.26 MB（gzip 389 kB），构建警告「chunk > 500 kB」是 three.js 固有体积，不是本轮引入。
- Alembic head 现为 **`e7a3b91d2f04`**（`4e5b9c2fd496` → `89e3d6a33d62` 加 3 张获取表 → `5e92ef3279b1` 加 6 张图谱表 → `851bc18ac3d9` 加 2 张计划表 + `learning_sources` 13 列 + `acquisition_jobs.groundings` → `8f21c4d7ab90` 加 3 张世界表 → `b7d3e9f24a15` 加 2 张世界规划表 → `c4a91e2f7b08` 加 2 张布局表 → `d9f2a71c3e60` 加 4 张学习表 → `e7a3b91d2f04` 加 3 张演化表 + `worlds.current_evolution_version`），dev/test 双库往返实测通过（M5.6 这轮实测 `upgrade head` → `downgrade -1` → `upgrade head` 三步 EXIT 0）。

前端闸门：

```bash
cd apps/web
pnpm typecheck    # tsc --noEmit，strict
pnpm build        # tsc --noEmit && vite build
```

两个独立验收脚本（CDP 驱动真实浏览器）：

```bash
node .shots/verify.mjs        # 场景起势、建筑点击、无 console / page error
node .shots/verify_error.mjs  # 拦截 API 造后端宕机 → 验错误态与重试恢复
```

---

## 目录结构

```
NebulaCity/
├─ apps/web/                    前端
│  ├─ src/
│  │  ├─ api/                   HTTP 客户端：错误解析、缓存、去重、超时
│  │  ├─ state/                 CityDataProvider（服务端状态机）
│  │  ├─ data/                  DTO→场景适配、运行时城区注册表、Mock 种子
│  │  ├─ engine/                R3F 场景：canvas / 建筑原型 / 道路 / 环境 / 性能
│  │  │  └─ scene/              M5.4：装配层接线组件（AssembledCity / buildingSpec / ScenePerfBridge）
│  │  ├─ scene/                 M5.4：布局→渲染数据装配（资产/选择/注册表/主题/装配/加载/LOD/指标）
│  │  │                          M5.6：evolutionAdapter.ts（五态视觉投影 + 增量结构应用 + 旁路 store）
│  │  ├─ ui/                    UI 层：品牌头 / 城区面板 / Inspector / 图例 / HUD
│  │  │  └─ learning/            M5.5：学习闭环六个面板 + 共享视觉件（五态语义）
│  │  ├─ navigation/             M5.5：导航状态机（纯函数 reducer + useSyncExternalStore 旁路）
│  │  └─ types/                 契约类型
│  └─ .shots/                   验收脚本与截图
├─ backend/                     后端
│  ├─ app/
│  │  ├─ api/v1/                端点 + 条件依赖注入
│  │  ├─ ai/                    M4.1：Provider / Structured Output / AIService
│  │  ├─ knowledge_plans/       M4.2：五阶段知识计划生成 + M4.5 的 PG 仓储（pg_store / repository）
│  │  ├─ acquisition/           M4.3：Discovery / Fetch / Files / Chunking / Evidence / Grounding + M4.5 的 PG 仓储
│  │  ├─ knowledge_graph/       M4.4：Normalizer / Deduplicator / Validator / Builder / Repository / Store / Service
│  │  │                         M4.5：binding.py（证据绑定六项校验 + 完整性报告）
│  │  ├─ services/              业务规则
│  │  ├─ repositories/          仓储接口 + Mock 实现 + PG 实现
│  │  ├─ world/                  M5.1：语义映射 / 确定性布局 / 蓝图组装 / 三态增量 / PG 仓储
│  │  ├─ world_planning/        M5.2：AI 三阶段语义建议 / 规则修复 / 十二项校验 / Draft 状态机
│  │  ├─ layout/                M5.3：城区/建筑落位 / AABB+OBB 碰撞 / A* 物理路径 / 质量指标 / 增量 diff
│  │  ├─ learning/              M5.5：空间单元派生 / 评分 rubric / 掌握度 / SM-2 复习 / 线索与题目 / 编排服务
│  │  ├─ evolution/             M5.6：知识/学习双检测器 / 演化规划器 / 增量执行器 / 版本历史 / 回滚 / 视觉适配
│  │  ├─ models/                34 张表 ORM（9 基础 + 3 获取 + 6 图谱 + 2 计划 + 3 世界 + 2 世界规划 + 2 布局 + 4 学习 + 3 演化）
│  │  ├─ schemas/               Pydantic 契约（camelCase 输出）
│  │  ├─ core/                  配置 / 会话 / UnitOfWork / 错误处理 / security.py（HS256 验签）
│  │  ├─ data/                  幂等种子
│  │  └─ tests/                 单元 + API + 集成测试（339 项）
│  ├─ alembic/                  迁移（真实 upgrade / downgrade）
│  └─ scripts/                  种子、冒烟、联调取证
├─ docs/                        架构、UI/UX、3D 规范、数据库、API、AI 工作流、排期、验收
└─ *.md                         各里程碑交付与复盘
```

---

## 渲染性能与画质档位

四档档位由 `usePerfTierDecision` 统一决策，解析出的 `QualityProfile` 作为 prop 下传，`PerfGovernor` 是**唯一** DPR 控制点（曾经 drei 的 `AdaptiveDpr` 与它并存，两套控制器互相打架，已移除）。

| 档位 | DPR 区间 | 关掉的东西 |
|---|---|---|
| `high` | 1 – 2 | 全开：后处理、阴影、装饰件 |
| `medium` | 1 – 1.5 | 砍后处理 |
| `low` | 0.85 – 1 | 砍后处理、阴影、部分装饰 |
| `minimal` | 0.75 – 1 | 近乎纯几何 |

采样链路 `PerfGovernor.onSample → App.handleSample → usePerfTierDecision → publishPerf` 旁路到 `perfStore`，`PerfHud` 直接订阅 store，**每秒采样不触发 App 重渲染**。档位可手动锁定（`forceTier`），锁定后自动逻辑让位。

其他手法：单一 Canvas 承载三层（城区 / 建筑 / 房间）而非多 Canvas 叠加；几何与材质在模块层缓存复用；城区与建筑 `useMemo` 按运行时数据版本号失效而不是每帧重建。

---

## 已知边界

诚实列出，省得有人踩到以为坏了：

1. **无鉴权**。`users` 表已建模，但登录 / JWT 未接，目前单人使用。
2. **写操作全来自种子**。API 是只读的，没有 POST / PATCH；改数据要改种子重灌。
3. **城区 `slug` 是 Literal 枚举**。`DistrictId` 锁死四个值，第二个城市的城区 slug 若不在枚举内，序列化会 422——隔离逻辑本身是通的，卡在 Schema 契约上。
4. **DDL 与 ORM 双轨**。约束目前靠 ORM 声明 + Alembic 生成，缺数据库侧独立的迁移审查。
5. **无 E2E 常驻套件**。CDP 脚本是一次性验收工具，没进 CI。
6. **前端单 bundle 1.2 MB**（gzip 370 kB），未做代码分割与按需加载。
7. **无 pgvector / RAG**。数据库选型已就位，向量检索与 AI 出题未实现。
8. **`metadata` 与 ORM 保留字冲突**。Python 侧属性叫 `metadata_json`、DB 列名是 `metadata`，写新模型时别照抄属性名。
9. **M4.5 起 Plan / Job / 来源 / Chunk / 证据 / 图谱全部落 PG，M5.1 起世界蓝图、M5.2 起规划草稿、M5.3 起空间布局、M5.5 起学习闭环、M5.6 起演化运行/操作/历史亦落 PG**（34 张表），重启可读。`REPOSITORY_BACKEND=mock` 时仍走进程内 Store（`PlanDraftStore` / `InMemoryAcquisitionStore` / `InMemoryGraphStore` / `InMemoryLearningStore` / `InMemoryEvolutionStore` 等），**仅供单测与无 PG 的 API 联调**，不是生产路径。
10. **无真实搜索 Provider**。M4.3 Discovery 默认不注册任何 Provider，只跑 Mock 候选与手动 URL；要接真实搜索需实现 `SourceDiscoveryProvider` 并显式注册。
11. **PDF / DOCX 解析返回 501**。当前只实装 TXT / Markdown，PDF/DOCX 有明确接口但无解析器；不会拿假解析器硬读。
12. **获取引擎抓取是同步阻塞**，通过 `asyncio.to_thread` 放下线程池；未做并发度限制与队列持久化。
13. **证据绑定不再静默跳过**。`graph_evidence_bindings.evidence_id` 是指向 `knowledge_evidence` 的 UUID FK，而 M4.3 对外的证据 ID 是 slug（如 `evd-00000001`）。M4.5 的 resolver 两种都接受（先按 slug、再按 UUID 查），并按 `REF` / `EXISTS` / `PERSIST` / `OWNER` / `JOB` / `CHUNK` 六项依次校验：必要证据（`isRequired` 默认 true）任何一项不过 → 整次 commit 422 `EVIDENCE_BINDING`，一个字节都不写；只有显式标 `isRequired: false` 的可选证据才降级，并出现在 `bindingReport` 里。**旧的 `skippedBindings` 静默丢弃行为已废弃**。
14. **合并建议只做建议**。`merge_suggestions` 的 `same_entity` / `homonym` / `highly_related_not_mergeable` 三类都由规则或 LLM 产出，服务端**不会自动合并节点**——合并必须人工在 PATCH 里显式改 `nodes`，避免模型把两个不同概念合成一个。
15. **`contrasts_with` / `related_to` 允许成环**。只有 `prerequisite` / `contains` / `depends_on` 进 DAG 拓扑校验；语义类关系成环是合法的知识结构，强行无环会把真实图谱判成非法。
16. **M5.4 的资产全为程序化占位**。`scene/assetRegistry.ts` 的 15 条资产 `uri` 全为 `null`，几何仍由 `engine/geometries.ts` 的 8 个基本体拼出来——**没有真实 GLB 文件**。加载器（`assetLoader.ts`）的缓存/超时/重试/释放/失败 fallback 是完整的，只是当前没有外部文件可加载，测试用 mock loader 覆盖。
17. **装配层与 M2 城区的 ID 空间不通**。M5.3 的 `sd-xxx` / `sb-xxx` 不是 M2 的 `DistrictId` 联合类型。装配模式下城区着色靠 `renderParams.accent`，`BuildingSpec.districtId` 统一填占位值 `'core'`，`knowledgeNodeIds` 只在 `traceIndex` 命中真实 node ref 时才给——**不假装两套 ID 能互相映射**，两套数据源也不混用。
18. **M5.4 默认仍是静态城市**。`dataSource` 默认 `'static-city'`；要看装配结果需显式给 `?layout=lay-xxxxxxxxxxxx` 或 `VITE_LAYOUT_ID`。装配失败自动回退静态城市，不会白屏。
19. **M5.6 三个版本号语义不同**：`revision`（行级乐观锁）/ `current_blueprint_version`（结构定义第几版）/ `current_evolution_version`（世界第几次变化）。混用会让「回滚到蓝图 v2」与「回滚到演化 v3」产生歧义。
20. **M5.6 回滚是追加不是删除**：`rollback(target)` 把 `current_evolution_version` 推到 `current+1`、写 `action="rollback"` 历史，原 `evolve` 记录原样保留；`uq_evolution_history_version` 保证一版本一行，回滚也占新版本号。
21. **M5.6 回滚幂等键含 `current`**：`rollback:{owner}:{world_id}:{target}:{current}`。同一目标在不同 `current` 下再回滚是**新的合法回滚**，只有同一 `current` 重复请求才重放——刻意语义，不是 bug。
22. **`evolution_operations` 无分区无归档**：每次演化按操作数追加行，长期高频演化会线性膨胀，靠 `ix_evolution_operation_owner_world` 覆盖查询。
23. **`compare` 只比操作流水，不做净变化聚合**：同一实体在区间内 CREATE+DELETE 会出两条；要最终态对比需重放全部操作。
24. **演化幂等键含 `checksum`**：上游若改了无关字段（置信度、生成时间）导致 checksum 变，会产生重复 run；`_semantic_node` / `_semantic_relation` 已显式剔除运行期噪声，但新增快照字段时要自己复查。
25. **M5.6 的 `VISUAL_STATE_UPDATE` 是投影不是事实**：视觉态每次由 `learning_progress` 现算（`visual_state()` 只读），不落库、不可回查历史某时刻的视觉态；要复盘只能靠当时的 `evolution_operations.after` 快照。

---

## 路线图

- ~~**M4.5**：Plan / Job / 证据 / 图谱全落 PG，统一三套 ID 与跨模块契约~~ ✅ 已完成
- ~~**M5.1**：Spatial Domain Model & World Blueprint —— 图谱 → 确定性布局 → 可复现可校验的世界设计图~~ ✅ 已完成
- ~~**M5.2**：World Generation Planner —— AI 语义建议 + Python 结构校验 → 可审核 Draft → 确认后产蓝图~~ ✅ 已完成
- ~~**M5.3**~~：Procedural Layout Engine —— 已完成 ✅（城区/建筑落位、AABB+OBB 碰撞、A\* 物理路径、八项质量指标、增量 diff、2 表 + 9 端点 + 32 项测试）
- ~~**M5.4**~~：3D Asset & Scene Assembly —— 已完成 ✅（九模块装配层、五主题、三档 LOD、资产加载器、对象注册表、六段版本指纹、40 项前端测试）
- ~~**M5.5**~~：Spatial Learning Interaction Engine —— 已完成 ✅（八模块学习闭环、四表、12 端点、五态视觉、SM-2 变体复习排程、32 后端 + 16 前端测试）
- ~~**M5.6**~~：World Evolution Engine —— 已完成 ✅（知识/学习双检测器、演化规划器、单事务增量执行器、版本历史与回滚、三表 11 端点、前端视觉适配、24 后端 + 9 前端测试）
- **M5.7**：AI Knowledge Coach —— 知识能力画像 / 缺口诊断 / 学习策略与路线 / 主动复习建议 / 面试模拟（任务书已就位，不提前实现）
- **M6**：pgvector 语义检索 + 真实搜索 Provider + JWT 签发端点与用户表
- **M7**：代码分割、按需加载城区、世界重建 diff

---

## 设计文档

`docs/` 下八份文档是编码前的完整设计基线，代码与它们的偏差都在里程碑复盘里记着：

| # | 文档 |
|---|---|
| 01 | [工程架构](docs/01-architecture.md) |
| 02 | [UI/UX 设计](docs/02-ui-ux.md) |
| 03 | [3D 世界规范](docs/03-3d-world-spec.md) |
| 04 | [数据库设计](docs/04-database.md) |
| 05 | [API 设计](docs/05-api.md) |
| 06 | [AI 工作流](docs/06-ai-workflow.md) |
| 07 | [一期任务拆分](docs/07-phase1-plan.md) |
| 08 | [验收标准](docs/08-acceptance.md) |

里程碑交付与复盘：`M1.1` / `M2` / `M2.1` / `M3.1` / `M3.1B` / `M3.2` / `M3.3` / `M3.3.1` / `M4.1` / `M4.2` / `M4.3` / `M4.4` / `M4.5` 各自的 `-DELIVERY.md` 与 `-INTERVIEW-REVIEW.md`。

---

## 许可

未附许可文件，默认保留全部权利。
