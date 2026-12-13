# NEBULA CITY · API 设计

> Base: `/api/v1` · Content-Type: `application/json; charset=utf-8`
> 认证：`Authorization: Bearer <jwt>`
> 错误体：RFC 7807 `{type,title,status,detail,trace_id}`
> 长任务：一律 `202 Accepted` + `{job_id}`，进度走 SSE

---

## 1. 接口总表

| # | Method | Path | 用途 | 返回 |
|---|---|---|---|---|
| 1 | POST | `/auth/register` | 注册 | 201 `{user, token}` |
| 2 | POST | `/auth/login` | 登录 | 200 `{user, token}` |
| 3 | POST | `/auth/refresh` | 刷新 | 200 `{token}` |
| 4 | GET | `/me` | 当前用户 + 设置 | 200 `User` |
| 5 | PATCH | `/me/settings` | 画质/主题 | 200 `User` |
| 6 | GET | `/goals` | 目标列表 | 200 `Goal[]` |
| 7 | POST | `/goals` | 创建目标（进入 gathering） | 201 `Goal` |
| 8 | GET | `/goals/{id}` | 目标详情（含 status） | 200 `Goal` |
| 9 | DELETE | `/goals/{id}` | 软删 | 204 |
| 10 | POST | `/goals/{id}/sources` | 添加资料（URL/文本/PDF/提纲） | 201 `Source` |
| 11 | GET | `/goals/{id}/sources` | 资料列表 + 抽取状态 | 200 `Source[]` |
| 12 | DELETE | `/sources/{id}` | 删除资料 | 204 |
| 13 | POST | `/goals/{id}/pipeline` | 启动 AI 流水线 | 202 `{job_id}` |
| 14 | GET | `/jobs/{id}` | 任务状态 + 各阶段 | 200 `Job` |
| 15 | GET | `/jobs/{id}/events` | **SSE** 事件流 | text/event-stream |
| 16 | POST | `/jobs/{id}/retry` | 阶段重试 `?stage=&force=` | 202 `{job_id}` |
| 17 | POST | `/jobs/{id}/cancel` | 取消 | 200 `Job` |
| 18 | GET | `/goals/{id}/graph` | 知识图（节点+边） | 200 `Graph` |
| 19 | PATCH | `/nodes/{id}` | 编辑节点（标题/摘要/难度/域） | 200 `Node` |
| 20 | DELETE | `/nodes/{id}` | 删除节点（连带边） | 204 |
| 21 | POST | `/graphs/{id}/nodes` | 手工加节点 | 201 `Node` |
| 22 | POST | `/graphs/{id}/edges` | 手工加边 | 201 `Edge` |
| 23 | DELETE | `/edges/{id}` | 删边 | 204 |
| 24 | GET | `/goals/{id}/route` | 学习路线 | 200 `Route` |
| 25 | PATCH | `/routes/{id}` | 调整阶段/排序 | 200 `Route` |
| 26 | POST | `/routes/{id}/confirm` | **确认路线（锁定）** | 200 `Route` |
| 27 | POST | `/goals/{id}/world` | 生成世界（layout+materialize） | 202 `{job_id, world_id}` |
| 28 | GET | `/worlds/{id}` | 世界元信息 | 200 `World` |
| 29 | GET | `/worlds/{id}/snapshot` | **渲染用全量快照** | 200 `WorldSnapshot` |
| 30 | POST | `/worlds/{id}/rebuild` | 重建（保留知识） | 202 `{job_id}` |
| 31 | GET | `/worlds/{id}/validate` | 知识↔空间一致性 diff | 200 `{missing,orphan,ok}` |
| 32 | GET | `/cities/{id}/districts` | 分区列表（地图用） | 200 `District[]` |
| 33 | GET | `/rooms/{id}` | 房间详情 + 记忆物 | 200 `Room` |
| 34 | POST | `/rooms/{id}/enter` | 进入房间（记 in_progress） | 200 `Room` |
| 35 | POST | `/sessions` | 开启学习会话 | 201 `Session` |
| 36 | POST | `/sessions/{id}/messages` | 提问（SSE 可选流式） | 200 `{message}` |
| 37 | POST | `/sessions/{id}/close` | 结束 + 生成摘要 | 200 `Session` |
| 38 | GET | `/train/queue` | 今日复习队列 | 200 `ReviewItem[]` |
| 39 | POST | `/reviews` | 提交评分 `{node_id, grade}` | 200 `Review` |
| 40 | GET | `/cities/{id}/progress` | 掌握度统计 | 200 `Progress` |

---

## 2. 核心 Schema（前后端共用契约，后端 Pydantic 为权威）

