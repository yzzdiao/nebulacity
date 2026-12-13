# NEBULA CITY · 数据库设计

> PostgreSQL 16 + pgvector。所有表 `created_at timestamptz default now()`、`updated_at` 由触发器维护（省略不写）。
> ID 统一 `text` 存 ULID（可排序、无碰撞、前端友好）。

---

## 1. 设计要点

1. **知识 / 空间彻底分离**：`knowledge_nodes` / `knowledge_edges` 不含任何几何字段；`space_objects` 不含任何知识内容，只有 `node_id` 引用。
2. **版本化世界**：`worlds.version` 递增，旧版保留（可回滚、可对比）。
3. **任务即日志**：`jobs` 存状态机，`job_stages` 存阶段快照，`job_events` 存事件流（SSE 数据源）。
4. **向量挂在节点上**：`knowledge_nodes.embedding vector(1536)`，一期只用于「找相似节点/去重/检索」，不做 RAG 问答。
5. **软删除**：`goals` / `worlds` 有 `deleted_at`，其余硬删（级联）。

---

## 2. ER 图

```mermaid
erDiagram
    users ||--o{ goals : owns
    users ||--o{ sessions : opens
    goals ||--o{ sources : gathers
    goals ||--o{ jobs : triggers
    jobs ||--o{ job_stages : has
    jobs ||--o{ job_events : emits
    goals ||--o| knowledge_graphs : produces
    knowledge_graphs ||--o{ knowledge_nodes : contains
    knowledge_graphs ||--o{ knowledge_edges : contains
    goals ||--o{ learning_routes : plans
    learning_routes ||--o{ route_phases : splits
    route_phases ||--o{ phase_nodes : orders
    knowledge_nodes ||--o{ phase_nodes : placed_in
    goals ||--o| worlds : becomes
    worlds ||--o{ cities : contains
    cities ||--o{ districts : divides
    districts ||--o{ space_objects : holds
    space_objects }o--|| knowledge_nodes : projects
    space_objects ||--o| rooms : opens_into
    rooms ||--o{ sessions : hosts
    sessions ||--o{ messages : contains
    space_objects ||--o| artifacts : binds
    knowledge_nodes ||--o{ reviews : scheduled
    users ||--o{ reviews : studies
```

---

## 3. 表定义

### 3.1 users

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | text PK | | ULID |
| email | citext | unique not null | |
| password_hash | text | not null | argon2 |
| display_name | text | | |
| settings | jsonb | default '{}' | 画质偏好、主题、默认模型 |
| created_at | timestamptz | not null | |

### 3.2 goals

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | text PK | | |
| user_id | text FK→users | not null, on delete cascade | |
| title | text | not null | 用户原始输入「我想系统掌握 AI Agent 工程」 |
| intent | text | | 归一化后的目标描述（AI 产出） |
| level | text | check in ('beginner','intermediate','advanced') | |
| status | text | check in ('draft','gathering','extracting','planning','confirmed','building','ready','failed') | 状态机 |
| deleted_at | timestamptz | | |

索引：`(user_id, created_at desc) where deleted_at is null`

### 3.3 sources

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | text PK | | |
| goal_id | text FK→goals | cascade | |
| kind | text | check in ('url','text','pdf','outline') | |
| origin | text | | URL 或文件名 |
| raw_text | text | | 抽取后的纯文本（最长 2M 字符） |
| token_count | int | | |
| status | text | check in ('ok','unreachable','needs_ocr','too_long') | |
| meta | jsonb | | title/author/fetched_at |

索引：`(goal_id)`

### 3.4 jobs

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | text PK | | |
| goal_id | text FK→goals | cascade | |
| type | text | check in ('pipeline','layout','rebuild') | |
| status | text | check in ('queued','running','succeeded','failed','canceled') | |
| current_stage | text | | acquire/extract/relate/plan/confirm/layout/materialize |
| failed_stage | text | | |
| error | jsonb | | `{code,message,stage}` |
| heartbeat_at | timestamptz | | 用于重启后判定僵死 |
| prompt_versions | jsonb | | `{extract:"v1",relate:"v1"}` |
| started_at / finished_at | timestamptz | | |

索引：`(status, created_at) where status in ('queued','running')`

### 3.5 job_stages

| 列 | 类型 | 说明 |
|---|---|---|
| id | text PK | |
| job_id | text FK→jobs | cascade |
| stage | text | |
| status | text | pending/running/succeeded/failed/skipped |
| input_hash | text | 上游产物 + 提示词版本 hash |
| output | jsonb | 阶段产物快照（≤ 1MB） |
| attempts | int | |
| cost_tokens | int | |
| duration_ms | int | |
| error | jsonb | |

唯一：`(job_id, stage)`

### 3.6 job_events（SSE 数据源）

| 列 | 类型 | 说明 |
|---|---|---|
| id | bigserial PK | 单调递增，作为 SSE event id |
| job_id | text FK→jobs | cascade |
| type | text | stage_start/stage_progress/stage_done/job_done/job_failed/job_resumed/log |
| payload | jsonb | `{stage,pct,message,data}` |
| created_at | timestamptz | |

索引：`(job_id, id)`；保留策略：job 成功 7 天后清理。

### 3.7 knowledge_graphs

| 列 | 类型 | 说明 |
|---|---|---|
| id | text PK | |
| goal_id | text FK→goals unique | 一目标一图（重建则覆盖） |
| version | int | 递增 |
| stats | jsonb | `{node_count,edge_count,domains:[...],truncated:bool}` |

### 3.8 knowledge_nodes

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | text PK | | |
| graph_id | text FK→knowledge_graphs | cascade | |
| temp_id | text | | LLM 原始 id，用于回溯/修复对齐 |
| title | text | not null | |
| summary | text | | ≤ 120 字 |
| domain | text | not null | 自由文本，用于分区聚类（如 `context-engineering`） |
| difficulty | smallint | check 1..5 | |
| depth | smallint | | 学习层级（由 relate 阶段算） |
| importance | real | 0..1 | 影响建筑尺寸 |
| source_refs | jsonb | | `[{source_id, quote}]`；空数组 = unsourced |
| tags | text[] | | |
| embedding | vector(1536) | | |
| content | jsonb | | 扩展内容：要点列表、易错点、面试话术（latent） |

索引：
- `(graph_id)`
- `ivfflat (embedding vector_cosine_ops) with (lists=100)`
- `GIN (tags)`

### 3.9 knowledge_edges

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | text PK | | |
| graph_id | text FK | cascade | |
| from_node | text FK→knowledge_nodes | cascade | |
| to_node | text FK→knowledge_nodes | cascade | |
| kind | text | check in ('prerequisite','contains','related','contrast') | prerequisite 生成道路主干 |
| weight | real | 0..1 | 关系强度，影响道路粗细 |
| note | text | | |

