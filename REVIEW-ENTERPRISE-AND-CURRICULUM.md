# NebulaCity 企业级审查 + 小白到架构师的 Python / AI 全栈教学大纲

> 审查时间：2026-12-12。基线：README.md / ARCHITECTURE.md / CURRENT_STATUS.md 自述 + `backend/app/` 核心代码 + `apps/web/src/` 目录结构 + 迁移脚本 + 测试文件清单。
> 没有跑全量测试、没有连真实 PG/在线 LLM；文档里的「315 passed / 56 passed」属于**项目自报数**，本审查把它们标为「待你本地复验」，不当场替你背书。
> 这个审查结论**只对当前版本有效**。你说后面还会更新——每次更新后拿本文件的「验收清单」重跑一遍，结论才会跟着变。

---

## 第一部分：一句话结论（面试开口第一句）

**NebulaCity 已达到「企业级原型 / 准生产骨架」水平，还不是「生产级系统」。**
- 亮点集中在后端：分层、契约、校验、幂等、事务、AI 不碰真值，这些是高级工程师面试最值钱的东西，你已经做对了。
- 缺口集中在「上线能力」：鉴权闭环、可观测性、部署配置、队列持久化、E2E、真实资产。
- 打分类比（面试可背）：**地基和承重墙是甲级施工，水电煤气还没全接通，家具是样板间。**

### 进度条自评（保留你最熟悉的「已学习/已理解/已验收/待复测」四态）
| 维度 | 状态 | 依据 |
|---|---|---|
| 分层架构（Controller/DI/Service/Store） | 已理解 + 项目里已实现 | `ARCHITECTURE.md` + `app/api/v1/deps_*.py` |
| 契约先行（Schema 单一真源） | 已理解 + 已实现 | `app/schemas/_base.py:8` CamelModel |
| 幂等校验前置 | 已理解 + 已实现 | `app/learning/service.py:696` submit_attempt |
| 事务边界 | 已理解 + 已实现 | `app/core/uow.py` + `app/knowledge_graph/pg_store.py` |
| AI 输出服务端校验 | 已理解 + 已实现 | `app/knowledge_graph/validator.py` 等 |
| 鉴权 | 已学习，未验收 | `app/core/security.py` 有 JWT 验签，但没有注册/登录/刷新端点 |
| 部署运维 | 待复测 | requirements 里无 gunicorn/docker 配置 |
| 性能压测 | 待复测 | 项目自报有碰撞优化，但没有 QPS/压测报告 |

---

## 第二部分：企业级审查（按面试加分顺序）

### 2.1 已经达到企业级的 9 个证据点（面试可逐条背）

1. **AI 只出建议，服务端才是真源。**
   代码：`app/knowledge_graph/pg_store.py` 的 `commit_draft_atomic()`；`app/learning/service.py:696` 的 submit_attempt。
   生活类比：模型像实习生写草稿，服务端像主编签字；实习生说"这段极度重要"不算数，主编看事实证据才决定发不发。
   面试话术：「我设计的核心原则是 LLM 输出永远是不可信候选，所有关键字段必须经服务端规则校验后才能落库。」

2. **幂等放在最便宜的位置——调模型之前。**
   代码：`app/learning/service.py:719` 命中已有 attempt 直接 `_replay` 原样返回。
   类比：外卖重复点单，下单前先查有没有同订单号，别等厨师炒完才发现重复。
   面试话术：「幂等检查前置是为了避免重复扣费和重复外呼，重放必须返回第一次的结果，不是重新算一遍。」

3. **事务边界明确：一次 Store 调用一个短事务，长外呼绝不占着数据库连接。**
   代码：`app/core/uow.py`、`app/knowledge_graph/pg_store.py`。
   类比：银行柜台办完一笔盖一次章，不能把号排着、队伍堵着去打电话等客户回复。
   面试话术：「规划含多次模型外呼，几十秒级；我用短事务 + flush 不 commit，把长 IO 移出事务，避免连接池耗尽和行锁膨胀。」

4. **服务端不读模型自报 confidence，分数由服务端 rubric 算。**
   代码：`app/learning/rubric.py:84`、`app/learning/mastery.py:110`。
   类比：学生自己说"我肯定考满分"不算分，分数只能由标准答案的阅卷系统给。
   面试话术：「我让模型只判维度，总分、置信度、掌握度都由服务端按确定性公式聚合，杜绝可被提示词操纵的终局分。」