```ts
// ---- 目标 ----
type Goal = {
  id: string; title: string; intent: string | null;
  level: 'beginner'|'intermediate'|'advanced';
  status: 'draft'|'gathering'|'extracting'|'planning'|'confirmed'|'building'|'ready'|'failed';
  stats: { sources: number; nodes: number; phases: number } | null;
  world_id: string | null;
  created_at: string;
};

// ---- 任务 ----
type Job = {
  id: string; goal_id: string; type: 'pipeline'|'layout'|'rebuild';
  status: 'queued'|'running'|'succeeded'|'failed'|'canceled';
  current_stage: StageName | null;
  stages: { stage: StageName; status: 'pending'|'running'|'succeeded'|'failed'|'skipped';
            duration_ms: number | null; error: {code:string;message:string} | null }[];
  error: {code:string;message:string;stage:StageName} | null;
};
type StageName = 'acquire'|'extract'|'relate'|'plan'|'confirm'|'layout'|'materialize';

// ---- 知识 ----
type Node = {
  id: string; title: string;
  summary: string;              // ≤120 字
  domain: string;
  difficulty: 1|2|3|4|5;
  depth: number;
  importance: number;           // 0..1
  tags: string[];
  source_refs: { source_id: string; quote: string }[];
  unsourced: boolean;           // 派生：source_refs.length === 0
  content: {
    key_points: string[];
    pitfalls: string[];
    interview_line: string | null;
  } | null;
};
type Edge = { id: string; from_node: string; to_node: string;
              kind: 'prerequisite'|'contains'|'related'|'contrast'; weight: number };
type Graph = { graph_id: string; version: number; nodes: Node[]; edges: Edge[];
               stats: { node_count: number; edge_count: number; domains: string[]; truncated: boolean } };

// ---- 路线 ----
type Route = {
  id: string; locked: boolean; rationale: string | null;
  phases: { id: string; seq: number; title: string; goal: string;
            est_minutes: number;
            nodes: { node_id: string; seq: number; role: 'core'|'optional'|'review' }[] }[];
};

// ---- 世界快照（渲染唯一输入）----
type WorldSnapshot = {
  world: { id: string; version: number; seed: number; style: WorldStyle };
  cities: { id: string; name: string; anchor: [number,number,number];
            radius: number; palette: Palette }[];
  districts: { id: string; city_id: string; name: string; domain: string;
               centroid: [number,number,number]; footprint: number;
               kind: 'residential'|'lab'|'core'|'archive' }[];
  objects: SpaceObject[];
  /** 客户端据此构建 SceneDescriptor，不再请求其他接口 */
};
type SpaceObject = {
  id: string;
  city_id: string; district_id: string | null; node_id: string | null;
  kind: 'building'|'road'|'artifact'|'prop'|'landmark';
  archetype: string;                        // 'bld.lab' | 'prop.lamp' | ...
  transform: { pos:[number,number,number]; rot:[number,number,number]; scale:[number,number,number] };
  params: Record<string, number|string|boolean>;
  lod_group: string;
  state: 'locked'|'available'|'in_progress'|'mastered' | null;
  sort_key: number;
};

type WorldStyle = { fog: string; ambient: number; key_light: string; accent: string;
                    postfx: 'high'|'medium'|'low' };
type Palette = { base: string; emissive: string; accent: string };
```

---

## 3. 关键接口细节

### 3.1 POST `/goals` — 创建目标

```http
POST /api/v1/goals
{ "title": "我想系统掌握 AI Agent 工程", "level": "intermediate" }
→ 201
{ "id":"01JB...", "status":"draft", ... }
```
副作用：状态置 `gathering`，允许加 sources。仅 `draft|gathering` 可加资料；`extracting` 之后返回 409。

### 3.2 POST `/goals/{id}/sources`

```http
{ "kind":"url", "value":"https://example.com/agent-guide" }
{ "kind":"text", "value":"## 工具调用\n...", "title":"我的笔记" }
→ 201 { id, kind, origin, status:"ok", token_count: 3120 }
```
- URL：后端 15s 超时抓取，失败返回 `status:"unreachable"` 而非 4xx（用户看到卡片标红可删）
- 文本 > 200k token → `status:"too_long"` + 提示拆分
- PDF：multipart 走 `POST /goals/{id}/sources/upload`

### 3.3 POST `/goals/{id}/pipeline` — 启动 AI

```http
→ 202 { "job_id":"01JB...", "stages":["acquire","extract","relate","plan"] }
```
前置校验：`sources.count >= 1`，否则 422 `{detail:"至少需要一份资料"}`。
并发保护：同 goal 已有 `queued|running` job → 409 + 现有 job_id。

### 3.4 GET `/jobs/{id}/events` — SSE

```http
GET /api/v1/jobs/01JB.../events
Accept: text/event-stream
Last-Event-ID: 128     // 断线重连必带
```

事件格式：
```
id: 129
event: stage_progress
data: {"stage":"extract","pct":42,"message":"已抽取 9/20 个知识点"}

id: 130
event: stage_done
data: {"stage":"extract","duration_ms":18320,"summary":{"nodes":20,"edges":26}}

id: 131
event: job_done
data: {"job_id":"01JB...","next":"/plan/01JB..."}
```

事件类型枚举：`stage_start` `stage_progress` `stage_done` `stage_failed` `job_done` `job_failed` `job_resumed` `log`。

**重连语义**：`since = Last-Event-ID`，服务端 `SELECT * FROM job_events WHERE job_id=$1 AND id > $2 ORDER BY id` 补发后转实时订阅。心跳每 15s 发 `: ping` 注释行，防代理断连。

### 3.5 PATCH `/nodes/{id}` — 编辑节点

```http
{ "title":"Tool Calling", "difficulty": 3, "domain":"tool-use" }
→ 200 Node
```
约束：`summary` > 120 字 → 422。`domain` 改动会让世界标记 `stale`（需重建世界才生效）。返回体带 `"world_stale": true` 提醒前端显示「世界需重建」条。

### 3.6 POST `/routes/{id}/confirm`

```http
→ 200 { "id":"...", "locked": true, "next":"/worlds/new?goal=..." }
```
锁定后写 `locked_at`。此后节点编辑允许，但世界需要显式 rebuild。

### 3.7 POST `/goals/{id}/world`

```http
→ 202 { "job_id":"01JB...", "world_id":"01JC..." }
```
幂等：已有 `ready` 世界 → 409 + `{world_id}`，前端跳转。
`?force=true` 则新建 version。

### 3.8 GET `/worlds/{id}/snapshot`

```http
→ 200 WorldSnapshot      // 完整 JSON，20 节点约 40-80KB
```
缓存：`ETag` = `world.version`；`If-None-Match` 命中返回 304。
分片（二期）：`?lod=city|district`，一期全量足够。

### 3.9 POST `/rooms/{id}/enter`

