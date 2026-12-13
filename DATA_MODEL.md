# DATA_MODEL — 34 张表、定义位置与迁移链

> **职责唯一**：只记表分组、定义位置、关键约束与迁移链。字段级明细去 `docs/04-database.md`。
> 不复制 ORM 源码，只给「去哪读」。

---

## 1. 表分组（34 张实体 + `alembic_version`）

`Base.metadata.tables` 实测 **34**，库里连同 `alembic_version` 共 **35** 行。

| 阶段 | 张数 | 定义文件 | 表 |
|---|---:|---|---|
| M3.2 基础 | 9 | `backend/app/models/entities.py` | `users` `cities` `districts` `buildings` `knowledge_nodes` `building_knowledge` `knowledge_relations` `learning_records` `learning_sources` |
| M4.3 采集 | 3 | `backend/app/models/acquisition.py` | `acquisition_jobs` `source_chunks` `knowledge_evidence` |
| M4.4 图谱 | 6 | `backend/app/models/knowledge_graph.py` | `graph_drafts` `graph_versions` `graph_nodes` `graph_relations` `graph_evidence_bindings` `graph_conflicts` |
| M4.5 计划 | 2 | `backend/app/models/knowledge_plans.py` | `plan_drafts` `plan_versions` |
| M5.1 世界 | 3 | `backend/app/models/world.py` | `worlds` `world_blueprints` `world_objects` |
| M5.2 规划 | 2 | `backend/app/models/world_planning.py` | `world_plan_drafts` `world_plan_versions` |
| M5.3 布局 | 2 | `backend/app/models/layout.py` | `layout_runs` `layout_results` |
| M5.5 学习 | 4 | `backend/app/models/learning.py` | `learning_progress` `memory_cues` `recall_questions` `recall_attempts` |
| M5.6 演化 | 3 | `backend/app/models/evolution.py` | `evolution_runs` `evolution_operations` `evolution_history` |
| 迁移元数据 | 1 | Alembic 自动 | `alembic_version` |

**Base / 会话入口**：`from app.core.database import Base`（**不从 `app.models` 导入 Base**，那里只导出 34 个 Model）。
`app/models/__init__.py` 必须导入全部模块，否则 `Base.metadata` 缺表 —— `alembic autogenerate` 会据此**生成 drop_table**，这是最容易踩的一枪。

### 1.1 三个版本计数器（同名不同义，务必分清）

| 字段 | 所在表 | 语义 | 谁在推进 |
|---|---|---|---|
| `revision` | 各 `*_drafts` | 行级乐观锁，每次编辑 +1 | 编辑动作 |
| `current_blueprint_version` | `worlds` | **结构定义**第几版（整城重新生成） | 蓝图确认 |
| `latest_graph_version_no` | `worlds` | 上游图谱版本，只读引用 | 图谱提交 |
| `current_evolution_version` | `worlds` | **世界第几次增量变化**（知识/学习驱动） | 演化执行器 |

前两者与最后一者**不可互相代用**：回滚「结构到 v2」和回滚「演化到 v3」是两件事。

## 2. 关键关联（容易被误解的四处）

1. **`world_objects.graph_node_id` → `graph_nodes.id` 是 `ON DELETE SET NULL`**，不是 RESTRICT。
   理由：M4.4 每次 commit 都 `clear_graph_nodes` 全删重建；RESTRICT 会卡死正常流程。对象保留为历史，`graph_node_ref` 字符串仍可追溯。
2. **`graph_relations` 端点 → `graph_nodes.id` 是 UUID FK**，但 `VersionRecord.snapshot` 只带 `source_ref`/`target_ref` 字符串。M5.1 `PgGraphStore.node_ids_by_ref()` 提供只读解析；解析不到留 NULL，不伪造。
3. **`plan_drafts.metadata` / `world_plan_drafts.metadata` 列名是 `metadata`、ORM 属性叫 `metadata_json`**——SQL 里写 `metadata`，Python 里写 `metadata_json`。
4. **`learning_*` / `recall_*` / `evolution_*` 八张表的 `owner` 与业务 ID 全是无 FK 字符串**：
   - `owner String(64)`——header 模式是自由字符串，生产是 JWT `sub`，加 FK 会让 header 模式直接写不进去。
   - `node_ref String(128)`——`learning` 四表指向**图谱节点的字符串键**，而 `knowledge_nodes.id` 与 `graph_nodes.id` 是两套 UUID，不同源，加 FK 必然错配。
   - `world_id String(128)`——`evolution` 存 `worlds.slug` 而非 UUID：世界重建时 UUID 会变，演化历史必须比世界对象活得久，且要能在世界被删后自解释。

## 3. 幂等与并发的约束落点

