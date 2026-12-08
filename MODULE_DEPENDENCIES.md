# MODULE_DEPENDENCIES — 改动影响面矩阵

> **职责唯一**：改 X 时告诉你「要读/要测谁」。每次任务用它确定直接依赖，禁止全库扫描。
> 依据 2026-12-08 一次性审计（包文件数/行数）与已读源码，不逐文件读取。

---

## 1. 后端包依赖（箭头 = 「依赖」）

```
api/v1/endpoints/*  → deps_* → service → store(Protocol) → pg_store → repository → models
                                  ↓
                              ai / world / mapping / layout / validator
```

| 包 | 直接依赖 | 被谁依赖 | 改动后最小验证 |
|---|---|---|---|
| `models/`（7 文件 / 1,368 行） | `core.database` | 所有 store/repository | `alembic upgrade/downgrade` + `test_persistence.py` |
| `api/`（25 / 2,582） | 所有 service + deps | 前端 | `test_api.py` + 路由计数 |
| `world_planning/`（15 / 5,682） | `world.mapping/layout/builder`、`knowledge_graph.store`(只读)、`ai` | `api/v1/endpoints/world_planning.py` | `test_world_planning.py` + `test_world.py` |
| `world/`（10 / 3,765） | `knowledge_graph`(只读版本)、`models.world` | 前端 Adapter、`world_planning.assembler` | `test_world.py` |
| `knowledge_graph/`（12 / 2,602） | `models.knowledge_graph`、`ai`、`knowledge_plans`、`acquisition` | `world` / `world_planning` 只读 | `test_knowledge_graph.py` + `test_persistence.py` |
| `knowledge_plans/`（9 / 3,145） | `ai`、`models.knowledge_plans` | `knowledge_graph` | `test_knowledge_plans.py` |
| `acquisition/`（25 / 3,480） | `ai`、`models.acquisition` | `knowledge_graph` 绑定校验 | `test_acquisition.py` |
| `ai/`（13 / 1,653） | `core.config` | plans/graph/acq/planning | `test_ai.py` |
| `core/`（7 / 770） | 无 | 全局 | `test_errors.py` + `test_layers.py` |
| `repositories/`（5 / 822） | `models` | 各 pg_store | 随所属模块 |
| `schemas/`（10 / 314） | `pydantic` | 各 service | 随所属模块 |
| `services/`（7 / 218） | `repositories` | M3.3 世界聚合 | `test_api.py` + `test_m331.py` |

## 2. 前端包依赖

```
api/*     → data/apiAdapter / data/blueprintAdapter → state/CityDataContext → engine/SceneCanvas
types/*   → 上述所有（类型契约）
data/*    → engine/city/buildings（静态城市回退路径）
```

| 包 | 文件 / 行数 | 改动后验证 |
|---|---|---|
| `types/` | 2 / 547 | `npx tsc --noEmit` |
| `data/` | 6 / 861 | `npx tsc --noEmit` + `npm run build` |
| `engine/` | 20 / 2,345 | `npx tsc --noEmit` + 视口抽查（不得随意改） |
| `state/` | 1 / 187 | 同上 |
| `api/` | 8 / 464 | `npx tsc --noEmit` |
| `ui/` | 8 / 1,282 | `npx tsc --noEmit` |

## 3. 高频改动的最小读取集（直接查表，不扩大）

| 要改的东西 | 只读这些 | 跳过这些 |
|---|---|---|
| 规划聚类规则 | `world_planning/clustering.py` + `context.py` + `test_world_planning.py` 前 3 项 | 后端 API / 前端 / 数据库 |
| 规划校验规则 | `world_planning/validator.py` + `schemas.py`(ValidationReport) + 测试 09–12 | 布局 / 前端 |
| 布局几何 | `world/layout.py` + `mapping.py` + `test_world.py` | 规划服务 / API |
| 新增一条 API | 对应 `endpoints/*.py` + `deps_*.py` + `api/v1/router.py` + `docs/05-api.md` | 领域算法实现 |
| 新增一张表 | `models/*.py` + `models/__init__.py` + 新 migration + `DATA_MODEL.md` | 前端 |
| 前端契约字段 | `types/blueprint.ts` + `data/blueprintAdapter.ts` + `tsc` | 后端领域算法 |

## 4. 硬边界（不得越界）

- `app/world/*` **不 import** `app/knowledge_graph/*` 的具体实现；只通过 `GraphVersionSource` 两方法只读。
- `app/world_planning/assembler.py` 是**唯一**把规划转成 `SemanticPlan` 的地方；别处不得重造语义层。
- AI Provider 不写库；Router 不写业务逻辑；Store 不开跨请求长事务。
- 前端 Adapter 是唯一把 Blueprint 转渲染结构的地方；3D 引擎组件不直接吃 Blueprint JSON。
