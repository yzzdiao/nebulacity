# NEBULA CITY Backend

FastAPI 后端：Controller / Service / Repository 分层、Pydantic v2 Schema、9 个只读 API、统一错误处理与请求日志。支持 **Mock** 与 **PostgreSQL** 双后端，通过 `REPOSITORY_BACKEND` 环境变量切换；生产环境强制 PostgreSQL，禁止静默回退 Mock。不含 RAG / Agent / AI 知识生成，全部端点只读。

## 数据真源与后端切换（M3.3.1）

- **Mock 后端**（`REPOSITORY_BACKEND=mock`，默认）：9 个 API 读 `app/data/nebula_seed.json`（33 建筑 / 72 知识节点），四个 Repository 共用一份 store；关系由 `repositories/relations.py` 两条确定性规则派生 69 条边。该模式**不创建任何 PG Engine / Session**。
- **PostgreSQL 后端**（`REPOSITORY_BACKEND=postgres`）：数据落在 9 张表（User / City / District / Building / KnowledgeNode / BuildingKnowledge / KnowledgeRelation / LearningRecord / LearningSource），UUID 主键 + slug 承载 M3.1 字符串 id，API 只暴露 slug。同一请求内四个 Repository 共享同一 Session，事务由 `core/uow.py` 的 UnitOfWork 统一管理。
- **建筑 ↔ 知识唯一真源**：`building_knowledge` 关联表（含 `order_index` 顺序），`visual_config` 不再保存 `knowledge_node_ids`。建筑详情与 `/buildings/{id}/knowledge` 走同一口径。
- **World 城市隔离**：`WorldService.get_world(city_id)` 的建筑 / 知识 / 关系查询均限定 city_id，不允许跨城混入。
- **驱动**：`psycopg[binary]==3.2.10`，DSN 方言 `postgresql+psycopg://`。PG 模式缺驱动或 DSN 方言错误给清晰 RuntimeError，不回退 Mock。

## AI 知识计划生成（M4.2）

在 M4.1 的 Provider + Structured Output Engine 之上，把「学习目标」变成一份**可编辑、可校验、可确认**的结构化知识计划草稿。模型只负责产出候选内容，**绝不直接写库**。

### 五阶段编排（`app/knowledge_plans/service.py`）

| 阶段 | 产出 | 要点 |
| --- | --- | --- |
| 1 `goal_analysis` | `GoalAnalysis` | 目标 / 目标产出 / 现有水平 / 时间约束 / 硬约束 / 成功判据 |
| 2 `domain_decomposition` | `KnowledgeDomain[]` | 领域划分；**模型自报的 `nodes` 一律清空**，节点只认阶段 3 |
| 3 `node_generation` | `KnowledgeNodeDraft[]` | 节点归属领域、难度、工时、学习目标、前置声明 |
| 4 `relation_generation` | `KnowledgeRelationDraft[]` | `source` = 前置、`target` = 后置；自环 / 悬空 / 重复在此裁剪 |
| 5 `phase_planning` | `LearningPhase[]` + 标题 | 阶段划分，并校验阶段序与依赖序一致 |

任一阶段失败立刻中止，不做「缺一环继续生成」——后续阶段的输入是前一阶段的输出，缺一环后面全是幻觉，还会白花 4 次外呼。

### 业务校验（`app/knowledge_plans/validation.py`）

不依赖模型自觉，全部在服务端复核。一次返回**全部** issue（不是遇到第一个就停），前端才能一次性把问题标全：

| code | 含义 |
| --- | --- |
| `duplicate_id` | nodes / domains / phases 命名空间内 id 重复 |
| `dangling_node` | 关系端点引用了计划里不存在的节点 |
| `self_dependency` | 节点依赖自己（关系边或 `prerequisites` 声明） |
| `circular_dependency` | 前置关系成环（Kahn 拓扑排序，`related`/`extends` 不参与） |
| `missing_node_reference` | 学习阶段引用了不存在的节点 |
| `incomplete_phase_coverage` | 有节点不属于任何阶段（学习路线漏教） |
| `invalid_phase_order` / `phase_order_gap` | 前置节点的阶段号晚于后置节点；阶段号不连续 |
| `orphan_domain` / `domain_mismatch` | 节点引用了不存在的领域；`domain.nodes` 与节点的 `domain_id` 不一致 |
| `negative_hours` / `empty_plan` | 负工时；空领域 / 空节点 / 空阶段 |