```http
→ 200 { room, artifacts:[...], neighbors:[{node_id,title,state}] }
```
副作用：该 node 的 `space_objects.state` 若为 `available` → `in_progress`；建 `sessions` 记录。
若为 `locked` → 423 + `{missing_prereqs:[{id,title}]}`，前端显示锁定理由。

### 3.10 POST `/sessions/{id}/messages`

```http
{ "content":"为什么 tool_call_id 要回传？", "stream": false }
→ 200 { "message": { id, role:"assistant", content:"..." } }
```
一期非流式（保持简单），`stream:true` 预留（返回 `text/event-stream`，二期实现）。

### 3.11 POST `/reviews`

```http
{ "node_id":"01JD...", "grade": 4 }     // 0-5
→ 200 { "next_due_at":"2026-12-04T...", "interval_days": 3, "ease": 2.6, "repetitions":2 }
```
SM-2 实现在 `review_service`，返回下次到期，前端即时更新建筑状态（`mastered` 判定：`repetitions >= 2`）。

### 3.12 GET `/train/queue`

```http
→ 200 { "due": [ {node_id,title,due_at,overdue_days} ],
        "learned": 12, "due_count": 5, "streak_days": 3 }
```

---

## 4. 前端调用契约

```ts
// core/api/client.ts
export const api = {
  goals: {
    list: () => GET<Goal[]>('/goals'),
    create: (b: CreateGoal) => POST<Goal>('/goals', b),
    pipeline: (id: string) => POST<{job_id:string}>(`/goals/${id}/pipeline`),
  },
  jobs: {
    get: (id: string) => GET<Job>(`/jobs/${id}`),
    subscribe: (id: string, onEvent: (e: JobEvent) => void, since?: number) => EventSource(...),
  },
  worlds: { snapshot: (id: string) => GET<WorldSnapshot>(`/worlds/${id}/snapshot`) },
};
```

**唯一 SSE 封装**：`features/sse/useJobStream(jobId)` 返回 `{status, stages, logs, done}`，内部处理重连与去重。页面不直接用 EventSource。

---

## 5. 限流与配额

| 接口 | 限制 |
|---|---|
| `/auth/*` | 10/min per IP |
| `/goals/{id}/pipeline` | 3/hour per user |
| `/sessions/*/messages` | 30/min per user |
| 全局 | 120/min per user |

超限 429 + `Retry-After`。

---

## 6. OpenAPI 生成链

```
backend: FastAPI app.openapi() → packages/contracts/openapi.json
        → openapi-typescript → packages/contracts/src/types.ts
        → frontend import type { Goal } from '@contracts'
```
`make contracts` 校验：若 `openapi.json` 有 diff 但未重新生成 TS，CI 失败。zod 校验器由类型手写（少量，只校验外部输入）。

---

## 7. 版本与兼容

- URL 版本 `/api/v1`；破坏性变更升 v2，一期不涉及。
- 新增字段只增不删；前端对未知字段宽容（不 `strict()` 外部响应）。
- `WorldSnapshot` 增加可选字段视为兼容；结构性变更需 `version` 提升并同步前端 `SCHEMA_VERSION`。

---

## 8. 实现现状（M4.5 · 2026-12-06 实测）

> 1–7 节是设计稿。M4.5 结束时实际实现 **39 个端点**（9 个世界只读 + 30 个 AI 能力）。M5.1 追加 **8 个世界生成端点**（§9）→ 47；M5.2 追加 **9 个世界规划端点**（§10）→ 56。设计稿里的 `goals` / `pipeline` / `rooms` / `sessions` / `reviews` 仍未实现。

### 8.1 端点清单（`/api/v1`）

| 组 | 数量 | 路径 |
|---|---|---|
| 世界数据 | 9 | `GET /cities`、`/cities/{id}`、`/cities/{id}/districts`、`/districts/{id}`、`/buildings`、`/buildings/{id}`、`/knowledge`、`/knowledge/{id}`、`/health` |
| AI 基础设施 | 3 | `POST /ai/playground`、`GET /ai/config`、`GET /ai/models` |
| 知识计划（M4.2） | 8 | `POST /knowledge-plans/generate`、`GET /knowledge-plans`、`GET/PATCH/POST .../{id}`（detail / edit / confirm / reject）、`GET .../{id}/versions` |
| 知识获取（M4.3） | 10 | `POST/GET /acquisition-jobs`、`GET .../{id}`、`POST .../{id}/start|retry|cancel`、`GET .../sources|chunks|evidence|grounding` |
| 知识图谱（M4.4） | 9 | `POST /knowledge-graphs/build`、`GET /drafts/{id}`、`.../changes`、`.../conflicts`、`POST .../validate`、`PATCH .../{id}`、`POST .../commit`、`GET /{graph}/versions`、`.../{version}` |

### 8.2 归属与认证（M4.5 新增）

| Header | 用途 |
|---|---|
| `Authorization: Bearer <jwt>` | JWT 模式下的唯一身份来源（HS256，验签通过才认） |
| `X-Plan-Owner: <name>` | 开发模式（`AUTH_MODE=header`）下的身份来源；**生产启用即启动报错** |

取值规则：`[A-Za-z0-9_-]{1,64}`，非法降级为 `anonymous`。三个模块（Plan / Acquisition / Graph）共用同一套解析，行为完全一致。

**越权响应是 404 不是 403**：跨 owner 读别人的草稿 / 任务 / 图谱一律 `404`，不泄露「这个 ID 存在但不属于你」。

### 8.3 commit 的两处行为收紧（M4.5）

1. **证据绑不上不再静默跳过**。必要证据（`isRequired` 默认 `true`）任何一项校验失败 → `422`，`payload.issues[].code == "EVIDENCE_BINDING"`，`reason` 前缀是 `REF:` / `EXISTS:` / `PERSIST:` / `OWNER:` / `JOB:` / `CHUNK:` 之一，指明失败阶段。
2. **`GraphVersionDetail` 新增 `bindingReport`**：

