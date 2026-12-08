# ARCHITECTURE — 分层、调用关系与业务流程入口

> **职责唯一**：只记分层边界、关键调用链、编排流程与决策原因。数据结构去 `DATA_MODEL.md`，依赖矩阵去 `MODULE_DEPENDENCIES.md`，细节去 `docs/01-architecture.md`。
> 不复制源码，只记入口位置与调用关系。

---

## 1. 两条主线

```
M4 知识生产链：采集(acquisition) → 计划(knowledge_plans) → 图谱(knowledge_graph)
M5 世界生成链：图谱版本(snapshot) → 规划(world_planning) → 蓝图(world) → 前端 Adapter → SceneCanvas
```

两条线**单向**：M5 只读 M4 的已提交版本，绝不写知识层。

## 2. 后端分层（Controller / Service / Repository）

| 层 | 位置 | 规则 |
|---|---|---|
| Controller | `backend/app/api/v1/endpoints/*.py` | 只做 DTO 与 `_translate(exc)`，**业务逻辑不进 Router** |
| DI | `backend/app/api/v1/deps_*.py` | 用 `Annotated[T, Depends(f)]` 注入，禁在业务函数体内直调 `get_xxx()` |
| Service | `backend/app/{knowledge_plans,knowledge_graph,world,world_planning,acquisition}/service.py` | 编排业务，**不开事务**；跨短事务由 Store 层承担 |
| Store | `.../store.py`（Protocol + InMemory）/ `.../pg_store.py`（PG 实现） | 每次调用一个短事务；只 flush 不 commit 由 Repository 完成 |
| Repository | `.../repository.py` | SQLAlchemy 查询；`pg_advisory_xact_lock` 做幂等锁 |

**为什么 Store 每次调用短事务**：一次规划含 3 次模型外呼，几十秒；长事务会占连接与行锁。布局计算在前、落库在后，写一次就完。

## 3. 关键编排流程（入口 → 调用关系）

### 3.1 M5.2 世界规划（九步，`world_planning/service.py:211 generate()`）
```
_load_graph_version()         只读 graph_versions，绝不读 graph_drafts
→ build_context()             图谱快照 → PlanningContext（复算度数/域/关系摘要）
→ plan_clusters()             AI 建议 + Python 修复（剔非法→去重→切巨簇→补漏）
→ plan_districts()            Python 按 domain_id 划界，AI 建议只投命名票
→ plan_buildings()            AI 建议是「改进」不是「覆盖」，漏节点进最少成员楼
→ plan_spatial_relations()    六关系查表，零 LLM，skipped 全部记录
→ validate_plan()             十二项校验，coverage 必须 1.0
→ assemble_from_plan()        复用 M5.1 build_layout，产出 WorldBlueprint
→ store.confirm()             校验通过才生成，一次事务五件事，已确认幂等短路
```

**AI/规则分离**：三阶段 AI 失败降级为规则，`ai_participated=False`；结构错误（重复归属、悬空引用、覆盖不足）直接失败，不重试。

### 3.2 M5.1 蓝图生成（`world/service.py:151 generate()`）
```
get_version() → world_id_for() → ensure_world() → load_objects() 建 previous_index
→ assemble_blueprint() → save_blueprint() → object_index_of() → sync_objects()
→ bind_graph_nodes() → diff_against()
```
`GraphVersionSource` Protocol **只声明 `get_version`/`list_versions`**——从类型面让「不写知识层」成为编译期约束，不靠自觉。

### 3.3 M4.4 图谱提交（`knowledge_graph/service.py`）
```
create_draft → 多阶段 AI 生成 → validate → commit_draft_atomic()
```
提交时 `clear_graph_nodes` 全删再重建 → 这是 M5.1 `world_objects.graph_node_id` 必须用 `ON DELETE SET NULL` 的原因（用 RESTRICT 会卡死正常提交流程）。

## 4. 前端数据流（Adapter 边界）

```
api/world.ts ──→ data/blueprintAdapter.ts ──→ state/CityDataContext.tsx ──→ engine/SceneCanvas.tsx
                    ↑ 唯一允许把 Blueprint 转成渲染结构的地方
```

- `blueprint.ts` 只定义 `{x,z}` + `height` 标量，**无 Three.js 类型、无 Mesh 参数、GLB 资产用 `AssetReference` 引用**。
- 前端 3D 引擎（`SceneCanvas` / `BuildingInstance` / `InteriorScene` / `CameraRig`）在 M5.1/M5.2 **一行未改**。
- 静态 33 栋城市仍由 `data/cityData.ts` 生成，是回退/演示路径，未被蓝图世界替换。

## 5. 关键技术决策与原因

| 决策 | 原因 |
|---|---|
| 规划草稿与蓝图两个契约 | 审的是语义意图，不是几何；合并会让审核变成审核第 37 栋楼多高 |
| AI 只出建议层，不碰坐标/ID/连接形态 | 模型出坐标不可复现；ID 由 `stable_id(sha256[:12])` 派生；连接形态查表 |
| 校验判据设在事实层 | 判「baseline 与 planned 的差集」而非「字符串格式」，避免格式全对却漏节点 |
| owner 用 String 非 FK | 用户表只有 seed；M5 才做登录，设 FK 会让未登录流程 500 |
| 规划失败不阻断 | 建议可缺、结构不可缺；外部 provider 失败不该绑架系统可用性 |

## 6. 详细版位置

- 后端分层与接口：`docs/01-architecture.md` §14（M4.5）/ §15（M5.2）
- AI 工作流：`docs/06-ai-workflow.md` §13
- API 端点明细：`docs/05-api.md` §8/§9/§10
- 3D 视觉规范：`docs/03-3d-world-spec.md` §12