唯一：`(graph_id, from_node, to_node, kind)`
自查：`check (from_node <> to_node)`

### 3.10 learning_routes / route_phases / phase_nodes

```
learning_routes(id, goal_id, graph_id, locked_at, rationale jsonb)
route_phases(id, route_id, seq int, title, goal, est_minutes int)
phase_nodes(id, phase_id, node_id, seq int, role text)  -- role: core|optional|review
```

`locked_at` 非空 = 用户已确认，世界生成中拒绝编辑（423）。

### 3.11 worlds / cities / districts

| 表 | 关键列 |
|---|---|
| worlds | id, goal_id unique, version int, status('draft','building','ready','failed'), seed bigint, style jsonb（调色/雾/光照预设）, deleted_at |
| cities | id, world_id, name, slug, planet text, anchor vector3(jsonb: `{x,y,z}`), radius real, palette jsonb |
| districts | id, city_id, name, domain text, phase_seq int, centroid jsonb, footprint real, kind text('residential','lab','core','archive') |

`worlds.seed`：布局算法的确定性种子，同 seed + 同图 = 同世界。

### 3.12 space_objects（空间真相）

| 列 | 类型 | 说明 |
|---|---|---|
| id | text PK | |
| city_id | text FK | |
| district_id | text FK null | 道路为 null |
| node_id | text FK→knowledge_nodes null | 道路/装饰为 null |
| kind | text | building / road / artifact / prop / landmark |
| archetype | text | 资产键，如 `bld.lab` |
| transform | jsonb | `{pos:[x,y,z], rot:[x,y,z], scale:[x,y,z]}` |
| params | jsonb | 建筑参数：高度/楼层数/窗格密度/颜色变体 |
| lod_group | text | 场景分组，用于整组显隐 |
| state | text | locked / available / in_progress / mastered（由 reviews 派生，落库便于快照） |
| sort_key | int | 渲染顺序/稳定性 |

索引：`(city_id, lod_group)`；`(node_id)`

### 3.13 rooms

| 列 | 类型 | 说明 |
|---|---|---|
| id | text PK | |
| object_id | text FK→space_objects unique | 一建筑一房间（一期） |
| node_id | text FK→knowledge_nodes | 冗余便于查询 |
| layout | jsonb | 房间内记忆物摆位、展台坐标 |
| entry_state | jsonb | 首入视角、镜头路径 |

### 3.14 sessions / messages

| 表 | 关键列 |
|---|---|
| sessions | id, user_id, room_id, node_id, mode('explore','study','quiz'), started_at, ended_at, summary jsonb |
| messages | id, session_id, role('user','assistant','system'), content text, meta jsonb(tokens/model/latency), created_at |

### 3.15 artifacts（记忆物）

| 列 | 类型 | 说明 |
|---|---|---|
| id | text PK | |
| object_id | text FK→space_objects | |
| node_id | text FK | |
| kind | text | cube/shard/orb/tablet/ring —— 决定视觉编码 |
| payload | jsonb | 记忆内容：核心定义、类比、易错点、关键词 3-5 个 |
| mnemonic | text | 记忆钩子（用户可编辑） |

### 3.16 reviews（间隔重复）

| 列 | 类型 | 说明 |
|---|---|---|
| id | text PK | |
| user_id / node_id | text | 唯一 `(user_id,node_id)` |
| ease | real default 2.5 | SM-2 |
| interval_days | int default 0 | |
| repetitions | int default 0 | |
| due_at | timestamptz | |
| last_grade | smallint | 0-5 |
| lapses | int | |

索引：`(user_id, due_at)`

### 3.17 llm_calls（成本与回溯）

| 列 | 类型 |
|---|---|
| id | bigserial PK |
| job_id | text null |
| stage | text |
| model | text |
| prompt_version | text |
| tokens_in / tokens_out | int |
| cost_usd | numeric(10,6) |
| latency_ms | int |
| status | text |
| error | text |
| created_at | timestamptz |

---

## 4. 关键查询

**世界快照（一次查询拿全）**
```sql
SELECT so.*, kn.title, kn.summary, kn.difficulty, kn.domain
FROM space_objects so
LEFT JOIN knowledge_nodes kn ON kn.id = so.node_id
WHERE so.city_id = $1
ORDER BY so.sort_key;
```

**待复习队列**
```sql
SELECT r.node_id, r.due_at, kn.title
FROM reviews r JOIN knowledge_nodes kn ON kn.id = r.node_id
WHERE r.user_id = $1 AND r.due_at <= now()
ORDER BY r.due_at LIMIT 20;
```

**城市掌握度**
```sql
SELECT so.state, count(*) FROM space_objects so
WHERE so.city_id=$1 AND so.kind='building' GROUP BY so.state;
```

**相似节点（去重/推荐）**
```sql
SELECT id, title, 1 - (embedding <=> $1) AS sim
FROM knowledge_nodes WHERE graph_id=$2
ORDER BY embedding <=> $1 LIMIT 5;
```

**节点依赖闭包（解锁判定）**
```sql
WITH RECURSIVE pre AS (
  SELECT from_node FROM knowledge_edges
  WHERE to_node=$1 AND kind='prerequisite'
  UNION
  SELECT e.from_node FROM knowledge_edges e JOIN pre ON e.to_node = pre.from_node
  WHERE e.kind='prerequisite'
)
SELECT n.id, n.title, (r.repetitions > 0) AS learned
FROM pre JOIN knowledge_nodes n ON n.id = pre.from_node
LEFT JOIN reviews r ON r.node_id = n.id AND r.user_id=$2;
```

---

## 5. 状态机

```
goals.status
  draft ──► gathering ──► extracting ──► planning ──► confirmed ──► building ──► ready
                                  │            │                    │
                                  └── failed ◄─┴────────────────────┘
（failed 可从 planning/confirmed/building 重入对应阶段）

space_objects.state（派生 + 落库）
  locked ──(前置全 learned)──► available ──(首入房间)──► in_progress ──(reviews.repetitions≥2)──► mastered
```

---

## 6. 迁移与种子

- Alembic，`versions/` 下每表一版；禁止在 service 里 `create_all`。
- 种子脚本 `make seed`：1 个 demo 用户 + 1 个 goal（AI Agent 工程）+ 20 节点示例图 + 城市，用于前端无后端联调（也可直接跑真流水线）。
- 备份：一期用 `pg_dump` 每日；无 PITR。

---

## 7. 容量估算（一期）

| 表 | 单用户量级 | 备注 |
|---|---|---|
| goals | 3-10 | |
| knowledge_nodes | 20-60 / 图 | |
| space_objects | ~1.3 × nodes | 建筑+记忆物+道路 |
| job_events | 50-200 / job | 7 天清理 |
| messages | 数百 | |

单机 PG 完全够，无需分库分表。

---

## 8. 实现现状（M4.5 · 2026-12-06 实测）

