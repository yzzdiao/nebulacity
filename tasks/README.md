# tasks/ — 任务驱动开发索引

> **职责**：任务的唯一入口。每次任务开始只读「当前任务卡」，不读全部。
> 模板见 `_TEMPLATE.md`；按里程碑分子目录；交接报告放 `handoffs/`。

---

## 1. 目录结构

```
tasks/
├── README.md              ← 本文件（索引 + 用法）
├── _TEMPLATE.md           ← 九字段任务卡模板（复制后填写）
├── handoffs/
│   └── _HANDOFF_TEMPLATE.md  ← 七项交接报告模板
└── M5.3/                  ← M5.3 拆分任务卡（11 张，见 TASKS.md）
```

## 2. 任务卡九字段（缺一不可）

`task_id` · `task_goal` · `scope` · `input_dependencies` · `relevant_files` · `expected_output` · `acceptance_criteria` · `test_plan` · `risk_level`

## 3. 用法（对应 DEVELOPMENT_RULES.md §1）

1. 读 `PROJECT_BRAIN.md` → `CURRENT_STATUS.md` → **当前任务卡**（本目录）
2. 查 `MODULE_DEPENDENCIES.md` 定直接依赖 → 只读相关源码
3. 按 `test_plan` 跑三档测试（说明为什么跑）
4. 完成后写 `handoffs/<task_id>.md`，并回写 `CURRENT_STATUS.md` + `CHANGELOG.md`
5. 下一任务**直接读交接报告**，不重审全项目

## 4. 任务清单

| 里程碑 | 状态 | 任务卡位置 | 拆分粒度 |
|---|---|---|---|
| M5.1 | 已完成（见 handoffs 或阶段交付文档） | `../M5.1-DESIGN.md` | — |
| M5.2 | 已完成 | `../M5.2-DELIVERY.md` | — |
| M5.3 | 未开始，已拆分 11 张卡 | `M5.3/TASKS.md` | 布局引擎各模块独立 |

## 5. 拆分原则（硬规则）

- 任务尽量独立；涉及大量互不相关功能 → 自动拆分（M5.3 已按 §4–§14 拆 11 张）。
- 不为省上下文把需独立验证的模块强行合并。
- 每张卡 `scope` 只写本任务边界；跨任务依赖写进 `input_dependencies`，不把别人的活塞进来。
