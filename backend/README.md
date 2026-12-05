# NEBULA CITY Backend

FastAPI 后端：Controller / Service / Repository 分层、Pydantic v2 Schema、9 个只读 API、统一错误处理与请求日志。支持 **Mock** 与 **PostgreSQL** 双后端，通过 `REPOSITORY_BACKEND` 环境变量切换；生产环境强制 PostgreSQL，禁止静默回退 Mock。不含 RAG / Agent / AI 知识生成，全部端点只读。

## 数据真源与后端切换（M3.3.1）

- **Mock 后端**（`REPOSITORY_BACKEND=mock`，默认）：9 个 API 读 `app/data/nebula_seed.json`（33 建筑 / 72 知识节点），四个 Repository 共用一份 store；关系由 `repositories/relations.py` 两条确定性规则派生 69 条边。该模式**不创建任何 PG Engine / Session**。
- **PostgreSQL 后端**（`REPOSITORY_BACKEND=postgres`）：数据落在 9 张表（User / City / District / Building / KnowledgeNode / BuildingKnowledge / KnowledgeRelation / LearningRecord / LearningSource），UUID 主键 + slug 承载 M3.1 字符串 id，API 只暴露 slug。同一请求内四个 Repository 共享同一 Session，事务由 `core/uow.py` 的 UnitOfWork 统一管理。
- **建筑 ↔ 知识唯一真源**：`building_knowledge` 关联表（含 `order_index` 顺序），`visual_config` 不再保存 `knowledge_node_ids`。建筑详情与 `/buildings/{id}/knowledge` 走同一口径。
- **World 城市隔离**：`WorldService.get_world(city_id)` 的建筑 / 知识 / 关系查询均限定 city_id，不允许跨城混入。
- **驱动**：`psycopg[binary]==3.2.10`，DSN 方言 `postgresql+psycopg://`。PG 模式缺驱动或 DSN 方言错误给清晰 RuntimeError，不回退 Mock。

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
    api/v1/
      deps.py                  # 条件依赖注入：Mock/PG 唯一装配点（P0-1）
      deps_mock.py             # Mock 装配，与 deps.py 分离避免循环依赖
      endpoints/               # health / cities / districts / buildings / knowledge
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

## 九个端点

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

成功响应 `{"code": 0, "message": "ok", "data": ...}`；错误 `{"detail": {"code": int, "message": str}}`（404 / 422 / 500 同构）。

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

## 实测结果（M3.3.1，2026-12-05）

- `python -m pytest`：**Mock 基线 42 passed** + M3.3.1 验收（关联表真源 / 条件注入 / 两城市隔离），PG 可达时集成用例执行；不可达时 `skipif` 跳过并标明原因。
- `python -m compileall -q app`：0 错误。
- 前端 `npx tsc --noEmit`：0 错误；`pnpm run build` 成功。
- PG 集成容器 `nebulacity-postgres`（host 5434），库 `nebulacity` / `nebulacity_test`。

> 不要引用旧 `smoke_report.json` 冒充本轮结果；每次交付前重跑上述命令。