```json
{
  "validated": true, "total": 1, "bound": 1, "skippedOptional": 0,
  "missingRequired": 0, "complete": true,
  "items": [{ "evidenceId": "evd-00000001", "nodeRef": "node-async",
              "required": true, "status": "bound", "reason": "" }]
}
```

`complete=false` 表示有**可选**证据没绑上（显式标 `isRequired: false` 的那些），不是静默丢数据。

---

## 9. 实现现状追加：M5.1 世界生成 8 端点（2026-12-06 实测）

> 追加在 §8 之后。`/api/v1` 总路由 **47**（§8 的 39 + 本节 8）。全部 `prefix="/worlds"`，`tags=["world"]`。

### 9.1 端点清单

| 方法 | 路径 | 作用 | 关键语义 |
|---|---|---|---|
| `POST` | `/worlds` | 从图谱版本生成蓝图 | 同 `(owner, graphId, configSignature)` → 同 `worldId`；重复调用版本号 +1、checksum 不变；`reusedWorld` 标记是否复用已有世界 |
| `GET` | `/worlds` | 我的世界列表 | 按 `updated_at` 倒序 |
| `GET` | `/worlds/{id}` | 世界详情 + 当前蓝图摘要 | 跨 owner 与不存在同为 `404` |
| `GET` | `/worlds/{id}/blueprints` | 历史蓝图列表 | 只给摘要，不给整份蓝图 |
| `GET` | `/worlds/{id}/blueprints/{version}` | 某一版完整蓝图 | `version` 省略/`0` 取最新 |
| `GET` | `/worlds/{id}/objects` | 空间对象投影（按行） | `stableId` 升序；含 `removedInVersion` 供前端区分「已消失但保留」 |
| `GET` | `/worlds/{id}/verify` | 三项自检 | `checksumMatch` / 连接两端都在对象索引里 / 建筑所属城区在本蓝图内 |
| `POST` | `/worlds/{id}/sync` | 检查图谱是否已更新 | 只标 `stale`，**不自动重建** |

### 9.2 生成请求

```json
{
  "graphId": "graph-demo",
  "graphVersion": 1,
  "worldId": "",
  "config": {
    "layoutStrategy": "slot_ring",
    "stylePreset": "nebula-noir",
    "seed": 1337,
    "districts": { "maxDistricts": 8, "minBuildingsPerDistrict": 1 },
    "buildings": {
      "maxBuildingsPerDistrict": 12,
      "maxRoomsPerBuilding": 16,
      "groupByDomain": true,
      "promoteHubs": true,
      "hubDegreeThreshold": 3
    },
    "geometry": { "platformRadius": 300, "coordinateQuantum": 0.5 },
    "includeAnchors": true,
    "propagateEvidenceStatus": true
  },
  "rebuildDistricts": [],
  "reuseStableIds": true
}
```

`graphVersion: 0` 表示取该图谱最新已提交版本；图谱一个版本都没有时返回 `404`，消息 `graph {id} has no committed version; commit a graph draft first`。

`config` 省略时用默认值。`layoutStrategy` 目前只有 `slot_ring` 实现，`grid` / `voronoi` / `manual` 是枚举占位（未实现，选了会 422 —— 见 M5.1-DESIGN §15 L3）。

### 9.3 生成响应（真实样本，`_m51probe.py` 实测）

```json
{
  "world": {
    "worldId": "world-42eba485d736",
    "graphId": "graph-demo",
    "name": "graph-demo world",
    "status": "active",
    "currentBlueprintVersion": 1,
    "latestGraphVersionNo": 1
  },
  "blueprint": {
    "worldId": "world-42eba485d736",
    "blueprintVersion": 1,
    "graphVersion": 1,
    "schemaVersion": "m5.1.0",
    "status": "ready",
    "checksum": "4078cb85e82527e3…",
    "districtCount": 2, "buildingCount": 3, "roomCount": 1,
    "anchorCount": 1, "connectionCount": 4
  },
  "diff": {
    "added": [], "removed": [], "kept": 7,
    "moved": [], "reshaped": [],
    "stableIdReuseRate": 1.0,
    "objects": 7, "graphNodeBindings": 4
  },
  "reusedWorld": true
}
```

第二次同配置调用实测：`blueprintVersion` 2、`checksum` 相同、`diff.kept` 7、`stableIdReuseRate` 1.0、`added`/`removed` 皆空。

### 9.4 `verify` 响应

```json
{
  "worldId": "world-42eba485d736",
  "blueprintVersion": 1,
  "graphVersion": 1,
  "valid": true,
  "checksumMatch": true,
  "issues": [],
  "counts": { "districts": 2, "buildings": 3, "rooms": 1, "anchors": 1, "connections": 4 }
}
```

`issues` 非空的情形：蓝图被外部改过（checksum 不符）、连接端点指向不存在的对象、建筑 `districtId` 不在本蓝图内。三种都会让 `valid=false`，但**不抛异常** —— 校验端点要能报告坏数据，而不是自己也挂掉。

### 9.5 `sync` 响应

```json
{ "stale": true, "worldVersion": 1, "latestGraphVersion": 2, "marked": 1 }
```

`marked` 是本轮被标 `stale` 的蓝图行数。**只有 `status='ready'` 的行会被标记**，`worlds.current_blueprint_version` 不动 —— 用户当前的视图不因为后台图谱更新而跳变。重建必须显式再调 `POST /worlds`。

### 9.6 错误映射

| 异常 | 状态码 | `payload` 形态 |
|---|---|---|
| `WorldNotFoundError` | 404 | `{code, message}` |
| `WorldOwnershipError` | 403 | `{code, message}` |
| `WorldStateError` | 409 | `{code, message, **details}` |
| `WorldVersionConflictError` | 409 | `{code, message}` |
| `WorldValidationError` | 422 | `{code, message, issues: [...]}` |
| 其它 | 500 | `{code: 500, message: "world generation failed"}`（不泄露内部消息） |
| 图谱不存在 | 404 | 由 `GraphNotFoundError` 原样透出 `{code: 404, message: "..."}` |