> 以上 1–7 节是**编码前的设计基线**，本节记录落地后的真实表结构。两者不一致时以本节为准。
> 依据：`backend/app/models/` 20 个 ORM 实体 + `alembic head = 851bc18ac3d9`，PG 里实测 21 张表（20 实体 + `alembic_version`）。
> M5.1 追加 §9（+3 张世界表，head 推到 `8f21c4d7ab90`）。

### 8.1 表清单（20）

| 来源 | 表 | 说明 |
|---|---|---|
| M3.1 | `users` / `cities` / `districts` / `buildings` | 世界只读数据 |
| M3.2 | `knowledge_nodes` / `building_knowledge` / `knowledge_relations` / `learning_records` | 知识 + 建筑映射 |
| M3.2 | `learning_sources` | 资料来源（M4.5 扩了 13 列，见 8.3） |
| M4.3 | `acquisition_jobs` / `source_chunks` / `knowledge_evidence` | 采集任务 / 分块 / 证据 |
| M4.4 | `graph_drafts` / `graph_versions` / `graph_nodes` / `graph_relations` / `graph_evidence_bindings` / `graph_conflicts` | 知识图谱草稿 / 版本 / 节点 / 关系 / 绑定 / 冲突 |
| M4.5 | `plan_drafts` / `plan_versions` | 知识计划草稿 / 版本快照 |
| M5.1 | `worlds` / `world_blueprints` / `world_objects` | 世界 / 蓝图快照 / 空间对象投影（见 §9） |

设计稿里的 `goals` / `jobs` / `job_stages` / `job_events` / `knowledge_graphs` / `learning_routes` / `route_phases` / `phase_nodes` / `worlds`（M5.1 已按新语义建表，见 §9）/ `space_objects`（M5.1 以 `world_objects` 落地）/ `rooms` / `sessions` / `messages` / `artifacts` / `reviews` / `llm_calls` **尚未建表** —— 它们属于 M5 世界生成与学习闭环。实际实现用 `plan_drafts`（目标+计划）替代了 `goals`、用 `acquisition_jobs` 替代了 `jobs`，命名不同但职责对应。

### 8.2 关键外键（真实约束名）

```
acquisition_jobs.knowledge_node_id  -> knowledge_nodes.id      RESTRICT  (nullable)
source_chunks.job_id                -> acquisition_jobs.id    CASCADE
source_chunks.source_id             -> learning_sources.id     CASCADE
knowledge_evidence.job_id           -> acquisition_jobs.id    CASCADE
knowledge_evidence.source_id        -> learning_sources.id     RESTRICT
knowledge_evidence.chunk_id         -> source_chunks.id        CASCADE
graph_relations.source_node_id      -> graph_nodes.id          (Uuid)
graph_relations.target_node_id      -> graph_nodes.id          (Uuid)
graph_evidence_bindings.node_id     -> graph_nodes.id          CASCADE
graph_evidence_bindings.evidence_id -> knowledge_evidence.id   RESTRICT
graph_evidence_bindings.source_chunk_id    -> source_chunks.id    RESTRICT (nullable)
graph_evidence_bindings.learning_source_id -> learning_sources.id RESTRICT (nullable)
fk_learning_source_job (显式命名)
learning_sources.job_id             -> acquisition_jobs.id    CASCADE
plan_versions.draft_id              -> plan_drafts.id          CASCADE
world_blueprints.world_id           -> worlds.id               CASCADE
world_objects.world_id              -> worlds.id               CASCADE
world_objects.graph_node_id         -> graph_nodes.id          SET NULL  (nullable)
```

`knowledge_evidence.source_id` 用 RESTRICT 而非 CASCADE：证据的存在意义是溯源，来源被删掉后证据就成了无法核实的断言，宁可拦住删除也不产生孤儿。

### 8.3 `learning_sources` 的语义变化

设计稿里它只是「知识节点挂参考资料」。M4.3 采集落地后必须承载「一次任务采到的来源」，因此 M4.5 加了 13 列并放宽了一个 NOT NULL：

| 列 | 类型 | 可空 | 说明 |
|---|---|---|---|
| `owner` | varchar(64) | NO | 归属，默认 `anonymous` |
| `job_id` | uuid | YES | FK → `acquisition_jobs.id` CASCADE |
| `slug` | varchar(64) | YES | 领域 ID，如 `src-00000001`；部分唯一索引 `WHERE slug IS NOT NULL` |
| `final_url` | text | YES | 跟随重定向后的地址 |
| `domain` | varchar(255) | NO | 默认 `''` |
| `trust` | integer | NO | 0-4，规则算出 |
| `trust_reason` | varchar(255) | NO | 默认 `''` |
| `fetch_error` / `fetch_error_code` | text / varchar(64) | YES | 抓取失败原因 |
| `http_status` | smallint | YES | |
| `content_type` | varchar(128) | YES | |
| `fetched_at` | timestamptz | YES | |
| `processing_version` | varchar(32) | NO | 默认 `m4.3.v1` |

`knowledge_node_id` 从 NOT NULL 改为 **nullable**：采集开始时还不知道最终落哪个知识节点，硬要求会逼着调用方编一个。

### 8.4 迁移链

```
4e5b9c2fd496  initial 9 entities
89e3d6a33d62  + acquisition 3 tables
5e92ef3279b1  + knowledge graph 6 tables
851bc18ac3d9  + plan 2 tables, learning_sources 13 cols, acquisition_jobs.groundings
8f21c4d7ab90  + world 3 tables                                                        ← head
```

`851bc18ac3d9` 的 `downgrade()` 含一条**有损**语句 `DELETE FROM learning_sources WHERE knowledge_node_id IS NULL`（新 schema 允许不挂节点的来源，旧 schema 不允许；不删则 `SET NOT NULL` 整体失败）。回滚前应先导出这部分行。

---

## 9. 实现现状追加：M5.1 世界生成三表（2026-12-06 实测）

> 依据：`backend/app/models/world.py`（181 行）+ `backend/alembic/versions/8f21c4d7ab90_add_world_generation_3_tables.py`（191 行）。
> `alembic head = 8f21c4d7ab90`，全库 **23 张表**（20 M4.5 + 3 M5.1），PG 里实测 24 张（含 `alembic_version`）。

### 9.1 三张表的分工

| 表 | 粒度 | 为什么单独存在 |
|---|---|---|
| `worlds` | 一个「世界」= 某图谱 + 某套生成配置 | `worlds.slug` 由 `(owner, graphId, configSignature)` 派生，所以「同一图谱能否生成多个不同风格的世界」由主键唯一约束天然回答，不需要额外开关 |
| `world_blueprints` | 世界的某一个版本 | 整份蓝图是**不可变快照**（JSONB），版本号 `(world_id, blueprint_version)` 唯一。这是「如何查看历史世界版本」的实现方式 |
| `world_objects` | 蓝图里的每个空间对象一行 | 蓝图 JSON 里已经有一切，但这张表让「某城区有哪些楼」「某知识节点落在哪间房」可以**按行查**，不必反序列化整份蓝图，供后续分区加载与空间索引使用 |