`topological_order(plan)` 复用同一套 Kahn 实现，供 `/order` 端点输出学习顺序。

### 八个端点

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/knowledge-plans/generate` | 生成草稿（五阶段串行） |
| GET | `/api/v1/knowledge-plans` | 我的草稿列表（`limit` 1–100） |
| GET | `/api/v1/knowledge-plans/{draft_id}` | 草稿详情（含全量 plan 与生成元数据） |
| PATCH | `/api/v1/knowledge-plans/{draft_id}` | 改标题 / 描述 / 结构；结构改动重新全量校验 |
| POST | `/api/v1/knowledge-plans/{draft_id}/confirm` | 确认（可选 `materialize` 落库） |
| POST | `/api/v1/knowledge-plans/{draft_id}/reject` | 放弃（终态） |
| GET | `/api/v1/knowledge-plans/{draft_id}/versions` | 版本记录 |
| GET | `/api/v1/knowledge-plans/{draft_id}/order` | 依赖拓扑顺序 |

失败语义（六个端点完全统一）：

- 模型 / 超时 / 解析失败 → **200** + `success=false` + `status=failed` + `errorCode`
- 业务校验失败 → **422** + `detail.issues`（全量）
- 草稿不存在或不属于我 → **404**（两者不区分，防 ID 枚举）
- 状态机不允许（如已确认再改）→ **409** + `detail.currentStatus`
- 落库通道未接线 → **501**（能力未实现，不是用户操作错误）

### 草稿生命周期

`generating → draft → (confirmed | rejected)`，失败落 `failed`。每次状态或内容变化追加一条版本（`created` / `generated` / `user_edit` / `confirmed` / `rejected` / `failed`），`revision` 单调递增；`confirmed` 是幂等的（重复确认不新增版本），且是终态，后续 PATCH / reject 一律 409。

### 已知边界（如实记录，不做成「已完成」）

- **草稿存在进程内存里**（`PlanDraftStore`）。重启即清空；多 worker 时各进程一份。要跨重启保留必须先接 PostgreSQL，M4.2 未实现。
- **`materialize=true` 返回 501**：`PlanMaterializer` 只有 `NullMaterializer` 占位，确认后写正式知识体系未接线。
- **owner 是隔离占位不是认证**：来自 `X-Plan-Owner` 头（≤64 字符，`[A-Za-z0-9_-]`），缺省降级 `anonymous`。JWT 落地时只替换 `deps_plan.get_plan_owner` 这一个依赖。
- **`GenerationMetadata.token` 可能为 null**：Provider 不返回 usage 时留空，不虚构数字。

## 目录结构

```text
backend/
  app/
    main.py                    # FastAPI 入口：CORS + 请求日志 + 统一错误 + v1 路由
    core/
      config.py                # pydantic-settings：DSN / repository_backend / 生产校验
      database.py              # 按 DSN 缓存的 Engine / Session 工厂
      uow.py                   # UnitOfWork：事务边界（Repository 只 flush）
      errors.py / logging.py   # 统一错误响应 + 请求日志
    ai/                        # M4.1：Provider 抽象 + 结构化输出引擎
      providers/               # base(Protocol) / mock / openai_compatible / factory
      schemas/                 # AIResult[T] / TokenUsage / Playground Schema
      structured.py            # StructuredOutputEngine：围栏剥离 + Schema 校验
      services/ai_service.py   # 重试 / 退避 / 总超时 / 元数据，永不抛异常
    knowledge_plans/           # M4.2：知识计划生成
      schemas.py               # 计划 / 阶段 / 请求响应的 Pydantic 契约
      prompts.py               # PROMPT_VERSION + 五阶段提示词构造
      validation.py            # 业务校验（含 Kahn 环检测）+ topological_order
      store.py                 # 草稿存储与版本（进程内存，见已知边界）
      service.py               # 五阶段编排 + 装配 + 生命周期
      exceptions.py            # 失败分类：模型 / 解析 / 超时 / 业务 / 状态
    api/v1/
      deps.py                  # 条件依赖注入：Mock/PG 唯一装配点（P0-1）
      deps_mock.py             # Mock 装配，与 deps.py 分离避免循环依赖
      deps_ai.py               # AI Provider / Service 进程级单例
      deps_plan.py             # PlanDraftStore 单例 + owner 隔离占位
      endpoints/               # health / cities / districts / buildings / knowledge
                               #   / ai（Playground） / knowledge_plans
    schemas/                   # Pydantic v2：内部 snake_case / HTTP camelCase
    models/entities.py         # 9 个 SQLAlchemy ORM 实体（不当 Response 使用）
    services/                  # 业务逻辑 + NotFoundError（含 world / relation）
    repositories/
      base.py / mock.py / postgres.py / relations.py
    data/
      nebula_seed.json         # 静态种子（Mock 源 + Seed 输入）
      seed.py                  # 幂等 Seed（slug 存在则更新，否则插入）
    tests/                     # API / 分层 / 错误处理 / PG 集成 / M3.3.1 验收
  alembic/                     # 迁移脚本（9 表初始迁移）
  scripts/
    export_seed.mjs            # 前端 TypeScript -> JSON 种子导出
    smoke_test.py              # 对运行中服务的 HTTP 冒烟
    integration_check.py       # PG 后端 9 项 HTTP 联调
    db_change_check.py         # 关联表改动可见性验证
  requirements.txt / .env.example / pytest.ini
