# NEBULA CITY · AI 知识系统工作流

> 核心命题：**LLM 只负责「理解与结构」，不负责「摆放与建模」**。
> 每个阶段都有可验证的 Schema、失败策略与人工干预点。

---

## 1. 全链路

```
[用户输入学习目标]
      ↓  POST /goals
┌──────────────────────────────────────────────────────────┐
│ Stage 1 · ACQUIRE   资料 → 纯文本 Bundle                  │  确定性，无 LLM
├──────────────────────────────────────────────────────────┤
│ Stage 2 · EXTRACT   文本 → 知识点草稿（nodes/edges）      │  LLM + JSON Schema
├──────────────────────────────────────────────────────────┤
│ Stage 3 · RELATE    草稿 → 知识图（分层/补边/去重）        │  LLM + 结构校验
├──────────────────────────────────────────────────────────┤
│ Stage 4 · PLAN      知识图 → 分阶段学习路线               │  LLM + 约束求解
├──────────────────────────────────────────────────────────┤
│ Stage 5 · CONFIRM   人审（编辑/增删/排序）→ 锁定          │  纯人工（强制）
├──────────────────────────────────────────────────────────┤
│ Stage 6 · LAYOUT    锁定路线 → 世界布局（坐标/分区/道路）  │  纯算法
├──────────────────────────────────────────────────────────┤
│ Stage 7 · MATERIALIZE 布局 → space_objects 入库 → 可渲染  │  纯持久化
└──────────────────────────────────────────────────────────┘
```

**为什么把 CONFIRM 放中间**：这是产品与「AI 生成一切」的根本分界。用户不确认，就没有世界。它保证 3D 宇宙里的每一个建筑都是用户认可过的，不是模型臆想的。

---

## 2. Stage 1 · ACQUIRE

### 输入/输出

```python
class AcquireInput(BaseModel):
    sources: list[SourceIn]   # kind/uri/value

class SourceBundle(BaseModel):
    source_id: str
    title: str
    text: str                 # 清洗后正文，去导航/页脚/重复空行
    token_count: int
    status: Literal['ok','unreachable','needs_ocr','too_long']
    meta: dict
```

### 处理

| 步骤 | 实现 |
|---|---|
| URL 抓取 | httpx，UA 伪装，15s 超时，跟随 3 次跳转 |
| 正文抽取 | trafilatura；失败回退 BeautifulSoup 去标签 |
| PDF | pypdf 逐页抽文本；`len(text) < 200` 判为 `needs_ocr` |
| 清洗 | 去连续空行、去重复句（Jaccard > 0.9 视为重复）、去 markdown 图片 |
| 分片 | 按 H2/H3 或 1200 token 窗口 + 200 重叠，供 extract 分片处理 |

### 失败策略
单源失败不影响整体（标状态，继续）。全部失败 → job 在 acquire 阶段 failed，错误信息列出每个源的失败原因。

---

## 3. Stage 2 · EXTRACT（最关键）

### 输出契约

```python
class NodeDraft(BaseModel):
    temp_id: str                      # 模型自造，如 "n1"，服务端映射成 ULID
    title: str = Field(min_length=2, max_length=40)
    summary: str = Field(min_length=20, max_length=240)   # 存储后截 120 展示
    domain: str = Field(pattern=r'^[a-z0-9\-]{2,32}$')
    difficulty: int = Field(ge=1, le=5)
    tags: list[str] = Field(max_length=6, default_factory=list)
    quotes: list[str] = Field(default_factory=list)        # 原文依据，1-3 条
    key_points: list[str] = Field(min_length=2, max_length=6)
    pitfalls: list[str] = Field(default_factory=list, max_length=3)
    source_id: str                    # 来自哪个 Bundle

class EdgeDraft(BaseModel):
    from_temp: str
    to_temp: str
    kind: Literal['prerequisite','contains','related','contrast']
    weight: float = Field(ge=0, le=1)
    note: str = ''

class ExtractOutput(BaseModel):
    goal_intent: str                  # 归一化目标，一句话
    level: Literal['beginner','intermediate','advanced']
    nodes: list[NodeDraft] = Field(min_length=8, max_length=60)
    edges: list[EdgeDraft]
    coverage_notes: list[str]         # 资料里没覆盖但目标需要的内容
```