`world_objects` 是**投影**不是真源：真源是 `world_blueprints.blueprint`。两者由 `WorldRepository.sync_objects()` 在同一事务里保持同步。

### 9.2 `worlds`

| 列 | 类型 | 可空 | 说明 |
|---|---|---|---|
| `id` | uuid | NO | PK |
| `slug` | varchar(96) | NO | `world-{sha256[:12]}`，由 `(owner, graph_id, config_signature)` 派生 |
| `owner` | varchar(64) | NO | 归属，默认 `anonymous` |
| `graph_id` | varchar(128) | NO | 指向 M4.4 图谱（`graph_versions.graph_id`） |
| `name` / `description` | varchar(128) / text | NO | 展示用，`description` 默认 `''` |
| `status` | varchar(16) | NO | `active` / `archived`，默认 `active` |
| `generation_config` | jsonb | NO | 完整 `WorldGenerationConfig` |
| `config_signature` | varchar(64) | NO | 配置指纹，与 `slug` 一起构成「同配置 = 同世界」 |
| `current_blueprint_version` | integer | NO | 指向 `world_blueprints`，默认 `0`（尚未生成） |
| `latest_graph_version_no` | integer | NO | 上次生成时读的图谱版本，`sync` 用它判断是否落后 |
| `created_at` / `updated_at` | timestamptz | NO | `updated_at` 有 `onupdate` |

约束：`uq_world_owner_slug (owner, slug)`、`ck_world_status status IN ('active','archived')`、`ck_world_blueprint_version current_blueprint_version >= 0`、`ix_world_owner_graph (owner, graph_id)`。

### 9.3 `world_blueprints`

| 列 | 类型 | 可空 | 说明 |
|---|---|---|---|
| `id` | uuid | NO | PK |
| `world_id` | uuid | NO | FK → `worlds.id` **CASCADE** |
| `owner` | varchar(64) | NO | 冗余存一份，让按 owner 查蓝图不必 JOIN |
| `blueprint_version` | integer | NO | 从 1 开始，`(world_id, blueprint_version)` 唯一 |
| `graph_id` / `graph_version_no` | varchar(128) / integer | NO | 这份蓝图基于哪个图谱版本 |
| `schema_version` | varchar(16) | NO | 默认 `m5.1.0`，蓝图结构版本，前端据此判断能否渲染 |
| `config_version` | varchar(16) | NO | 默认 `m5.1.0`，配置结构版本（与 `generation_config` 内容无关） |
| `asset_version` | varchar(16) | NO | 默认 `m5.1.0`，资产清单版本 |
| `status` | varchar(16) | NO | `draft` / `ready` / `stale` / `archived` |
| `blueprint` | jsonb | NO | **整份 `WorldBlueprint`**（含 districts / connections / traceIndex / bounds） |
| `generation_metadata` | jsonb | NO | 计数、`checksum`、`warnings`、`elapsedMs` |
| `checksum` | varchar(64) | NO | 列冗余一份便于 SQL 比对；权威值在 `blueprint.generationMetadata.checksum`，两者必须相同（`verify` 端点校验） |
| `stale_reason` | text | NO | 默认 `''`；图谱更新后 `mark_stale` 写入原因 |
| `created_at` | timestamptz | NO | |

约束：`uq_world_blueprint_world_no (world_id, blueprint_version)`、`ck_world_blueprint_version_no blueprint_version >= 1`、`ck_world_blueprint_status status IN ('draft','ready','stale','archived')`、`ix_world_blueprint_owner_world (owner, world_id)`、`ix_world_blueprint_graph (graph_id, graph_version_no)`。

### 9.4 `world_objects`

| 列 | 类型 | 可空 | 说明 |
|---|---|---|---|
| `id` | uuid | NO | PK |
| `world_id` | uuid | NO | FK → `worlds.id` **CASCADE** |
| `stable_id` | varchar(96) | NO | `sd-…` 城区 / `sb-…` 建筑 / `sr-…` 房间 / `ma-…` 锚点；`(world_id, stable_id)` 唯一 |
| `kind` | varchar(16) | NO | `district` / `building` / `room` / `anchor` |
| `parent_stable_id` | varchar(96) | NO | 父对象 stable_id，默认 `''`（城区无父） |
| `graph_node_ref` | varchar(128) | NO | 反查用：M4 图谱快照里的 `source_ref`，默认 `''`（城区没有单一节点） |
| `graph_node_id` | uuid | **YES** | FK → `graph_nodes.id`，**`ON DELETE SET NULL`** |
| `first_version` | integer | NO | 该对象首次出现的蓝图版本 |
| `last_version` | integer | NO | 最后一次出现的蓝图版本 |
| `removed_in_version` | integer | YES | 已消失时记版本号，行**保留** |
| `position` | jsonb | NO | `{x,z}` 或 `{x,z,level}` 或 `{angle,radius,height}` |
| `payload` | jsonb | NO | 该对象自己的属性（name / height / footprint / …），**不复制正文** |
| `updated_at` | timestamptz | NO | |

约束：`uq_world_object_stable (world_id, stable_id)`、`ck_world_object_kind kind IN ('district','building','room','anchor')`、`ck_world_object_first_version first_version >= 1`、`ix_world_object_world_kind (world_id, kind)`、`ix_world_object_graph_ref (world_id, graph_node_ref)`、`ix_world_object_parent (world_id, parent_stable_id)`。

**为什么 `graph_node_id` 用 `SET NULL` 而不是 `RESTRICT`**：M4.4 每次 commit 都 `clear_graph_nodes` 把该图旧节点行全删再重建，RESTRICT 会让「重新提交知识图谱」这个**正常流程**被卡死。SET NULL 让节点消失时空间对象保留为历史，`graph_node_ref` 字符串仍可追溯到旧 ref，符合 §7「知识节点删除后如何处理原建筑和房间」。

### 9.5 三态增量语义

`WorldRepository.sync_objects(*, world_id, version, index, previous)` 只做三件事，不删行：

| 情况 | 动作 |
|---|---|
| 新 `stable_id`（`stable_id` 是由语义派生的，加节点不会改变既有对象的 id） | INSERT，`first_version = last_version = version` |
| 已存在 | UPDATE `last_version` / `position` / `payload`；若 `removed_in_version` 非空则清空（**复活计数**） |
| 本版不再出现 | 只写 `removed_in_version = version`，**行保留** |

`stable_id` 用 `sha256(prefix ‖ semantic_parts)[:12]`，语义部分包含域 id / 节点 ref 等稳定标识，**不含坐标、不含序号、不含时间**，所以「新增一个知识节点不会导致整座城市的位置全部改变」。

### 9.6 迁移链（更新）