```

## 九个只读端点（M3.x）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/health` | 健康检查 |
| GET | `/api/v1/cities` | 城市列表（含城区与建筑） |
| GET | `/api/v1/cities/{city_id}` | 城市详情 |
| GET | `/api/v1/cities/{city_id}/world` | 世界聚合：建筑 + 知识 + 关系（按 city_id 隔离） |
| GET | `/api/v1/districts/{district_id}` | 城区详情（core 保留 404） |
| GET | `/api/v1/buildings/{building_id}` | 建筑详情（关联表口径） |
| GET | `/api/v1/buildings/{building_id}/knowledge` | 该楼知识节点（按 order_index） |
| GET | `/api/v1/knowledge/{knowledge_id}` | 知识节点详情 |
| GET | `/api/v1/knowledge/{knowledge_id}/relations` | 出边 + 入边 |

成功响应 `{"code": 0, "message": "ok", "data": ...}`；错误 `{"detail": {"code": int, "message": str}}`（404 / 422 / 500 同构，附加字段如 `issues` / `currentStatus` 原样保留）。M4.1 追加 3 个 AI 调试端点、M4.2 追加 8 个知识计划端点，全量 **19 条路径 / 20 个方法**。

## 启动命令

```powershell
cd D:\AIHarness\NebulaCity\backend
# Mock（默认，零 PG 依赖）
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
# PostgreSQL
$env:REPOSITORY_BACKEND = 'postgres'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Swagger UI：<http://127.0.0.1:8000/docs>，OpenAPI：<http://127.0.0.1:8000/openapi.json>。

## 迁移 / 初始化 / 测试命令

```powershell
cd D:\AIHarness\NebulaCity\backend
pip install -r requirements.txt

# 迁移（dev 库；库需先建好，DSN 见 .env.example）
$env:NEBULA_ALEMBIC_DSN = 'postgresql+psycopg://nebulacity:local_dev_password@127.0.0.1:5434/nebulacity'
python -m alembic upgrade head
python -m alembic downgrade base
python -m alembic upgrade head        # 可逆验证

# 幂等 Seed（写入当前 DSN 指向的库）
python -m app.data.seed

# 编译 / 测试
python -m compileall -q app
python -m pytest                            # 全量：Mock + PG 集成
python -m pytest -m "not integration"        # 仅 Mock 基线（不需要 PG）
python -m pytest -m integration              # 仅 PG 集成（需 PG 可达）
```

`.env` 不提交仓库；真实密码只从环境变量 / 本地 `.env` 读取，`.env.example` 仅占位。

## 实测结果（M4.2，2026-12-06）

环境：`backend\.venv`（项目内虚拟环境，**不要用系统 Python**）+ PG 容器 `nebulacity-postgres`（host 5434）。

- `python -m pytest`：**136 passed**（0 skipped）—— 测试分布：test_ai 56 / test_knowledge_plans 31 / test_api 21 / test_postgres 13 / test_m331 7 / test_layers 5 / test_errors 3。
- `python -m compileall -q app`：0 错误。
- `alembic current`：`4e5b9c2fd496 (head)`；本轮无新表，因此无新迁移。
- OpenAPI：19 条路径 / 20 个方法（M3.x 9 + M4.1 3 + M4.2 8）。
- 前端 `npx tsc --noEmit` / `pnpm run build`：0 错误（M4.2 未改前端）。

> 不要引用旧 `smoke_report.json` 冒充本轮结果；每次交付前重跑上述命令。
