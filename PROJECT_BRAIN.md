# PROJECT_BRAIN — NEBULA CITY 项目总入口

> **职责唯一**：只做导航与口径。架构看 `ARCHITECTURE.md`，数据看 `DATA_MODEL.md`，依赖看 `MODULE_DEPENDENCIES.md`，规则看 `DEVELOPMENT_RULES.md`，状态看 `CURRENT_STATUS.md`，变更看 `CHANGELOG.md`。
> **代码是事实来源，本目录是导航和决策索引。** 文档与代码不一致时，以代码为准并当场修正文档。

---

## 1. 项目是什么

NEBULA CITY = 3D 记忆宫殿 / 知识城市。把知识图谱变成可漫游的城市：领域→城区，主题→建筑，概念→房间，证据→房间内记忆物。

- 后端 Python FastAPI + PostgreSQL（SQLAlchemy ORM + Alembic），`backend/`
- 前端 React 18 + @react-three/fiber 8 + three 0.169（Vite + TS），`apps/web/`
- 规范与阶段文档 `docs/`，任务书与各阶段交付物在根目录

## 2. 七份知识库文档职责表（先读哪一份）

| 文档 | 唯一职责 | 什么时候读 |
|---|---|---|
| `PROJECT_BRAIN.md`（本文件） | 导航 + 验证口径 | **每次任务开始第一个读** |
| `CURRENT_STATUS.md` | 当前快照：HEAD、已验证/未验证、已知限制、下一步 | **每次任务开始第二个读** |
| `MODULE_DEPENDENCIES.md` | 改 X 要读/测 Y 的依赖矩阵 | 确定直接依赖时读 |
| `ARCHITECTURE.md` | 分层与调用关系、编排流程 | 需要理解跨模块调用时读 |
| `DATA_MODEL.md` | 34 张表分组、定义位置、迁移链 | 涉及持久化时读 |
| `DEVELOPMENT_RULES.md` | 增量上下文、三档测试、交接、Token 优化、统一流程 | 每次任务开始读一遍规则段 |
| `CHANGELOG.md` | 变更时间线（倒序） | 想知道「什么时候改了什么」时读 |

`docs/` 下的 8 份文档是**详版**（设计/API/数据库/3D 规范），只在需要细节时按需读，不随任务全量加载。

## 3. 标准任务启动顺序（省上下文的硬流程）

1. 读 `PROJECT_BRAIN.md`（本文件，只这一页）
2. 读 `CURRENT_STATUS.md`
3. 读 `tasks/` 中**当前任务卡**（九字段）
4. 查 `MODULE_DEPENDENCIES.md` 确定**直接**依赖
5. 只读相关源码（定义位置见 `DATA_MODEL.md` / `MODULE_DEPENDENCIES.md`）
6. 不重复读无关历史文档，不重新分析已验证且未变化的模块
7. 文档与代码冲突 → 以代码为准，顺手修文档

## 4. 验证状态口径（不允许含糊）

| 标记 | 含义 | 允许的表述 |
|---|---|---|
| **已验证** | 本次或最近一次真实执行命令，有退出码/测试数/迁移结果 | 「实测 339 passed」并附命令 |
| **未验证** | 未执行过，或只有设计文档 | 明确写「未验证」，不得写「已完成」 |
| **已实现未验证** | 代码在盘但未跑测试/未跑迁移 | 写明缺哪一步验证 |
| **跳过** | 测试被 skip | 必须记录原因（venv 依赖 / 环境） |

绿灯只证明判据通过，不证明语义正确；汇报必须带命令与计数。

## 5. 当前一句话状态

> M1–M5.6 全部实现并验证，工作区 HEAD `f302002`（M5.3–M5.5 总结与推送）+ M5.6 未提交变更；当前处于 **M5.6 世界演化引擎已交付、等待人工验收** 的状态，不得自动启动 M5.7。详见 `CURRENT_STATUS.md`。

## 6. 本目录的边界

- 这里**不**复制源码、不重述 `docs/` 详版内容、不逐任务流水账。
- 本文件与 `CURRENT_STATUS.md` 保持一页纸量级，避免成为新的上下文负担。
- 任务完成后必须更新 `CURRENT_STATUS.md` + `CHANGELOG.md` + 受影响的架构/模块索引，并输出交接报告（格式见 `DEVELOPMENT_RULES.md` §5）。