```
4e5b9c2fd496  initial 9 entities
89e3d6a33d62  + acquisition 3 tables
5e92ef3279b1  + knowledge graph 6 tables
851bc18ac3d9  + plan 2 tables, learning_sources 13 cols, acquisition_jobs.groundings
8f21c4d7ab90  + world 3 tables
b7d3e9f24a15  + world planning 2 tables                                               ← head
```

`8f21c4d7ab90` 的 `downgrade()` 纯逆向 drop（objects → blueprints → worlds），**无有损语句**：世界可以整座重生成，没有「回滚就丢数据」的顾虑。dev / test 双库 `upgrade head` / `downgrade 851bc18ac3d9` / `upgrade head` 往返实测通过。


---

## 10. M5.2 世界规划表（实现现状，实测为准）

M5.2 新增 2 张表，全库从 23 张增至 **25 张**。与 M5.1 的 `worlds` 系列分开：规划表存「可审核的意图」，世界表存「可渲染的事实」，确认时才由前者产出后者。

### 10.1 两表分工

| 表 | 职责 | 写入时机 |
|---|---|---|
| `world_plan_drafts` | 规划草稿当前态 + 校验报告 + 生成元数据 + 乐观锁 | generate / save_content / confirm / reject |
| `world_plan_versions` | 每次内容变更的不可变快照 | save_content / confirm / reject 各写一条 |

### 10.2 `world_plan_drafts`（22 列）

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | uuid PK | 主键对外只作定位，slug 才是稳定标识 |
| `owner` | varchar(64) | 字符串非 FK：`users` 只有 seed，设 FK 会让未登录流程 500 |
| `slug` | varchar(64) | `wp-{sha256(owner‖graphId‖version)[:12]}`，同目标复用同一草稿 |
| `graph_id` / `graph_version` | varchar(128) / int | 指向 M4.4 已提交版本，**只读不写知识层** |
| `world_id` | varchar(96) | 对应 M5.1 `worlds.slug`，generate 时按 owner+graph+config 派生 |
| `status` | varchar(16) | `generating` / `pending_review` / `confirmed` / `rejected` / `failed` |
| `revision` | int | 乐观锁；`expected_revision` 不符报 409 |
| `dedupe_key` / `idempotency_key` | varchar(64) / varchar(128) NULL | `UNIQUE(owner, dedupe_key)` 之外的幂等兜底 |
| `content` / `validation` | jsonb NULL | `PlanningDraftContent` / `ValidationReport` 快照 |
| `metadata` | jsonb NOT NULL | ORM 属性 `metadata_json`；含 `aiParticipated` / stages / token |
| `preferences` / `generation_config` | jsonb NOT NULL | 用户偏好与生成配置快照 |
| `config_signature` | varchar(64) | 配置哈希，决定「同图谱能否有多风格规划」 |
| `confirmed_at` | varchar(32) NULL | 确认时间 |
| `committed_blueprint_version` | int NULL | 确认产出的蓝图版本号；确认前为空 |
| `error_code` / `error_message` | varchar(64) NULL / text NULL | 失败留痕（含失败阶段） |
| `created_at` / `updated_at` | timestamp | `server_default=now()` |

约束（实测 9 个）：`uq_world_plan_draft_owner_slug(owner, slug)` / `uq_world_plan_draft_owner_idem(owner, idempotency_key)` / `ck_world_plan_draft_status IN (...五态)` / `ck_world_plan_draft_revision >= 1` + 主键 2 个；索引 `ix_world_plan_draft_owner_status(owner, status)` / `ix_world_plan_draft_graph(graph_id, graph_version)` + 2 个唯一索引。

### 10.3 `world_plan_versions`（11 列）

`id` / `draft_id` FK→`world_plan_drafts.id CASCADE` / `version` / `status` / `reason varchar(64)` / `revision` / `cluster_count` / `district_count` / `building_count` / `snapshot jsonb` / `created_at`。
约束：`uq_world_plan_version_draft_no(draft_id, version)` / `ck_world_plan_version_no >= 1` / `ix_world_plan_version_draft`。

### 10.4 三态与版本语义

- `failed` **不在终态集合**：可重新生成（复用同一 slug），但不可确认；历史失败留在 versions 快照。
- `confirm` 已 confirmed 幂等短路，不写第二个蓝图版本；用户双击不会多出一版没人看的世界。
- `PATCH` / `confirm` / `reject` 全部带 `expected_revision`，冲突 409。

### 10.5 Migration `b7d3e9f24a15`

`down_revision='8f21c4d7ab90'`。JSONB 列 `server_default='{}'::jsonb`；`downgrade()` 逆序 drop（versions → drafts），无数据依赖。dev/test 双库 `upgrade head → downgrade 8f21c4d7ab90 → upgrade head → downgrade base → upgrade head` 五步往返实测全 EXIT 0，head = `b7d3e9f24a15`。

---

## 11. M5.3 空间布局两表（实现现状，实录为准）

M5.2 把「语义意图」落成草稿；M5.3 把草稿落成「几何事实」。两表分工：

| 表 | 职责 | 谁的视角 |
|---|---|---|
| `layout_runs` | 布局运行的**身份与当前态**：哪个 owner、从哪个草稿、什么配置、最新是第几版 | 服务层的入口 |
| `layout_results` | 每个版本的**不可变快照**：`layout` / `validation` / `quality` / `checksum` | 历史与回放 |

**为什么不合并成一张表**：当前态与历史是两种访问模式。合并要么每次读当前版都要 `max(version)` 聚合，要么历史版本被覆盖后回不到旧版。M5.2 的 `plan_drafts` / `plan_versions` 已按同样理由分开，这里保持一致。

### 11.1 `layout_runs`（21 列）

```
id / owner / slug / world_id / draft_id / graph_id / graph_version /
status / latest_version / config_signature / input_fingerprint /
algorithm_version / idempotency_key / layout / validation / quality /
config / error_code / error_message / created_at / updated_at
```

- `slug` 形如 `lay-<sha256(owner‖draft_id‖config_signature)[:12]>`，**这是对外的 `layoutId`**。
- `status ∈ {generating, ready, stale, failed}`。`stale` = 上游图谱版本前进但布局未重算（`sync` 语义，不自动重建）。
- `idempotency_key` 与 `owner` 组成 `uq_layout_run_owner_idem`；同一 key 二次提交复用同一 slug，不产生第二条记录。
- `latest_version` 是单调递增的版本号（`ck_layout_run_version >= 0`），与 `layout_results.version` 一一对应。

### 11.2 `layout_results`（13 列）

```
id / run_id / version / layout_id / input_fingerprint / config_signature /
algorithm_version / checksum / layout / validation / quality / reason / created_at
```