---

## 10. M5.2 世界规划端点（实现现状，实测为准）

前缀 `/api/v1/world-planning`，共 **9 条**；`/api/v1` 总路由 47 → **56**。全部强制 owner 隔离，越权与不存在统一 404（错误信息不区分两者，避免探测）。

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/drafts` | 生成规划草稿（九步编排，async） |
| GET | `/drafts` | 列出当前 owner 的草稿 |
| GET | `/drafts/{draft_id}` | 详情（content / validation / metadata / changes） |
| GET | `/drafts/{draft_id}/status` | 状态 + 进度 + 下一步动作 |
| GET | `/drafts/{draft_id}/versions` | 规划版本快照列表 |
| PATCH | `/drafts/{draft_id}` | 局部修改（带 `expectedRevision` 乐观锁） |
| POST | `/drafts/{draft_id}/validate` | 重新校验，返回 `ValidationReport` |
| POST | `/drafts/{draft_id}/confirm` | 校验 + 生成蓝图 + 确认 |
| POST | `/drafts/{draft_id}/reject` | 拒绝（终态） |

### 10.1 生成请求

```json
{
  "graphId": "graph-demo",
  "graphVersion": 1,
  "useAi": false,
  "generationConfig": {"layoutStrategy": "slot_ring", "seed": 1337},
  "preferences": {"clusterGranularity": "balanced", "districtCountHint": 2}
}
```

`useAi=false` 走全规则路径，metadata 写 `aiParticipated=false`、`fallbackReason="ai_disabled"`；`useAi=true` 时三阶段 AI 建议任一失败即降级为规则，不阻断整体规划。

### 10.2 确认响应

确认成功返回 `ConfirmPlanningResponse{draft, blueprint, blueprintVersion, alreadyConfirmed}`。`blueprint` 就是 M5.1 契约的 `WorldBlueprint`（`schemaVersion="m5.1.0"`），M5.3 无需知道它是否经过规划。已 confirmed 再调用 → `alreadyConfirmed=true`、`blueprint=null`，不产第二版。

### 10.3 错误映射

`PlanningError` 自带 `status_code` 与 `code`；覆盖 graph 404 / version 404 / graph empty 422 / provider 503 / timeout 504 / AI 输出 502 / coverage 422 / duplicate 422 / relation 422 / validation 422 / 保存 500 / 越权 403 / 状态冲突 409 / 并发冲突 409；兜底 500 `world planning failed`（不泄露内部消息）。422 附 `issues`，coverage/duplicate/relation 分别附 `missing` / `duplicates` / `relations`。

### 10.4 用户隔离

`deps_world_planning.get_planning_owner()` 用统一的 `resolve_identity(_provider(), authorization, x_plan_owner).owner`；Store 的每个查询都把 owner 放进 WHERE，越权在数据访问层即被挡住。

---

## 11. M5.3 空间布局端点（实现现状，实录为准）

M5.2 结束时 56 个端点；M5.3 追加 9 个 → **合计 65**。

前缀 `/api/v1/layouts`，全部要求归属 Header（`X-Plan-Owner` 或 `Authorization`），跨 owner 一律 404（不是 403）。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/layouts` | 从 M5.2 草稿生成；同指纹复用返 `stored=false` |
| GET | `/layouts` | 当前 owner 列表（新→旧），`limit`/`offset` |
| GET | `/layouts/{id}` | 详情：`summary` + `layout` + `validation` + `diff` |
| GET | `/layouts/{id}/quality` | 八项质量指标（`collision_rate`/`district_balance`/`building_spacing`/`accessibility`/`road_length`/`isolated_buildings`/`space_occupancy`/`boundary_violations`） |
| GET | `/layouts/{id}/verify` | checksum 复算 + 校验报告（`valid`/`checksumMatch`/`issues`/`counts`） |
| GET | `/layouts/{id}/status` | 是否 stale（图谱版本前进）+ `nextActions` |
| GET | `/layouts/{id}/versions` | 版本列表（`version`/`checksum`/`reason`/`inputFingerprint`） |
| POST | `/layouts/{id}/regenerate` | 强制重生成，版本 +1 |
| PATCH | `/layouts/{id}` | 换配置局部更新（稳定 ID 让未变对象保位） |

### 生成请求

```json
{
  "draftId": "wp-1a2b3c4d5e6f",
  "worldId": "",
  "config": { "seed": 1337, "districtPattern": "core_ring" },
  "previousLayoutId": "",
  "idempotencyKey": "",
  "regenerate": false
}
```

`draftId` 必须是 M5.2 的 `wp-` 前缀草稿；`config` 缺省用 `AlgorithmConfig()` 默认值。

### 生成响应（`data` 部分，字段为真实结构摘要）

```json
{
  "layout": {
    "layoutId": "lay-9f2c1d7a4b31",
    "worldId": "world-m53",
    "graphId": "graph-m53",
    "graphVersion": 1,
    "layoutVersion": 1,
    "algorithmVersion": "m5.3.v1",
    "checksum": "a7a30049002448af3e550763019fb91e...",
    "status": "ready",
    "districtCount": 2, "buildingCount": 3,
    "routeCount": 1, "collisionCount": 0
  },
  "detail": { "summary": {...}, "layout": {...}, "validation": {...}, "diff": {...} },
  "reused": false,
  "stored": true
}
```

**`layoutId` 是 store 的 slug（`lay-` + hash(owner‖draftId‖config)），不是 `detail.layout.layoutId`（几何哈希）**。前端一律用 `detail.summary.layoutId` 做后续 GET。

### verify 响应

