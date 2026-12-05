# NEBULA CITY

> **Your Knowledge. Your Universe.** — 把知识体系映射成一座可以走进去的 3D 城市。

[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript&logoColor=white)](apps/web)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=white)](apps/web)
[![Three.js](https://img.shields.io/badge/Three.js-r169-000000?logo=three.js&logoColor=white)](apps/web)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.136-009688?logo=fastapi&logoColor=white)](backend)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](backend)
[![Tests](https://img.shields.io/badge/tests-49%20passing-2ea043)](backend/app/tests)

NebulaCity 是一个**空间记忆学习平台**。传统知识库把内容堆成列表，NebulaCity 把它摊成城市：每个城区是一个知识域，每栋建筑是一个知识主题，点击建筑进入内部房间阅读、作答、留下学习记录。核心假设很朴素——**空间位置是人类最古老的记忆编码方式**，把抽象知识挂到具体方位、建筑形态和路径依赖上，比线性列表更容易被回忆。

本项目是**可运行的工程原型**：前端是可交互的 WebGL 城市场景（非设计稿），后端是带真实 PostgreSQL 持久化、Alembic 迁移和集成测试的 FastAPI 服务。

![城市场景总览](apps/web/.shots/verify.png)

---

## 目录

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

## 核心设计决策

五个决策撑起了整个工程，每个都写在这一层是因为它们解释了代码为什么长这样。

| 决策 | 实现方式 | 理由 |
|---|---|---|
| **知识与空间分离** | `knowledge_nodes` 不含任何坐标；`buildings` 的几何参数不含任何内容；两者经 `building_knowledge` 关联 | 重建世界不丢知识，改写知识不炸世界。同一份知识可以换一种空间编排重新呈现 |
| **LLM 不产出几何** | 模型只输出结构化 Schema，布局由确定性算法算 | 可测试、可复现、成本可控、出问题能定位到规则而不是"模型今天心情不好" |
| **人工确认卡在中间** | 知识路线必须确认后才能生成世界 | 城市里的每栋楼都是用户点头过的，不是模型臆想的 |
| **5 类建筑原型 × 参数化** | 五种 `BuildingKind` 复用同一批几何生成器，靠 position/height/footprint/variant 分化 | 不用为一栋楼单独建模，资产量恒定，城市规模不增加资产成本 |
| **世界生成一次，学习无数次** | 高频路径只改 `learning_records` 与知识状态 | 学一次不该重建一次城市 |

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
│  API — FastAPI · /api/v1 · 9 端点 · OpenAPI                  │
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

---

## API 参考

九个端点，全部 `GET`，全部走 `/api/v1`。统一响应信封：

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

`apps/web/.env.local`：

| 变量 | 默认 | 说明 |
|---|---|---|
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | 后端地址 |
| `VITE_USE_MOCK_DATA` | 未设 | `true` 时 DEV 走静态数据 |

---

## 测试与验收

```bash
cd backend
python -m pytest -q                       # 49 项
python -m pytest -q -m "not integration"  # 42 项，不需要数据库
python -m pytest -q app/tests/test_m331.py # 7 项集成，需要 PG
```

- **42 项单元 / API 测试**：路由、信封形状、错误码、分层依赖、Mock 仓储语义。
- **7 项 PG 集成测试**：条件依赖注入（Mock 模式零连接、PG 模式同请求共享单一 Session）、生产禁 Mock、`building_knowledge` 保序真源、解绑不删节点、非法关联被 FK 拒、双城市 `world` 隔离、聚合统计口径。
- 集成测试用 `skipif` 探活，PG 不在时自动跳过而不是红一片。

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
│  │  ├─ ui/                    UI 层：品牌头 / 城区面板 / Inspector / 图例 / HUD
│  │  └─ types/                 契约类型
│  └─ .shots/                   验收脚本与截图
├─ backend/                     后端
│  ├─ app/
│  │  ├─ api/v1/                端点 + 条件依赖注入
│  │  ├─ services/              业务规则
│  │  ├─ repositories/          仓储接口 + Mock 实现 + PG 实现
│  │  ├─ models/                9 张表 ORM
│  │  ├─ schemas/               Pydantic 契约（camelCase 输出）
│  │  ├─ core/                  配置 / 会话 / UnitOfWork / 错误处理
│  │  ├─ data/                  幂等种子
│  │  └─ tests/                 单元 + API + 集成测试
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

---

## 路线图

- **M4**：写入链路（POST / PATCH）+ 鉴权（JWT）+ 学习记录落库
- **M5**：AI 知识流水线（目标 → 抽取 → 关系 → 路线草稿），全链路结构化 Schema 校验
- **M6**：pgvector 语义检索 + 复习排程（SM-2）+ 训练结算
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

里程碑交付与复盘：`M1.1` / `M2` / `M2.1` / `M3.1` / `M3.1B` / `M3.2` / `M3.3` / `M3.3.1` 各自的 `-DELIVERY.md` 与 `-INTERVIEW-REVIEW.md`。

---

## 许可

未附许可文件，默认保留全部权利。