- `run_id` 外键 `fk_layout_result_run`，`ON DELETE CASCADE`（删 run 连带清历史，避免孤儿版本）。
- `uq_layout_result_run_version` 保证同 run 的版本号唯一 —— 这是「版本号不能跳号也不能重复」的唯一真实约束，其余靠服务层。
- `reason ∈ {generated, regenerated, partial_update}`，用于回答「这一版是为什么产生的」。
- `checksum` 是布局内容的规范序列化哈希（排除 `elapsed_ms` 与 `warnings`），**同一 `(graph_version, draft_checksum, config_signature)` 必得同一 checksum**，可直接当缓存键。
- `layout_id` 这里是**几何内容哈希**，与 `layout_runs.slug` 是两个不同身份（见 `M5.3-DELIVERY.md` §7 缺陷 A）。

### 11.3 索引与约束（PG 实测）

索引 9：`pk_layout_runs` / `pk_layout_results` / `uq_layout_run_owner_slug` / `uq_layout_run_owner_idem` / `uq_layout_result_run_version` / `ix_layout_run_owner_status` / `ix_layout_run_world` / `ix_layout_result_run` / `ix_layout_result_fingerprint`

约束 9：`ck_layout_run_status` / `ck_layout_run_version` / `ck_layout_result_version` / `fk_layout_result_run` + 上述 4 个 uq + 2 个 pk

### 11.4 迁移链（第 6 支）

```
4e5b9c2fd496（9 基础）
→ 89e3d6a33d62（+3 获取）
→ 5e92ef3279b1（+6 图谱）
→ 851bc18ac3d9（+2 计划 + learning_sources 13 列大改）
→ 8f21c4d7ab90（+3 世界）
→ b7d3e9f24a15（+2 世界规划）
→ c4a91e2f7b08（+2 布局）   ← 当前 head
```

dev（`nebulacity`）与 test（`nebulacity_test`）双库各跑 `upgrade head → downgrade b7d3e9f24a15 → upgrade head → downgrade base → upgrade head`，**10 次调用 EXIT 全 0**，两库均停在 `c4a91e2f7b08 (head)`。

---

## 12. M5.5 学习闭环四表（实现现状，实录为准）

M5.3 把草稿落成几何事实；M5.5 把几何事实挂上「学习行为」。四表分工：

| 表 | 职责 | 谁的视角 |
|---|---|---|
| `learning_progress` | 一个 owner 在一个知识点上的**当前学习态**：掌握度、信心、计数、复习计划 | 面板与调度器的唯一真源 |
| `memory_cues` | 空间记忆线索（锚点 / 隐喻 / 故事 / 口诀 / 绑定物品），可编辑可重新生成 | 学习者 |
| `recall_questions` | 七题型题目，每题带 rubric 维度、关键点、参考答案 | 出题与判分 |
| `recall_attempts` | 每次作答的**不可变记录**：答案、评分结果、掌握度前后、复习快照 | 追溯与申诉 |

### 12.1 `learning_progress`（25 列 / 2 索引 / 7 约束）

```
id / owner / node_ref / learning_status / mastery_score / mastery_level /
confidence_level / attempt_count / correct_count / incorrect_count /
correct_streak / review_count / on_time_reviews / learning_duration_ms /
importance / interval_days / ease / last_reviewed_at / next_review_at /
mastery_reasons / review_reasons / mastery_algorithm / scheduler_version /
created_at / updated_at
```

- `owner` 是 `String(64)`，**不是 FK**。M4 之后全项目统一走 owner 字符串（`X-Plan-Owner` / JWT sub）。
- `node_ref` 是知识点引用（来自 M5.2 草稿的 `source_refs[].source_ref`）；`uq_learning_progress_owner_node` 保证 `(owner, node_ref)` 唯一。
- 五条 CHECK：`ck_learning_progress_mastery`（`mastery_score` 0–1）/ `ck_learning_progress_confidence`（0–1）/ `ck_learning_progress_counts`（`correct_count`、`incorrect_count` 均 ≥ 0）/ `ck_learning_progress_count_sum`（`correct_count + incorrect_count <= attempt_count`）/ `ck_learning_progress_status`（`not-started` / `learning` / `mastered`）。
- `mastery_reasons` / `review_reasons` 是 JSONB 数组，**每条都是人话**：`"近期加权正确率 0.83（5 次样本，样本饱和 0.62）"`、`"复习风险 medium，优先级 0.61（掌握度 0.72、重要度 0.50）"`。面板直接渲染，不做二次解释。
- `learning_duration_ms` 只累加展示，**不参与掌握度计算** —— `MasteryInput` 类型上就没有时长字段。
- 两索引：`ix_learning_progress_owner_status`（按 owner 列学习态）、`ix_learning_progress_next_review`（扫到期）。

### 12.2 `memory_cues`（16 列 / 1 索引 / 4 约束）

```
id / cue_id / owner / node_ref / spatial_anchor / visual_metaphor / story /
mnemonic / items / revision / source / confirmed / provider / model /
created_at / updated_at
```

- `uq_memory_cue_owner_node`：一个知识点一条线索。重新生成是**抬 revision 覆盖**，不是新增行。
- `ck_memory_cue_revision`（`revision >= 1`，单调递增）；`ck_memory_cue_source`（`ai` / `user`）—— 用户改过就永久标 `user`，不再假装是 AI 生成的。
- `confirmed` 由用户显式置位（server_default `false`），索引 `ix_memory_cue_owner_confirmed`。
- `provider` / `model` **只在 `ai_participated=true` 时写入**；本地兜底时留空，不把兜底伪装成模型产物。
- `items` 是 JSONB 数组（绑定的记忆物品清单）。

### 12.3 `recall_questions`（17 列 / 1 索引 / 5 约束）

```
id / question_id / owner / node_ref / question_type / seq / difficulty /
prompt / reference_answer / explanation / rubric / key_points / options /
correct_option / source / prompt_version / created_at
```

- `uq_recall_question_id` 全局唯一；`uq_recall_question_scope` 约束 `(owner, node_ref, question_type, seq)` —— 同题型同序号只能有一题，重复生成是覆盖。
- `ck_recall_question_type` 七值：`multiple-choice` / `short-answer` / `explain-principle` / `recount-flow` / `compare-tech` / `apply-scenario` / `design-architecture`。
- `ck_recall_question_difficulty`：`difficulty` 1–5。
- `rubric` 是 JSONB 数组，每项 `{key, label, weight, must_hit, hint}`；**权重在后端写死，不来自模型**。
- `correct_option` 仅多选题有值（`String(8)`，可空）。
- `prompt_version` 记生成时用的提示词版本（`m5.5.v1`），便于日后比对。

### 12.4 `recall_attempts`（19 列 / 1 索引 / 6 约束）

```
id / slug / attempt_id / owner / node_ref / question_id / answer /
grading_status / score / evaluation / error_code / error_message /
mastery_before / mastery_after / status_before / status_after /
review_snapshot / duration_ms / created_at
```

