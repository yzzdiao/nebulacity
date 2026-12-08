# DATA_MODEL — 25 张表、定义位置与迁移链

> **职责唯一**：只记表分组、定义位置、关键约束与迁移链。字段级明细去 `docs/04-database.md`。
> 不复制 ORM 源码，只给「去哪读」。

---

## 1. 表分组（25 张 = 24 实体 + `alembic_version`）

| 阶段 | 张数 | 定义文件 | 表 |
|---|---:|---|---|
| M3.2 基础 | 9 | `backend/app/models/entities.py` | `users` `cities` `districts` `buildings` `knowledge_nodes` `building_knowledge` `knowledge_relations` `learning_records` `learning_sources` |
| M4.3 采集 | 3 | `backend/app/models/acquisition.py` | `acquisition_jobs` `source_chunks` `knowledge_evidence` |
| M4.4 图谱 | 6 | `backend/app/models/knowledge_graph.py` | `graph_drafts` `graph_versions` `graph_nodes` `graph_relations` `graph_evidence_bindings` `graph_conflicts` |
| M4.5 计划 | 2 | `backend/app/models/knowledge_plans.py` | `plan_drafts` `plan_versions` |
| M5.1 世界 | 3 | `backend/app/models/world.py` | `worlds` `world_blueprints` `world_objects` |
| M5.2 规划 | 2 | `backend/app/models/world_planning.py` | `world_plan_drafts` `world_plan_versions` |
| 迁移元数据 | 1 | Alembic 自动 | `alembic_version` |

**Base / 会话入口**：`from app.core.database import Base`（**不从 `app.models` 导入 Base**，那里只导出 25 个 Model）。

## 2. 关键关联（容易被误解的三处）

1. **`world_objects.graph_node_id` → `graph_nodes.id` 是 `ON DELETE SET NULL`**，不是 RESTRICT。
   理由：M4.4 每次 commit 都 `clear_graph_nodes` 全删重建；RESTRICT 会卡死正常流程。对象保留为历史，`graph_node_ref` 字符串仍可追溯。
2. **`graph_relations` 端点 → `graph_nodes.id` 是 UUID FK**，但 `VersionRecord.snapshot` 只带 `source_ref`/`target_ref` 字符串。M5.1 `PgGraphStore.node_ids_by_ref()` 提供只读解析；解析不到留 NULL，不伪造。
3. **`plan_drafts.metadata` / `world_plan_drafts.metadata` 列名是 `metadata`、ORM 属性叫 `metadata_json`**——SQL 里写 `metadata`，Python 里写 `metadata_json`。

## 3. 幂等与并发的约束落点

| 机制 | 落点 | 说明 |
|---|---|---|
| 草稿 slug 唯一 | `uq_world_plan_draft_owner_slug (owner,slug)` | 同 owner 同目标复用同一草稿 |
| 幂等键唯一 | `uq_world_plan_draft_owner_idem (owner,idempotency_key)` | 重复提交不产生第二份 |
| 版本唯一 | `uq_world_plan_version_draft_no (draft_id,version)` | 版本不可覆盖 |
| revision ≥ 1 | `ck_world_plan_draft_revision` | 乐观锁基线 |
| 事务内锁 | `pg_advisory_xact_lock(blake2b(owner+dedupe_key))` | **禁用内置 `hash()`**（PYTHONHASHSEED 会让锁失效） |
| 蓝图版本唯一 | `uq_world_blueprint_world_no (world_id,blueprint_version)` | 已确认蓝图不重复产 |

## 4. 迁移链（head = `b7d3e9f24a15`）

```
4e5b9c2fd496  ← base                    M3.2 九表
89e3d6a33d62  ← 4e5b9c2fd496            采集三表
5e92ef3279b1  ← 89e3d6a33d62            图谱六表
851bc18ac3d9  ← 5e92ef3279b1            计划两表 + learning_sources 扩列
8f21c4d7ab90  ← 851bc18ac3d9            世界三表（M5.1）
b7d3e9f24a15  ← 8f21c4d7ab90            规划两表（M5.2）
```

**实测**：dev `nebulacity` 与 test `nebulacity_test` 双库均跑过 `upgrade head → downgrade 前版 → upgrade head → downgrade base → upgrade head`，全 EXIT 0（M5.2 阶段）。

## 5. 回滚陷阱（真实踩过）

- `851bc18ac3d9` 的 `downgrade()` 曾漏 drop `acquisition_jobs.groundings`，导致再 upgrade 撞 `psycopg.errors.DuplicateColumn`。**手工改过 upgrade 必须回头补 downgrade。**
- 清场测试表**不能**用 `DELETE ... WHERE owner LIKE`：`knowledge_evidence`/`source_chunks`/`plan_versions` 没有 owner 列，且子表 RESTRICT 引用父表。必须按 FK 依赖顺序整表清，顺序见 `backend/app/tests/test_persistence.py` 的 `_CLEANUP_ORDER`。
- Alembic INFO 走 stderr 会让 pwsh 假报 exit 1 → `*>$null` 静音后读 `$LASTEXITCODE`。

## 6. 字段级明细去哪读

- M3.2–M4.5 全部表：`docs/04-database.md` §8
- M5.1 三表（含 12 列 `world_objects`）：`docs/04-database.md` §9
- M5.2 两表（22 列 draft / 11 列 version）：`docs/04-database.md` §10