### 提示词（v1/extract.md）

```markdown
你是知识架构师。你的任务是把资料转化为可学习的知识节点图。

## 目标
{{goal_intent}}（用户水平：{{level}}）

## 资料
{{bundle_sections}}   ← 每段带 <source id="S1"> 标记

## 规则
1. 节点 = 「一个可以用 3 分钟讲清的概念」，不是章节标题。
   反例："第三章 上下文工程"；正例："Context Window 的裁剪策略"
2. 粒度区间：8-60 个节点。宁可少而准，不要多而碎。
   同一概念不同表述必须合并（如 "tool call" 与 "函数调用"）。
3. domain 只能用小写字母和连字符，代表知识域：
   context-engineering / tool-use / agent-loop / rag / memory / evaluation ...
   同一主题的节点必须用同一个 domain 字符串。
4. difficulty：1=入门概念，3=需要实践，5=需要架构判断。
5. quotes 必须逐字摘自资料（可为空，但空则降低 importance）。
   禁止改写、禁止编造。
6. edges 只描述节点间真实关系：
   - prerequisite：学 B 之前必须先学 A（方向 A→B）
   - contains：A 是 B 的上位概念
   - related / contrast：并列或易混
   禁止成环（prerequisite 子图必须是 DAG）。
7. 资料未覆盖但目标必需的内容，写进 coverage_notes，不要编造节点。

## 输出
只输出 JSON，符合给定 schema，不要 markdown 代码块，不要解释。
```

### 校验链（三道）

| 道 | 检查 | 失败处理 |
|---|---|---|
| ① 语法 | 提取 JSON（容忍 ```json 围栏、前后废话） | 正则截取第一个 `{` 到最后一个 `}`；仍失败 → repair |
| ② 类型 | Pydantic 严格校验 | 把错误列表喂回模型重问一次 |
| ③ 语义 | `from_temp/to_temp` 存在于 nodes；无自环；prerequisite 无环（拓扑排序检测）；`len(nodes)` 在区间；domain 归一化（小写化、空格转 `-`）；重复节点检测（title 相似度 > 0.85 或 embedding cos > 0.92 → 合并保留 importance 高者） | 非法边丢弃并记 `repair_log`；节点超 60 → 按 importance 截断；节点 < 8 → 触发「补充追问」提示（告诉用户资料不足，建议再加资料或降低目标粒度） |

### 分片合并

长资料（> 8k token）分片抽取，合并时：
1. 按 `title + domain` 精确去重
2. embedding 相似度聚类，cos > 0.92 的簇内保留 `key_points` 最多的节点，其余节点转为 `related` 边指向保留者
3. 边重新映射 temp_id
4. 全局再做一次 prerequisite 环检测，环内按 weight 最小的一条断开

### 数量控制与成本

| 资料规模 | 分片数 | 预估 token | 预估耗时 |
|---|---|---|---|
| 1 篇长文（8k） | 1 | 12k in / 6k out | 15-25s |
| 5 篇（40k） | 5 | 55k / 25k | 60-90s |
| 1 本书（200k） | 25 | 280k / 60k | 5-8min，告警 |

一期上限：`sources` 总 token ≤ 150k，超出提示拆分目标。

---

## 4. Stage 3 · RELATE

### 目的
EXTRACT 得到的是「散点」。RELATE 做三件事：**分层（depth）、补边、给出学习顺序的先验**。

```python
class RelateOutput(BaseModel):
    depth_map: dict[str, int]        # temp_id → 层级 0..5
    added_edges: list[EdgeDraft]
    removed_edge_ids: list[str]      # 只允许删 related/contrast，不删 prerequisite
    dedup_merges: list[tuple[str,str]]  # (被合并, 保留)