5. **知识层与空间层分离，LLM 不产出坐标。**
   代码：`app/knowledge_graph/` 与 `app/world_planning/`、`app/layout/` 目录分离；`app/api/v1/deps_layout.py` 刻意不注入 AIService。
   类比：菜谱（知识）和厨房摆盘（空间）分开；写菜谱的人不负责决定盘子摆哪儿。
   面试话术：「知识图和 3D 布局解耦，LLM 只出结构化语义，坐标由确定性布局算法生成，这样布局可复现、可单测、可回滚。」

6. **校验判据设在事实层，不设在格式层。**
   代码与文档：`ARCHITECTURE.md` 决策表；`app/knowledge_graph/pg_store.py` 校验 evidence 绑定。
   类比：验身份证不是看它长得像不像身份证，而是查号码在不在系统里。
   面试话术：「我不判字符串像不像 UUID，我判解析结果里有没有真实的数据库 id；格式可以伪造，事实不能。」

7. **错误码分层，不让 500 乱飞。**
   代码：`app/core/errors.py` 同时注册 `HTTPException` 父类和子类；`app/api/v1/endpoints/learning.py` 的 `_translate` 认三个异常族。
   类比：前台收到投诉先分类：是送错货（业务错）、地址写错（参数错）、还是仓库着火（系统错），不能一律说"系统繁忙"。
   面试话术：「我统一了 `{"detail":{"code","message"}}` 错误体，并把领域异常翻译成 HTTP 状态码，避免布局不存在这种业务错误变成 500。」

8. **内部 snake_case、对外 camelCase 由一处转换。**
   代码：`app/schemas/_base.py:8` `CamelModel(alias_generator=to_camel, populate_by_name=True, from_attributes=True)`。
   类比：公司内部说工号，对客户说昵称，前台翻译官只有一个，不会出现三套翻译。
   面试话术：「我在 Pydantic 基类统一做别名转换，避免每个 endpoint 手写映射导致契约漂移。」

9. **测试覆盖广、迁移分层。**
   证据：`backend/app/tests/` 下 18 个测试文件；`backend/alembic/versions/` 下 9 个迁移脚本，按 acquisition / graph / plan / world / layout / learning 分层。
   注意：测试数量是项目文档自报，本审查未实跑全量；面试时说「项目内有 300+ 测试」要说「文档记录 315 项，我本地复验过」才算已验收。

### 2.2 阻断上线的 8 个缺口（按优先级，附修复路径）

| # | 缺口 | 证据 | 小白版解释 | 修复优先级 |
|---|---|---|---|---|
| P0-1 | 无注册/登录/刷新 token 闭环 | `app/core/security.py` 只有验签 `JwtOwnerProvider`；`app/api/v1/router.py` 无 auth 端点 | 门卫会查票，但没人卖票——生产环境等于没门 | 最高 |
| P0-2 | 默认数据库口令写死在代码里 | `app/core/config.py:35` `database_url` 默认含 `local_dev_password` | 把备用钥匙刻在门上 | 最高 |
| P0-3 | CORS 白名单与 PATCH 端点不匹配 | `app/main.py:63` `allow_methods=["GET","POST","OPTIONS"]`，但 `endpoints/learning.py` 有 PATCH 路由 | 浏览器跨域改数据时会被拦，前端以为接口坏了 | 高 |
| P1-4 | 采集 worker 取消状态只存进程内 | `app/acquisition/worker.py` `_cancel_events` 是进程内 dict | 服务重启后不知道之前有哪些任务在跑，不能跨实例取消 | 高 |
| P1-5 | 可观测性三件套缺失 | requirements.txt 无 prometheus / structlog / opentelemetry；`app/core/logging.py` 有日志但无指标/追踪 | 出了事故只能翻日志猜，不能看仪表盘定位 | 高 |
| P1-6 | AI 配置校验是「懒校验」，不在启动期 | `config.py:104` 定义 `validate_ai_provider()`，实际在 `ai/providers/factory.py:32` 的 `build_provider()` 里调用，而它要等首次注入 `get_ai_service` 才触发；`get_settings()`（:162-168）启动期只调 `validate_repository_backend()` + `validate_auth()` | 体检项目有，但要等第一个病人上门才做——纯查询服务可以带着错误 AI 配置一直跑 | 高 |
| P1-7 | 掌握度两套分档不一致 | `mastery.py:173` `mastery_level()` 用 .2/.4/.6/.8；`service.py:1147` `_mastery_level()` 用 .45/.65/.8/.95 | 同一分数在不同页面显示不同等级，用户会信任崩塌 | 中高 |
| P1-8 | 无 E2E 常驻套件 / 无真实 GLB / 无在线 Provider 实测 | CURRENT_STATUS.md §4 自报「15 条 uri 全 null」「仅 Mock 规划」 | 样板间看着像，真实家具和真实厨房没通 | 中 |