- **幂等键是 `uq_recall_attempt_owner_attempt`，即 `(owner, attempt_id)`**，不是全局 `attempt_id`。全局唯一会让两个用户各自生成同一 `attemptId` 时撞 `UniqueViolation` 500 —— 这是本轮实测发现并修掉的缺陷。
- `ck_recall_attempt_grading_status`：`graded` / `failed` / `pending`。评分失败落 `failed` + `error_code`，**不产生掌握度变化**（`mastery_after == mastery_before`）。
- `ck_recall_attempt_score`、`ck_recall_attempt_mastery_before`、`ck_recall_attempt_mastery_after`：三个 0–1 区间。
- `evaluation` 是 JSONB：`{score, verdicts, weightedSum, weightTotal, mustHitMissed, capped, feedback, followUp, rubricVersion, algorithmVersion}`。
- `review_snapshot` 是 JSONB：`{intervalDays, nextReviewAt, ease, priority, risk, reasons}` —— 记录「当时为什么排到那天」，日后调算法不影响历史解释。
- 索引 `ix_recall_attempt_owner_node (owner, node_ref, created_at)`：按人按知识点取最近成绩，是 `_recent_scores()` 的支撑索引。

### 12.5 索引与约束汇总（ORM 实测）

```
索引 5：ix_learning_progress_owner_status / ix_learning_progress_next_review /
        ix_memory_cue_owner_confirmed / ix_recall_question_owner_node /
        ix_recall_attempt_owner_node
唯一 5：uq_learning_progress_owner_node / uq_memory_cue_owner_node /
        uq_recall_question_id / uq_recall_question_scope / uq_recall_attempt_owner_attempt
CHECK 13：ck_learning_progress_{mastery,confidence,counts,count_sum,status} /
          ck_memory_cue_{revision,source} /
          ck_recall_question_{type,difficulty} /
          ck_recall_attempt_{score,mastery_before,mastery_after,grading_status}
主键 4：pk_learning_progress / pk_memory_cues / pk_recall_questions / pk_recall_attempts
```

### 12.6 迁移链（第 8 支）

```
4e5b9c2fd496（9 基础）
→ 89e3d6a33d62（+3 获取）
→ 5e92ef3279b1（+6 图谱）
→ 851bc18ac3d9（+2 计划 + learning_sources 13 列大改）
→ 8f21c4d7ab90（+3 世界）
→ b7d3e9f24a15（+2 世界规划）
→ c4a91e2f7b08（+2 布局）
→ d9f2a71c3e60（+4 学习）   ← 当前 head
```

dev（`nebulacity`）与 test（`nebulacity_test`）双库各跑 `upgrade head → downgrade c4a91e2f7b08 → upgrade head → downgrade base → upgrade head`，**EXIT 全 0**，两库均停在 `d9f2a71c3e60 (head)`，表数 **31**（+ `alembic_version` 实为 32）。

### 12.7 为什么新建 `learning_progress` 而不复用 `learning_records`

M3.2 的 `learning_records` 是 `user_id`（`users.id` 的 FK UUID）+ `knowledge_node_id`（FK）+ `mastery_score` + `review_count` + 两时间戳。M5.5 需要的是 owner 字符串 + 25 列 + 五条 CHECK。三个方案都不成立：

1. **强行插 `learning_records`** → `user_id` 是 `users.id` FK，owner 字符串不是 UUID，直接 `ForeignKeyViolation`。
2. **放宽 `learning_records.user_id` 为非 FK 字符串** → 破坏 M3.2 已定的「学习记录必属某个注册用户」语义，`uq_learning_record_user_node` 的含义随之改变。
3. **给 `users` 批量造行** → 未登录流程（`X-Plan-Owner` 匿名 owner）每次写一行假用户，污染用户表。

所以新建 `learning_progress`（owner `String(64)` 无 FK），`learning_records` 保持只读派生（`derive_learning_records()` 恒返回 `not-started`，docstring 已注明「本阶段没有任何写入端点」）。**代价是同一语义存在两张表**，这是已知取舍，理由同时写在 `backend/app/models/learning.py` 的模块 docstring 与 `MODULE_DEPENDENCIES.md` §5.4。

---

## 13. M5.6 世界演化三表（实现现状，实录为准）

M5.5 记录「谁学到了什么」；M5.6 记录「世界因此变了什么」。三表分工：

| 表 | 职责 | 谁的视角 |
|---|---|---|
| `evolution_runs` | 一次演化 = 一行：base/target 版本、幂等键、变更集与计划快照、状态机 | 执行器与运维 |
| `evolution_operations` | 逐操作流水：六类 operation × before/after 语义 diff | 审计与回滚 |
| `evolution_history` | 版本账本：每次 evolve / rollback 追加一行，**回滚不删历史** | 时间线与 compare |

`worlds` 表同时加一列 `current_evolution_version`（当前演化到第几版）。**它和 `current_blueprint_version` 是两个独立计数器**：前者记「重新生成整座城」，后者记「知识/学习变化驱动的增量演化」，各自前进，不可互相代用。

### 13.1 `evolution_runs`（16 列 / 2 索引 / 2 唯一 / 3 CHECK）

```
id / slug / owner / world_id / base_version / target_version / status /
idempotency_key / change_set / plan / checksum / error_code / error_message /
applied_at / created_at / updated_at
```

- `owner` 是 `String(64)`，`world_id` 是 `String(128)`，**两者都不是 FK**。理由与 `learning_progress` 一致：owner 在 header 模式是自由字符串、生产是 JWT sub；`world_id` 存 `worlds.slug`（稳定哈希业务标识），世界重建时 UUID 会变而 slug 不变，演化历史必须比世界对象活得久。
- `uq_evolution_run_owner_slug`：`(owner, slug)` 唯一，`slug` 形如 `evo-<hash12>`。
- `uq_evolution_run_idempotency`：`(owner, idempotency_key)` 唯一。**幂等键把 `base_version` 算进哈希**（`idempotency_key_for(owner, world_id, base_version, change_checksum)` → `idem-<hash>`）：同一变更在旧版本上重放不得复用新版本的结果，否则「过期请求被当成已完成」会静默跳过真正的演化。
- `ck_evolution_run_base_version`（≥ 0）/ `ck_evolution_run_target_version`（`target_version >= base_version`）/ `ck_evolution_run_status` 七值：`detected` / `planned` / `validated` / `running` / `applied` / `rolled_back` / `failed`。
- `change_set` / `plan` 是 JSONB 完整快照。**不把操作摊成列**：操作形状会随图谱 schema 演进而变（新增 entity_type、新增 operation），固化成列会让每次扩展都变成 migration；且这两列只在「展示 diff / 回滚 / 审计」时整体读，没有独立查询需求。
- `checksum` 是 `ChangeSet` 的语义校验和（`_canonical()` 递归规范化后 sha256），用于幂等与「同一次变更被重复检测」的识别。
- 两索引：`ix_evolution_run_owner_world`（按世界列最近运行）、`ix_evolution_run_owner_status`（按状态扫未完成）。