| 机制 | 落点 | 说明 |
|---|---|---|
| 草稿 slug 唯一 | `uq_world_plan_draft_owner_slug (owner,slug)` | 同 owner 同目标复用同一草稿 |
| 幂等键唯一 | `uq_world_plan_draft_owner_idem (owner,idempotency_key)` | 重复提交不产生第二份 |
| 版本唯一 | `uq_world_plan_version_draft_no (draft_id,version)` | 版本不可覆盖 |
| revision ≥ 1 | `ck_world_plan_draft_revision` | 乐观锁基线 |
| 事务内锁 | `pg_advisory_xact_lock(blake2b(owner+dedupe_key))` | **禁用内置 `hash()`**（PYTHONHASHSEED 会让锁失效） |
| 蓝图版本唯一 | `uq_world_blueprint_world_no (world_id,blueprint_version)` | 已确认蓝图不重复产 |
| 布局运行斜杠 | `uq_layout_run_owner_slug (owner,slug)` | `lay-<hash12>` 不重复 |
| 学习进度唯一 | `uq_learning_progress_owner_node (owner,node_ref)` | 一人一节点一条进度 |
| **作答幂等** | `uq_recall_attempt_owner_attempt (owner,attempt_id)` | **不是** `(owner,question_id)`；同一题可重复作答，只有重放同一 `attempt_id` 才幂等 |
| 演化运行唯一 | `uq_evolution_run_owner_slug (owner,slug)` | `evo-<hash12>` 不重复 |
| **演化幂等键** | `uq_evolution_run_idempotency (owner,idempotency_key)` | 键里含 `base_version`：旧版本重放不得复用新版本结果 |
| 演化操作序号 | `uq_evolution_operation_run_seq (run_id,seq)` | `seq` 从 1 连续 |
| **演化版本账本** | `uq_evolution_history_version (owner,world_id,current_version)` | 一世界一版本一行；回滚也占新版本号 |
| 演化来源隔离 | `ck_evolution_operation_source IN ('knowledge','learning')` | **学习来源只允许 `VISUAL_STATE_UPDATE`**，答错题删不了楼 |

> **约束必须双写**：迁移里写了 `create_check_constraint` 的，ORM `__table_args__` 也必须声明。本轮 `worlds.ck_world_evolution_version` 曾漏在 ORM 侧（迁移有、模型无），会让下一次 `alembic autogenerate` 反向产出 `drop_constraint`。已补齐。

## 4. 迁移链（head = `e7a3b91d2f04`）

```
4e5b9c2fd496  ← base                    M3.2 九表
89e3d6a33d62  ← 4e5b9c2fd496            采集三表
5e92ef3279b1  ← 89e3d6a33d62            图谱六表
851bc18ac3d9  ← 5e92ef3279b1            计划两表 + learning_sources 扩列
8f21c4d7ab90  ← 851bc18ac3d9            世界三表（M5.1）
b7d3e9f24a15  ← 8f21c4d7ab90            规划两表（M5.2）
c4a91e2f7b08  ← b7d3e9f24a15            布局两表（M5.3）
d9f2a71c3e60  ← c4a91e2f7b08            学习四表（M5.5）
e7a3b91d2f04  ← d9f2a71c3e60            演化三表 + worlds.current_evolution_version（M5.6）
```

**实测**：M5.3 阶段 dev/test 双库跑过 `upgrade head → downgrade 前版 → upgrade head → downgrade base → upgrade head` 五步 ×2 = 10 步 EXIT 0；M5.6 阶段跑过 `upgrade head → downgrade -1 → upgrade head` 三步 EXIT 0，`alembic current` = `e7a3b91d2f04 (head)`。

> **`downgrade -1` 落点**：从 `e7a3b91d2f04` 回退会落到 `d9f2a71c3e60` 并**删掉 `worlds.current_evolution_version` 列**。若此时库里有演化历史数据，列被删后 `current_version` 归零，重新 upgrade 会得到 `0` 而不是原来的版本号。生产回滚前先备份 `evolution_history`。

## 5. 回滚陷阱（真实踩过）

- `851bc18ac3d9` 的 `downgrade()` 曾漏 drop `acquisition_jobs.groundings`，导致再 upgrade 撞 `psycopg.errors.DuplicateColumn`。**手工改过 upgrade 必须回头补 downgrade。**
- `e7a3b91d2f04` 的 `downgrade()` 按逆序 `drop_table` 三张演化表 + `drop_constraint` + `drop_column`，顺序不能颠倒（operations 引 runs、history 无 FK 但版本账本要先于 runs 判读）。
- 清场测试表**不能**用 `DELETE ... WHERE owner LIKE`：`knowledge_evidence`/`source_chunks`/`plan_versions` 没有 owner 列，且子表 RESTRICT 引用父表。必须按 FK 依赖顺序整表清，顺序见 `backend/app/tests/test_persistence.py` 的 `_CLEANUP_ORDER`。
- **PG 侧清演化测试数据**：`EvolutionRepository.clear()` 按 `history → operations → runs` 逆序 delete，`test_evolution.py::e09` 必须在 `try/finally` 里清 world 行，否则下次跑撞 `uq_world_slug`。
- Alembic INFO 走 stderr 会让 pwsh 假报 exit 1 → `*>$null` 静音后读 `$LASTEXITCODE`。

## 6. 字段级明细去哪读

- M3.2–M4.5 全部表：`docs/04-database.md` §8
- M5.1 三表（含 12 列 `world_objects`）：`docs/04-database.md` §9
- M5.2 两表（22 列 draft / 11 列 version）：`docs/04-database.md` §10
- M5.3 两表：`docs/04-database.md` §11
- M5.5 四表（25/16/17/19 列）：`docs/04-database.md` §12
- **M5.6 三表（16/15/12 列 + 13 CHECK）：`docs/04-database.md` §13**