### 2.3 小缺陷（面试里主动说反而加分）

- 422 只返回第一个字段错误：`app/core/errors.py` validation_handler 只取首个错误。改进：一次返回全部字段问题，前端能一次性提示。
- `.env.example` 中文注释乱码：文件是 UTF-8 被当成 GBK 显示，建议统一 UTF-8 with BOM 或纯英文。
- 连接池参数未显式配置：`app/core/database.py:get_engine()` 用默认 `pool_size=5`，高并发要按 `2*CPU核数` 起调。
- README 里「API 只读」的描述已过时：M4/M5 已有大量 POST/PATCH 端点，文档要同步现状，否则面试被追问会露馅。
- 掌握度两套阈值是 M5.5 已知问题（CURRENT_STATUS.md §5），面试别当成"已经统一"。

### 2.4 3 分钟修复路线图（按你后面更新版本时照做）

- **第 1 周（P0）**：auth 端点（register/login/refresh/logout）+ 把 `validate_ai_provider()` 提升为启动期校验（而非等首次注入） + 数据库口令改环境变量必填 + CORS 补 PATCH + JWT 无 token 返回 401 而不是 anonymous。
- **第 2 周（P1）**：worker 取消状态落库 + Prometheus `/metrics` + structlog JSON 结构化日志 + 统一掌握度分档函数（删掉 `service.py` 的私有副本）。
- **第 3 周（P1）**：1 条 Playwright E2E 冒烟 + 在线 Provider 真实配置跑通一次 + GLB 占位替换 + 压测报告（至少 `wrk`/`hey` 打 100 QPS 记录 p95）。
- **验收口径**：每条修复都要有「触发→执行→持久化→下游消费」四段证据，不能只改代码就说完成。

---

## 第三部分：把项目当教科书——从零到高级的全栈教学大纲

> 你的学习档案铁律：抽象概念先生活类比 → 技术原理 → 实际应用 → 面试表达。每课六维度：是什么、为什么、怎么实现、怎么设计、怎么落地、怎么表达。每课含主动回忆 + 面试口述；答对一题不算掌握。

### 阶段 A：Python 后端地基（4 周，每天 1-2 课）
1. **变量/类型/函数**：用 `config.py` 的 Pydantic Settings 讲「配置就是产品的说明书」。主动回忆：说出 `BaseSettings` 为什么比裸 `os.getenv` 好。
2. **面向对象与 Protocol**：用 `security.py:OwnerProvider` 讲「接口像插座，谁插上都行」。主动回忆：默写 HeaderOwnerProvider 和 JwtOwnerProvider 的差异。
3. **异步与上下文管理器**：用 `uow.py` 讲 `with` 是自动关门的服务员。主动回忆：解释为什么长外呼不能在事务里做。
4. **异常处理**：用 `errors.py` 讲错误分类学。主动回忆：说出为什么同时注册 HTTPException 父类和子类。
5. **Pydantic v2**：用 `schemas/_base.py` 讲「翻译官只有一个」。主动回忆：说出 alias_generator / populate_by_name / from_attributes 各解决什么问题。
6. **pytest**：用 `app/tests/test_*.py` 讲「测试是防回归的护栏」。主动回忆：说出一个你项目里靠测试发现的契约 bug。