```json
{ "layoutId": "lay-9f2c1d7a4b31", "valid": true, "checksumMatch": true,
  "issues": [], "counts": { "districts": 2, "buildings": 3, "routes": 1, "versions": 1 } }
```

### status 响应

```json
{ "layoutId": "lay-9f2c1d7a4b31", "status": "ready", "layoutVersion": 1,
  "latestVersion": 1, "stale": false, "graphVersion": 1,
  "latestGraphVersion": 1, "nextActions": [] }
```

### 错误映射

| 异常 | HTTP | `errorCode` |
|---|---|---|
| `LayoutNotFoundError` | 404 | `layout_not_found` |
| `LayoutOwnershipError` | 403 | `layout_ownership_violation` |
| `LayoutStateError` | 409 | `layout_invalid_state` |
| `LayoutVersionConflictError` | 409 | `layout_version_conflict` |
| `LayoutValidationError` | 422 | `layout_validation_failed`（带 `issues`） |
| 上游 `PlanningError` | 404 / 422 等 | 原样翻译（**否则草稿不存在会变 500**） |
| 其他 | 500 | `layout generation failed` |

---

## 12. M5.4 前端消费（后端零新增）

M5.4 是纯前端阶段：**端点总数不变（仍 65）**，无新路由、无新表、无新迁移。前端只新增三个消费函数，`apps/web/src/api/layouts.ts`（47 行）：

| 函数 | 调用 | 用途 |
|---|---|---|
| `getLayout(layoutId, options?)` | `GET /api/v1/layouts/{layoutId}` | 装配入口，取 `detail.layout` |
| `listLayouts(options?)` | `GET /api/v1/layouts?limit&offset` | 布局列表 |
| `getLayoutValidation(layoutId, options?)` | `GET /api/v1/layouts/{layoutId}/verify` | 校验报告（`validationIssues` 计数） |

三个函数都走既有 `api/client.ts`（统一错误解析、超时、去重），`options` 透传 `signal`。

### 12.1 前端消费的两个硬约束（M5.3 交接）

1. **对外 `layoutId` 用 `detail.summary.layoutId`**（store slug），不是 `detail.layout.layoutId`（几何哈希）。`useAssembledScene` 里显式做了这一步：
   ```ts
   setLayout({ ...detail.layout, layoutId: detail.summary.layoutId });
   ```
   不换会在 `assembleScene` 的 `SceneVersion.layoutId` 里带进几何哈希，后续用这个值再 GET 必然 404。
2. **`detail.layout` 只读**。装配层不修改 `SpatialLayoutResult`，所有派生态（`transform` / `renderParams` / `accent`）都写进新建的 `SceneObject`。

### 12.2 契约前置检查（不符明确失败，不猜）

```ts
isCompatibleLayout(layout)                      // 只比主版本 'm5.3.x'，不要求次版本相同
hasUsableCoordinateContract(layout.coordinate)  // axisUp === 'y' && groundPlane === 'xz'
```

任一不过 → `status='error'` + 明确 message → `App` 自动回退静态城市。**不尝试修补坐标轴**：XZ/Y-up 是 `BuildingInstance` 与 `CameraRig` 的硬假设，改了也画不对。

---

## 13. M5.5 学习闭环 12 端点（实现现状，实录为准）

M5.5 新增 12 条端点，总数 65 → **82**。全部挂在 `/api/v1/learning`，全部要求 owner（`X-Plan-Owner` 头或 JWT sub），**不存在跨 owner 读写**。

### 13.1 端点总表

| 方法 | 路径 | 请求 | 响应 `data` |
|---|---|---|---|
| GET | `/learning/space` | `?layoutId=` 必填 | `SpaceMapResponse`：`layoutId` / `worldId` / `schemaVersion` / `units[]` / `progress{}` / `stats` |
| GET | `/learning/dashboard` | `?layoutId=` 必填 | `DashboardResponse`：`stats` / `weakNodes[]` / `dueNodes[]` / `recentMastered[]` |
| GET | `/learning/progress` | `?dueOnly&limit(1..500)&offset` | `ProgressListResponse`：`items[]` / `total` / `dueOnly` |
| GET | `/learning/progress/{node_ref}` | 路径参数 | `ProgressDTO`；**未学过返回零值快照，不返 404** |
| GET | `/learning/cues/{node_ref}` | 路径参数 | `CueDTO` 或 `null` |
| POST | `/learning/cues/{node_ref}` | `GenerateCueRequest{regenerate,hint}`（可空） | `GenerateCueResponse{cue,generated,aiParticipated,fallbackReason}` |
| PATCH | `/learning/cues/{node_ref}` | `UpdateCueRequest`（六字段全 optional） | `CueDTO` |
| GET | `/learning/questions/{node_ref}` | `?includeAnswer=false` | `QuestionListResponse`；`includeAnswer=false` 时清空 `referenceAnswer` 与 `correctOption` |
| POST | `/learning/questions/{node_ref}` | `?layoutId=` + `GenerateQuestionsRequest{questionTypes,perType(1..3),regenerate,difficulty(1..5)}` | `GenerateQuestionsResponse{nodeRef,items,generated,aiParticipated,fallbackReason}` |
| POST | `/learning/attempts` | `?layoutId=` + `SubmitAttemptRequest{attemptId,nodeRef,questionId,answer,durationMs,confidence}` | `AttemptResultDTO`（含 `score`/`passed`/`verdicts[]`/`feedback`/`masteryBefore`/`masteryAfter`/`progress`/`review`/`replayed`） |
| GET | `/learning/attempts` | `?nodeRef&limit(1..200)` | `AttemptListResponse` |
| GET | `/learning/review-queue` | `?layoutId&limit(1..100)` | `ReviewQueueResponse{items,total,generatedAt}`，按 `priority` 降序 |