### 13.2 `evolution_operations`（15 列 / 2 索引 / 1 唯一 / 6 CHECK）

```
id / run_id / owner / world_id / seq / entity_type / entity_id / operation /
source / before / after / version / status / error_message / created_at
```

- `uq_evolution_operation_run_seq`：`(run_id, seq)` 唯一。`seq` 从 1 连续（`ck_evolution_operation_seq` 保证 ≥ 1，`EvolutionPlan` 的 validator 保证连续性）。
- `ck_evolution_operation_kind` 六值：`CREATE` / `UPDATE` / `DELETE` / `RELINK` / `REPOSITION` / `VISUAL_STATE_UPDATE`。
- `ck_evolution_operation_source` 两值：`knowledge` / `learning`。**这是「两类变化分离」在存储层的物理落点**：学习来源的操作只允许 `VISUAL_STATE_UPDATE`，建筑增删只能来自知识来源。答错题永远删不掉一栋楼——不是靠调用方自觉，是靠约束与检测器双向保证。
- `ck_evolution_operation_entity` 六值：`district` / `building` / `room` / `anchor` / `route` / `visual`。
- `ck_evolution_operation_status` 五值：`pending` / `applied` / `skipped` / `failed` / `rolled_back`；`ck_evolution_operation_version`（≥ 0）。
- `before` / `after` 是 JSONB 且**可空**：CREATE 没有 before、DELETE 没有 after。它们存的是语义 diff（只含会变语义的字段），不是整行快照——`_semantic_node()` / `_semantic_relation()` 显式剔除置信度、生成时间等运行期噪声，否则同一变更两次检测会算出不同 checksum。
- 两索引：`ix_evolution_operation_owner_world`（区间查询 `version > from AND version <= to`，`compare` 的支撑）、`ix_evolution_operation_run_entity`（按 run 查某实体历史）。
- 无分区无归档：长期高频演化会线性膨胀，当前靠这两个索引覆盖，属于已知边界。

### 13.3 `evolution_history`（12 列 / 1 索引 / 1 唯一 / 4 CHECK）

```
id / owner / world_id / previous_version / current_version / run_slug /
action / executed_operations / snapshot_digest / execution_status / reason /
created_at
```

- `uq_evolution_history_version`：**`(owner, world_id, current_version)` 唯一**，保证一个世界一个版本号只一行。
- `ck_evolution_history_previous_version`（≥ 0）/ `ck_evolution_history_current_version`（≥ 1）：版本从 0 起，第一条历史必须落在 1。
- `ck_evolution_history_action` 两值：`evolve` / `rollback`；`ck_evolution_history_status` 三值：`success` / `failed` / `rolled_back`。
- **回滚是追加不是删除**：`rollback(target)` 把 `current_evolution_version` 推到 `current + 1`，写一条 `action = "rollback"` 的新历史，原来的 `evolve` 记录原样保留。所以「回滚到 v2」这个动作本身变成 v4，历史可完整重放。
- `executed_operations` 是本版本实际执行的操作快照（JSONB），`snapshot_digest` 对应 `ChangeSet.checksum`——回滚时不必重算 diff，也不必依赖可能已被覆盖的上游快照。
- 索引 `ix_evolution_history_owner_world (owner, world_id, created_at)`：按世界拉时间线。
- `run_slug` 而不是 `run_id`：历史要能在 run 行被清理后仍然自解释。

### 13.4 索引与约束汇总（ORM 实测）

```
索引 5：ix_evolution_run_owner_world / ix_evolution_run_owner_status /
        ix_evolution_operation_owner_world / ix_evolution_operation_run_entity /
        ix_evolution_history_owner_world
唯一 4：uq_evolution_run_owner_slug / uq_evolution_run_idempotency /
        uq_evolution_operation_run_seq / uq_evolution_history_version
CHECK 13：ck_evolution_run_{base_version,target_version,status} /
          ck_evolution_operation_{entity,kind,source,status,seq,version} /
          ck_evolution_history_{previous_version,current_version,action,status}
主键 3：pk_evolution_runs / pk_evolution_operations / pk_evolution_history
worlds 加列：current_evolution_version + ck_world_evolution_version
```

> **约束必须双写**：`backend/app/models/world.py` 的 `__table_args__` 起初漏了 `ck_world_evolution_version`（迁移里建了、ORM 里没声明），这会让下一次 `alembic autogenerate` 反向生成一条 `drop_constraint`。已补齐并实测 `world` 三条 CHECK 齐备（`ck_world_evolution_version` / `ck_world_blueprint_version` / `ck_world_status`）。**注解：迁移里写了的约束，ORM 也必须声明，否则 autogenerate 会把它当成「多余约束」删掉。**

### 13.5 迁移链（第 9 支）

```
4e5b9c2fd496（9 基础）
→ 89e3d6a33d62（+3 获取）
→ 5e92ef3279b1（+6 图谱）
→ 851bc18ac3d9（+2 计划 + learning_sources 13 列大改）
→ 8f21c4d7ab90（+3 世界）
→ b7d3e9f24a15（+2 世界规划）
→ c4a91e2f7b08（+2 布局）
→ d9f2a71c3e60（+4 学习）
→ e7a3b91d2f04（+3 演化 + worlds.current_evolution_version）   ← 当前 head
```

`e7a3b91d2f04_add_world_evolution_3_tables.py`（196 行）的 `down_revision = "d9f2a71c3e60"`。实测 `upgrade head → downgrade -1 → upgrade head` 三步 **EXIT 全 0**，`alembic current` = `e7a3b91d2f04 (head)`，表数 **34**（+ `alembic_version` 实为 35）。

### 13.6 为什么演化流水不塞进 JSONB 或复用既有版本表

三个备选都不成立：

1. **全塞 `evolution_runs.change_set` 一个 JSONB** → 回滚要「按区间取操作」，JSONB 里取不出索引化的 `version > from AND version <= to`；且操作数一多整列膨胀，每次读详情都要拖整个流水。
2. **复用 `world_blueprints` 版本表** → 蓝图版本是「整城重新生成」的快照（整份 JSONB + checksum），每次演化都产一份完整蓝图会让存储按演化次数 × 城市规模膨胀；而且蓝图快照无法表达「只改了 3 栋楼的视觉态」。
3. **复用 `world_objects` 的 first/last/removed_in_version 三态** → 那三列只覆盖 blueprint 版本区间，是对象级的「存在区间」，无法记录 RELINK / REPOSITION / VISUAL_STATE_UPDATE 的语义前后值，也无法区分来源是知识还是学习。

所以新建三张表，各管一件事：run 管「这次做了什么」、operation 管「每个实体怎么变的」、history 管「世界到过哪些版本」。
