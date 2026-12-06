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

### 8.1 表清单（20）

| 来源 | 表 | 说明 |
|---|---|---|
| M3.1 | `users` / `cities` / `districts` / `buildings` | 世界只读数据 |
| M3.2 | `knowledge_nodes` / `building_knowledge` / `knowledge_relations` / `learning_records` | 知识 + 建筑映射 |
| M3.2 | `learning_sources` | 资料来源（M4.5 扩了 13 列，见 8.3） |
| M4.3 | `acquisition_jobs` / `source_chunks` / `knowledge_evidence` | 采集任务 / 分块 / 证据 |
| M4.4 | `graph_drafts` / `graph_versions` / `graph_nodes` / `graph_relations` / `graph_evidence_bindings` / `graph_conflicts` | 知识图谱草稿 / 版本 / 节点 / 关系 / 绑定 / 冲突 |
| M4.5 | `plan_drafts` / `plan_versions` | 知识计划草稿 / 版本快照 |

设计稿里的 `goals` / `jobs` / `job_stages` / `job_events` / `knowledge_graphs` / `learning_routes` / `route_phases` / `phase_nodes` / `worlds` / `space_objects` / `rooms` / `sessions` / `messages` / `artifacts` / `reviews` / `llm_calls` **尚未建表** —— 它们属于 M5 世界生成与学习闭环。实际实现用 `plan_drafts`（目标+计划）替代了 `goals`、用 `acquisition_jobs` 替代了 `jobs`，命名不同但职责对应。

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
851bc18ac3d9  + plan 2 tables, learning_sources 13 cols, acquisition_jobs.groundings   ← head
```

`851bc18ac3d9` 的 `downgrade()` 含一条**有损**语句 `DELETE FROM learning_sources WHERE knowledge_node_id IS NULL`（新 schema 允许不挂节点的来源，旧 schema 不允许；不删则 `SET NOT NULL` 整体失败）。回滚前应先导出这部分行。