### 13.2 错误码映射（`endpoints/learning.py::_translate`）

学习层异常统一翻成 `{"detail": {"code": <http>, "message": ..., "errorCode": <CODE>}}`：

| 异常 | HTTP | `errorCode` |
|---|---|---|
| `LearningNotFoundError` | 404 | `LEARNING_NOT_FOUND` |
| `LearningOwnershipError` | 403 | `LEARNING_FORBIDDEN` |
| `LearningStateError` | 409 | `LEARNING_INVALID_STATE` |
| `LearningValidationError` | 422 | `LEARNING_INVALID_INPUT`（附 `issues[]`） |
| `LearningGradingError` | 502 | `LEARNING_GRADING_FAILED`（retryable） |
| `LearningPersistenceError` | 500 | `LEARNING_PERSISTENCE_FAILED`（retryable） |
| `LearningSourceError` | 424 | `LEARNING_SOURCE_UNAVAILABLE` |

`_translate` 还兼收 `LayoutError` 与 `PlanningError` 两族（学习层要读 M5.3 布局与 M5.2 草稿），所以 `layoutId` 不存在时返回的是 `layout_not_found` 而不是 `learning_*` —— 错误源头如实上报，不二次包装。

### 13.3 三个契约要点

1. **`GET /progress/{node_ref}` 不返 404**。没学过是一个合法状态（`not-started` + 全零），不是「资源不存在」。前端因此不需要为「首次进入知识点」写特例。
2. **`PATCH /cues/{node_ref}` 是 PATCH 语义**：`body.model_dump(exclude_unset=True)`，只改传了的字段，`revision` 单调 +1、`source` 变 `user`。前端 `CuePanel.save()` 只提交真正改过的字段，避免无改动也抬 revision。
3. **`POST /attempts` 的幂等键是请求体里的 `attemptId`**，不是 URL。命中已有记录时原样重放（`replayed=true`），`attemptCount` 与 `learningDurationMs` 都不变，**不调模型、不改掌握度**。

### 13.4 前端消费（`apps/web/src/api/learning.ts`）

```ts
getLearningSpace(layoutId, options?)          // GET  /learning/space
getLearningDashboard(layoutId, options?)      // GET  /learning/dashboard
listProgress({dueOnly,limit,offset}, options?)// GET  /learning/progress
getProgress(nodeRef, options?)                // GET  /learning/progress/{node}
getCue(nodeRef, options?)                     // GET  /learning/cues/{node}
generateCue(nodeRef, body, options?)          // POST /learning/cues/{node}
updateCue(nodeRef, body, options?)            // PATCH /learning/cues/{node}
listQuestions(nodeRef, {includeAnswer}, ...)  // GET  /learning/questions/{node}
generateQuestions(nodeRef, body, layoutId?)   // POST /learning/questions/{node}
submitAttempt(body, layoutId?, options?)      // POST /learning/attempts
listAttempts({nodeRef,limit}, options?)       // GET  /learning/attempts
getReviewQueue({layoutId,limit}, options?)    // GET  /learning/review-queue
```

写操作走 `api/client.ts` 的 `apiWrite`（M5.5 新增），读操作走既有 `apiGet`；写成功后按路径前缀失效缓存，避免面板读到交卷前的旧掌握度。

### 13.5 为什么学习端点不复用 `/world` 聚合

`/world` 是「一次拿齐建筑+知识+关系」的首屏优化。学习端点要的是**按需、按节点、可写**：面板打开哪个节点才取哪个节点的线索与题目，交卷要写三张表。塞进 `/world` 会让首屏背上学习状态查询，也让写操作落在一个名为「世界快照」的只读语义里。

---

## 14. M5.6 世界演化 11 端点（实现现状，实录为准）

M5.6 新增 11 条端点，实测总数 77 → **88**（`/api/v1` 前缀计数；`app.routes` 总 93 含 5 条内建 OpenAPI/文档路由）。全部挂在 `/api/v1/evolution`。

> **口径修正**：M5.5 §13 写「65 → 82」是累加口径。2026-12-12 实测 `len([r for r in app.routes if r.path.startswith('/api/v1')])` 在 M5.6 前为 **77**，之后为 **88**。两个口径差 5，来自历史上按「新增数相加」统计时重复计入与漏计。此后一律以实测为准。

### 14.1 端点总表

| 方法 | 路径 | 请求 | 响应 `data` |
|---|---|---|---|
| GET | `/evolution/runs` | `?worldId&limit(1..100)` | `EvolutionRunListResponse{items,total}`，`updatedAt` 倒序 |
| GET | `/evolution/runs/{run_slug}` | 路径参数 | `EvolutionRunDetail`：run 摘要 + `operations[]` + `requestedOperationCount` |
| GET | `/evolution/history` | `?worldId&limit(1..200)` | `EvolutionHistoryResponse{worldId,items,total}`，版本倒序 |
| GET | `/evolution/compare` | `?worldId&from&to` | `EvolutionCompareResponse{worldId,fromVersion,toVersion,items[],total}` |
| GET | `/evolution/version` | `?worldId` | `EvolutionVersionResponse{worldId,version,owner}` |
| POST | `/evolution/detect/knowledge` | `KnowledgeDetectionRequest` | `ChangeSet{changeId,source,changes[],checksum,detectorVersion,...}` |
| POST | `/evolution/detect/learning` | `LearningDetectionRequest` | `ChangeSet`（`source="learning"`，全部 `VISUAL_STATE_UPDATE`） |
| POST | `/evolution/prepare` | `PrepareEvolutionRequest{owner,changeSet,targetVersion?}` | `EvolutionRunDetail`（`status="detected"`） |
| POST | `/evolution/execute` | `ExecuteEvolutionRequest{runSlug,baseVersion}` | `ExecuteEvolutionResponse{run,replayed,appliedOperations,targetVersion}` |
| POST | `/evolution/rollback` | `RollbackRequest{worldId,targetVersion,reason?}` | `RollbackResponse{runSlug,targetVersion,fromVersion,appliedOperations,replayed}` |
| POST | `/evolution/visual-state` | `VisualStateRequest{worldId,traceIndex,progress[]}` | `VisualStateResponse{owner,worldId,version,items[],schemaVersion}` |