```

规则：
- depth 0 = 无前置的起点；depth = max(前驱 depth) + 1
- 若 prerequisite 图存在多个根，正常；若根 > 5 个，提示「知识图过于扁平」，UI 提醒用户补前置
- 输出只允许**增加** prerequisite 边（不破坏 DAG），删边仅限弱关系

提示词要点（v1/relate.md）：
```
Given the node graph, assign each node a learning depth (0 = no prerequisites).
Add missing prerequisite edges that reflect genuine learning order.
Do not add edges for mere topical similarity.
Never create cycles. If unsure, do not add.
```

---

## 5. Stage 4 · PLAN

### 输出契约

```python
class PhaseDraft(BaseModel):
    title: str = Field(max_length=24)        # "地基：模型与上下文"
    goal: str = Field(max_length=80)         # 本阶段学完能做什么
    node_ids: list[str]
    est_minutes: int = Field(ge=30, le=600)

class PlanOutput(BaseModel):
    phases: list[PhaseDraft] = Field(min_length=2, max_length=6)
    rationale: str = Field(max_length=300)   # 为什么这样排（给用户看的说服力）
```

### 约束求解（在 LLM 之后跑）

```python
def enforce(plan, graph):
    # 1) 覆盖：每个 node 恰好出现在一个 phase
    # 2) 拓扑：phase(i) 的所有前置必须出现在 phase(<=i)
    # 3) 容量：每 phase 3-12 个节点，超出拆、不足并
    # 4) 时长：est = Σ(node 基准分钟 × difficulty)
    # 违反 1/2 → 自动修复（把节点上移到满足前置的最早 phase）
    # 修不好 → 回退到「纯拓扑分桶」兜底方案
```

**兜底方案**（保证永不失败）：按 `depth` 分桶，每桶一 phase，桶内按 `importance` 排序。这不是最佳路线，但一定合法。

### 时长模型

```
base_minutes = 6                       # 一个概念的基础学习时间
est = clamp(Σ base_minutes * (1 + 0.35*(difficulty-1)), 30, 600)
```

---

## 6. Stage 5 · CONFIRM（人工关卡）

UI 是**可编辑的知识图 + 阶段泳道**（详见 02 文档）。

可执行操作：
| 操作 | 后端 |
|---|---|
| 改标题/摘要/难度/域 | `PATCH /nodes/{id}` |
| 删节点 | `DELETE /nodes/{id}`（连带边） |
| 加节点 | `POST /graphs/{id}/nodes` |
| 拖拽调整阶段归属 | `PATCH /routes/{id}` |
| 合并两节点 | `POST /graphs/{id}/merge`（二期，一期用删+改代替） |
| 确认 | `POST /routes/{id}/confirm` → 锁定 |

**锁定前置校验**（不满足则 422 并指出具体问题）：
1. 每个 phase 至少 1 个 core 节点
2. 无 prerequisite 环
3. 总节点 ≥ 5
4. 无孤立节点（无任何边的节点允许，但 UI 提示）

---

## 7. Stage 6 · LAYOUT（确定性算法）

**这一阶段绝不调用 LLM。** 输入 `ConfirmedPlan`，输出 `WorldLayout`。

```python
def build_layout(graph, route, seed) -> WorldLayout:
    rng = random.Random(seed)

    # 1) 域 → 分区：一个 domain 一个 district
    domains = group_by(graph.nodes, 'domain')
    # 2) 分区顺序 = 该域最早出现的 phase.seq（保证沿路线推进）
    ordered = sorted(domains, key=first_phase_seq)
    # 3) 分区在城市场地上按阿基米德螺旋排布
    for i, d in enumerate(ordered):
        r = 18 + 14 * sqrt(i)
        theta = i * 2.399963          # 黄金角
        centroid = (r*cos(theta), 0, r*sin(theta))
    # 4) 分区中心放该域最高重要性建筑的锚点
    # 5) 建筑：difficulty → archetype
    ARCHETYPE = {1:'bld.block', 2:'bld.block', 3:'bld.lab',
                 4:'bld.lab', 5:'bld.core'}
    # 6) 分区内 Poisson-Disk（最小间距 = 建筑宽度 × 1.4）
    # 7) 建筑尺寸：h = 4 + 10*importance + 1.5*difficulty
    # 8) 道路：
    #    a. district 内 prerequisite 边 → 曲线路径（CatmullRom 采样 8 点）
    #    b. district 间 → 从 anchor 到 anchor 的主干道
    #    c. 所有坐标量化到 0.5 网格
    # 9) 记忆物 artifact：建筑入口正前方 1.2u，每 node 一个
    # 10) 输出含 sort_key（按 phase, depth, importance 排序，保证渲染稳定）