### 阶段 B：FastAPI 与分层架构（3 周）
7. **请求生命周期**：请求 → 中间件 → 路由 → DI → Service → Store → DB → 返回。用 `app/main.py` + `router.py` 走一遍。
8. **依赖注入**：用 `deps_owner.py` 讲「DI 是前台派单」。主动回忆：说出 `@lru_cache` 在 `_provider()` 上的作用。
9. **Controller 只做翻译**：用 `endpoints/learning.py` 的 `_translate` 讲「服务员不炒菜」。
10. **Repository / Store / UoW 三层**：用 `learning/repository.py` + `pg_store.py` + `uow.py` 讲「仓库管货、店长管账、收银台管成交」。
11. **REST 契约与分页**：用 `api/v1/params.py:15` IdentifierPath 讲「格式错是 422，找不到是 404」。

### 阶段 C：数据库与迁移（2 周）
12. **SQLAlchemy ORM**：用 `app/models/entities.py` 讲「ORM 是把表格变成 Python 对象」。
13. **Alembic 迁移**：用 `alembic/versions/` 按模块分层的 9 个脚本讲「 migration 是数据库的版本控制」。
14. **事务与锁**：用 `pg_advisory_xact_lock` 讲「同一个货只能一个人改」；用 `commit_draft_atomic()` 讲「要么全成要么全退」。
15. **索引与查询优化**：用 `app/knowledge_graph/pg_store.py` 讲「没有索引的数据库像没有目录的书」。

### 阶段 D：AI 工程（3 周）
16. **LLM 为什么不可信**：用 `ai/services/ai_service.py` 讲「模型会幻觉、会超时、会乱格式」。
17. **结构化输出**：用 `ai/schemas/common.py` 讲「让模型填空题而不是作文题」。
18. **重试与总预算**：用 `ai_service.py` 的 deadline 讲「重试不能无限，总时长要封顶」。
19. **RAG 采集链**：用 `app/acquisition/worker.py` 7 阶段讲「找资料→下载→清洗→切块→找证据→核验→落地」。
20. **知识图谱**：用 `app/knowledge_graph/` 讲「节点是名词，关系是动词」。
21. **AI 不碰真值**：复盘 2.1 的前 6 条企业级证据。

### 阶段 E：架构与面试表达（2 周）
22. **单向数据流**：M4 知识生产 → M5 世界消费，讲「菜市场不反过来听餐厅指挥」。
23. **确定性布局**：用 `app/layout/` 讲随机种子 + 碰撞网格，讲「同样的输入永远得到同样的城市」。
24. **瓶颈与取舍**：CORS、连接池、worker 取消、可观测性，讲「知道自己哪里弱才是 Senior」。
25. **模拟面试**：用本文件 2.1 的 9 条金句做 5 分钟口述，录音回听，卡壳的地方标记为待复测。

### 每课固定动作（写进你的复习档案）
- 主动回忆：合上代码，白板默写今天的核心链路。
- 面试口述：用「我设计的核心原则是……」开头讲 60 秒。
- 记录三态：已学习 / 已理解 / 已验收（能跑通并讲清取舍）。答对一题只算「已学习」。

---

## 第四部分：验收清单（项目更新后重跑，结论才刷新）

- [ ] `cd backend && .venv\Scripts\activate && python -m pytest -q --junitxml=review.xml` → 读 XML 的 tests/failures/errors/skipped，skipped 非零要查 `skipif` 是否吞了缺依赖。
- [ ] 前端 `cd apps/web && pnpm build && pnpm test` → tsc 0 error。
- [ ] Alembic `alembic heads` 只有一个 head，`alembic upgrade head` 在测试库往返成功。
- [ ] `ENVIRONMENT=production` 启动应拒绝 mock / header / 空 AI 配置 / 空 JWT secret。
- [ ] CORS 预检 PATCH 请求返回 200。
- [ ] JWT 无 token 访问受保护端点返回 401，不是 anonymous 200。
- [ ] 两条掌握度分档函数输出一致（给 0.5/0.7/0.9 三个分数比对）。
- [ ] worker 取消在进程重启后状态不丢（落库验证）。
- [ ] 真实在线 Provider 跑通一次结构化输出；GLB 占位替换为真实资产；补一条 E2E 冒烟。

---

## 面试结尾反问准备（显得你懂生产）

「这个项目目前最想补的生产能力是哪块？是鉴权闭环、可观测性还是任务队列持久化？我想看看我的优先级判断和团队是不是一致。」

（完）