### 14.2 认证闸门（与其他模块的关键差异）

两类依赖分开：

| 端点类别 | 依赖 | 行为 |
|---|---|---|
| 5 个 GET | `EvolutionOwnerDep` | 只解析 owner（header 或 JWT），**不要求 `authenticated`** |
| 6 个 POST | `EvolutionWriterDep` | 生产环境 `identity.authenticated == False` → **403 `EVOLUTION_AUTH_REQUIRED`**；开发环境允许 header 自称 |

> **为什么 `detect/learning` 与 `visual-state` 也算写端点**：这两个端点不落库，但要读用户私有学习状态并回投影结果。若只认「是否写库」，匿名请求带 `X-Plan-Owner: 别人` 就能探测他人掌握度。判据是「是否处理私有数据」，不是「是否写库」。
>
> **`body.owner` 不是身份**：`prepare` 的请求体带 `owner`，但服务端用的是认证身份的 owner。两者不一致直接 403 `EVOLUTION_FORBIDDEN`。请求体的 `owner` 只作为「你以为你是谁」的来源校验，绝不据此落库。

### 14.3 错误码映射（`endpoints/evolution.py::_translate`）

| 异常 | HTTP | `errorCode` | retryable |
|---|---|---|---|
| `EvolutionNotFoundError` | 404 | `EVOLUTION_NOT_FOUND` | 否 |
| `EvolutionVersionConflictError` | 409 | `EVOLUTION_VERSION_CONFLICT` | **是** |
| `EvolutionStateError` | 409 | `EVOLUTION_INVALID_STATE` | 否 |
| `EvolutionValidationError` | 422 | `EVOLUTION_INVALID_PLAN`（附 `issues[]`） | 否 |
| `EvolutionSourceError` | 424 | `EVOLUTION_SOURCE_UNAVAILABLE` | 否 |
| `EvolutionPersistenceError` | 500 | `EVOLUTION_PERSISTENCE_FAILED` | **是** |

`_translate` **只认 `EvolutionError` 一族**，不兼收 `LayoutError` / `LearningError` / `PlanningError`。原因：演化端点的输入是调用方已经组装好的 `ChangeSet`，它不直接读布局库或草稿库；真出现上游错误说明调用方拿错了上游，应让错误如实冒泡成 500 而不是被演化层包装成 424。

### 14.4 四个契约要点

1. **`execute` 的 `baseVersion` 必须等于运行记录的 `baseVersion`**。不一致直接 409，不做「自动校正」。这是防过期覆盖的第一道闸；第二道是事务内 `current_evolution_version = base_version` 的 CAS。
2. **`execute` 幂等短路在版本推进之前**。`status == "applied"` 时原样返回 `replayed=true`，`targetVersion` 与 `operations` 都不变 —— 网络重试不会把「第 3 次演化」变成「第 5 次演化」。
3. **`rollback` 的 `targetVersion` 必须满足 `0 <= target < current`**。等于 current 是「回滚到当前」，无意义，422；大于 current 是「前进」，走 `execute` 不走 `rollback`。
4. **`compare` 只比操作流水，不做净变化聚合**。同一实体在区间内 CREATE 后 DELETE 会出两条 item。要「最终态差异」需重放全部操作或拿两个版本的快照对比 —— 这是刻意的最小实现，不是漏做。

### 14.5 前端消费（`apps/web/src/api/evolution.ts`）

```ts
listEvolutionRuns(worldId, options?)              // GET  /evolution/runs
getEvolutionRun(runSlug, options?)                // GET  /evolution/runs/{slug}
listEvolutionHistory(worldId, options?)           // GET  /evolution/history
compareEvolutionVersions(worldId, from, to, opts?)// GET  /evolution/compare
getEvolutionVersion(worldId, options?)            // GET  /evolution/version
detectKnowledgeChanges(body, options?)            // POST /evolution/detect/knowledge
detectLearningChanges(body, options?)             // POST /evolution/detect/learning
prepareEvolution(body, options?)                  // POST /evolution/prepare
executeEvolution(body, options?)                  // POST /evolution/execute
rollbackEvolution(body, options?)                 // POST /evolution/rollback
fetchVisualStates(body, options?)                 // POST /evolution/visual-state
```

11 个函数全部走 `apiWrite`（含 5 个 GET 用 `apiGet`）。`api/client.ts` 的失效前缀从 `LEARNING_CACHE_PREFIXES` 扩为 `WRITE_CACHE_PREFIXES = ['/api/v1/learning', '/api/v1/evolution']` —— 演化写成功后，学习面板与演化面板的缓存一起失效，因为视觉态与掌握度互相投影。

### 14.6 为什么演化不并进 `/world` 或 `/layouts`

三个理由，都是语义层面的：

1. **时间尺度不同**。`/world` 是「一次拿齐当前世界」，`/layouts` 是「一次算出一版布局」。演化是**跨版本的事务**：它有 `baseVersion`、有 `targetVersion`、有失败与回滚。塞进只读语义会让「读世界」变成「可能推进版本」。
2. **写端点的认证要求不同**。`/layouts` 与 `/world` 现有的 GET 只要求 owner；演化写端点要求 `authenticated=true`。合并会让整个聚合端点被迫升级认证，破坏既有调用方。
3. **审计需求不同**。演化必须留下「谁在什么版本上做了什么操作」的不可变记录（`evolution_history` + `evolution_operations`）。`/world` 的响应里没有、也不该有操作流水。