```

**不变式（必须单测）**：
- 同输入 + 同 seed → 逐字节相同的输出
- 无两栋建筑 AABB 相交
- 所有边端点都有对应建筑
- 所有 node 都有且仅有一个 building + 一个 artifact

---

## 8. Stage 7 · MATERIALIZE

```
WorldLayout → 事务内批量 INSERT：
  worlds(1) → cities(1) → districts(N) → space_objects(N_build + N_road + N_artifact)
→ 更新 goals.status='ready'
→ 写 job_events{stage_done}
```
失败回滚整个事务，world.status='failed'，知识图与路线保留（可重试 layout）。

---

## 9. 世界生成后的持续一致性

| 事件 | 处理 |
|---|---|
| 用户改节点 title/summary | 只更新知识，`world.stale=true`，UI 顶部提示「世界需重建（不影响学习）」 |
| 用户改节点 domain/difficulty | 同上，但建筑 archetype 会变 → 必须重建 |
| 用户删节点 | 对应 space_object 标 `orphan`，下次 rebuild 清理；当前场景中隐藏 |
| 学习进度变化 | 只改 `space_objects.state`，不需重建（这是最高频的写入，必须是轻量 UPDATE） |
| 复习到期 | 不改 3D，只在训练中心展示 |

**结论**：世界「生成一次，学习无数次」。高频路径（学习/复习）只碰 `reviews` + `space_objects.state`，不触碰布局。

---

## 10. 提示词工程规范

1. **版本化**：`ai/prompts/v{n}/{stage}.md` + `meta.json`；改动必升版本，写入 job。
2. **少用形容词**：规则用「必须/禁止 + 反例」，不用「请尽量」。
3. **Schema 同文给出**：把 JSON schema 贴在提示词末尾，比只描述字段有效得多。
4. **一次只做一件事**：extract 不负责排顺序，plan 不负责抽概念。
5. **温度**：extract 0.2，relate 0.1，plan 0.4（需要一点编排感）。
6. **不用 function calling**：走 JSON mode + 文本校验，跨 provider 更稳。

---

## 11. 成本与质量监控（一期最小集）

| 指标 | 采集 | 阈值 |
|---|---|---|
| 单 job token 总量 | `llm_calls` 汇总 | > 400k 告警 |
| Schema 一次通过率 | `repair_log` 计数 | < 85% 需改提示词 |
| 边丢弃率 | 丢弃边 / 总边 | > 15% 需改提示词 |
| 节点被合并率 | merges / nodes | > 30% 说明粒度太细 |
| 用户确认时的编辑量 | 编辑次数 / 节点数 | > 1.5 说明抽取质量差 |

这五个数就是「AI 工作流好不好」的客观标准，比主观评价可靠。

---

## 12. 二期预留（不做，但接口留好）

- 增量学习：加新资料 → 只 extract 新增 → 与旧图 merge（`graph.version+1`）
- 多星球：`worlds.planet` 字段已存在
- 从学习会话反哺知识：会话中产生的追问 → 生成 `content.pitfalls`（需用户确认）
- RAG 问答：`knowledge_nodes.embedding` 已就位，检索接口未开

---

## 13. 实现现状（M4.1–M4.5 落地后）

设计稿的 7 阶段（ACQUIRE / EXTRACT / RELATE / PLAN / CONFIRM / LAYOUT / MATERIALIZE）在代码里拆成两支：

| 设计阶段 | 实现位置 | 说明 |
|---|---|---|
| PLAN | `app/knowledge_plans/`（M4.2） | 五阶段流水线：目标→领域→节点→关系→阶段；Kahn 拓扑校验 |
| ACQUIRE + EXTRACT | `app/acquisition/`（M4.3） | 七阶段：Discovery→Fetch→Parse→Chunk→Evidence→Verify→Grounding |
| RELATE + 图谱构建 | `app/knowledge_graph/`（M4.4） | 归一化→去重→关系映射→九项校验→草稿；`commit` 才进正式表 |
| CONFIRM | `POST /knowledge-graphs/drafts/{id}/commit` | 人工关卡；`expected_revision` 乐观锁 |
| LAYOUT / MATERIALIZE | **未实现**（M5） | 确定性布局算法属于 M5 World Generation Engine |

**硬约束（贯穿四个阶段）**：

1. 模型产出只是**候选**。M4.2 有 12 项校验、M4.3 有 4 项、M4.4 有 9 项，任何一项不过就退回。
2. 服务端**不信模型自报的 confidence**。`low/medium/high` 由规则算出（来源信任度 × 证据类型 × 立场）。
3. **冲突保留双方**。`evidence_status='conflicting'` 时同时保留正反证据并生成 `graph_conflicts` 记录，不做「择优保留」。
4. **不伪装**。无搜索 Provider 就明说不注册；PDF/DOCX 无解析器返 501；跨模块 ID 不匹配报 `EXISTS:` / `PERSIST:` 并让整次提交失败。

M5 接入点见 `M4.5-DELIVERY.md` §七。


---

## 14. M5.2 世界规划阶段（实现现状，实测为准）

设计稿的 LAYOUT / MATERIALIZE 在 M5.1 落地为确定性布局，M5.2 在其前面补了「语义规划」一层：把 M4 图谱转成可审核的 Draft，确认后才交 M5.1 布局。

### 14.1 设计七阶段 → 代码映射（更新）

| 设计阶段 | 代码落点 | 状态 |
|---|---|---|
| PLAN / RELATE | `app/knowledge_graph/`（M4.4） | 已实现，九项校验 + 原子提交 |
| CONFIRM | `POST /knowledge-graphs/drafts/{id}/commit` | 人工关卡 + `expected_revision` 乐观锁 |
| **SEMANTIC PLAN** | `app/world_planning/`（M5.2） | 三阶段 AI 建议 + Python 结构校验 → 可审核 Draft |
| LAYOUT | `app/world/layout.py`（M5.1） | 确定性布局：`stable_id` / `uniform` / `quantize` |
| MATERIALIZE | `app/world/builder.py::assemble_blueprint` | confirm 时才调用，产出 `WorldBlueprint` |

### 14.2 AI 与规则的分工（M5.2 的核心）

| 谁 | 负责 |
|---|---|
| AI（三阶段，可降级） | 聚类建议、城区主题命名、楼内知识组织建议 |
| Python（规则层） | 每节点唯一归属、domain 划界、ID 派生、六关系查表映射、十二项校验、持久化 |

三条硬约束：
1. **AI 拿不到坐标、稳定 ID 前缀、连接形态**——这些由规则层派生，模型给出也不采纳。
2. **失败降级不阻断**：`_ask()` 失败返回 `None`，后续用规则兜底；M5.2 的产物是规划，建议可缺、结构不可缺（与 M4.2 五阶段失败立刻抛相反）。
3. **不把 Mock 当真实 AI**：metadata 的 `aiParticipated` 如实标记；测试里 Mock 只在 `useAi=true` 的用例注入，其余 24 项是纯规则路径。

### 14.3 Prompt 版本与留痕

`PROMPT_VERSION="m5.2.v1"`，三段独立 system prompt（cluster / district / building，失败模式不同），token 上限 3200 / 1600 / 3200。每次外呼（成功或失败）都记 `PlanningStageTrace`：stage / ok / latency / retry / input/output tokens / prompt_chars / error_code / accepted / repaired。JSON Schema 由 `AIService._compose_system()` 自动贴入 system prompt，prompt 不手写字段说明。

### 14.4 确认关卡

`POST /world-planning/drafts/{id}/confirm` 先校验 `ValidationReport.valid`，无效直接 422 `E_VALIDATION`；通过后一次完成「生成蓝图 + 写版本 + 标 confirmed + 回填」，已 confirmed 幂等短路。`ValidationReport` 七字段齐全（valid / errors / warnings / coverage / duplicateAssignments / missingNodes / invalidRelations），**不采信模型自报 confidence**。

---

## 15. M5.6 世界演化阶段（实现现状，实测为准）

M5.6 在 M5.2 之后加了一层：**结构已经生成好之后，它还怎么变**。这一层的 AI 参与度是**零**，是刻意的设计决定而非未完成。

### 15.1 演化链路里 AI 的真实位置

| 环节 | 谁做 | AI 参与 |
|---|---|---|
| 知识变化检测（M5.6.1） | `detectors.diff_graph_snapshots` / `diff_layouts_for_evolution` | 无。纯字段级语义 diff |
| 学习状态检测（M5.6.2） | `learning_detector.diff_learning_progress` | 无。纯阈值判定，五条 if |
| 演化规划（M5.6.3） | `planner.plan_changes` + `validate_plan` | **无**。六类操作按固定优先级排序（`DELETE→CREATE→RELINK→REPOSITION→UPDATE→VISUAL_STATE_UPDATE`） |
| 增量执行（M5.6.4） | `service.execute` / `_execute_pg` | 无。单事务 lock + CAS |
| 版本与回滚（M5.6.5） | `service.history` / `rollback` | 无 |
| 视觉适配（M5.6.6） | 前端 `evolutionAdapter.ts` | 无 |

`M5.6.md` §三.3 写的是「AI 建议必经结构/业务/影响范围校验」——**校验器已经就位**（`validate_plan` 五项错误 + 两项警告），但**上游没有 AI 生成路径**。这是真实缺口，写在 `CURRENT_STATUS.md` §4「演化引擎的 AI 规划：未实现」。

### 15.2 为什么这一层不要 AI

三条理由，都是拿 M5.2 的经验换来的：

1. **演化是高频且幂等的**。用户每次提交作答都可能触发视觉态变化。如果每次演化都要一次模型外呼，成本和延迟都不可接受，而收益（排序更聪明）远小于代价。
2. **演化操作必须可重放、可校验和**。`ChangeSet.checksum` 靠 `_canonical()` 递归规范化后算 sha256，要求**同一输入必然算出同一结果**。模型输出有温度、有措辞差异，会让 checksum 不稳定，幂等键随之失效——同一个变更被反复当成新变更执行。
3. **M5.6.md 自己划的边界**：§四 架构约束第 2 条「LLM 不直接改 DB」。演化执行器写 `evolution_operations` 与 `worlds.current_evolution_version`，属于直接改库，不能由模型驱动。

### 15.3 若未来接 AI，校验链必须是这样的

`validate_plan` 已按「AI 建议必经校验」的形状建好，接入时要守住三条：

| 校验项 | 错误码 | 挡的是什么 |
|---|---|---|
| 版本必须前进 | `VERSION_NOT_ADVANCING` | AI 给出 `target <= base`，会让世界「原地演化」 |
| 实体 ID 非空 | `EMPTY_ENTITY_ID` | AI 编造 `entity_id`，写进流水后无法追溯 |
| RELINK 必须有两端 | `RELINK_MISSING_ENDPOINT` | 只给一端的重连会让道路悬空 |
| 视觉态合法 | `INVALID_VISUAL_STATE` | AI 编出第六种状态名，前端 `statusVisual()` 落到 `default` 分支 |
| 操作不互斥 | `CONTRADICTORY_OPERATIONS` | 同一实体同时 CREATE 与 DELETE |
| 缺 `after` / 缺 `before` | 警告 `MISSING_AFTER` / `MISSING_BEFORE` | 不阻断（有些操作天然只有一侧），但要在报告里可见 |

**关键一条**：AI 只能建议「操作列表」，**不能建议坐标、稳定 ID 前缀、checksum**。这三样由规则层派生，与 M5.2 §14.2 第 1 条同一条纪律。
