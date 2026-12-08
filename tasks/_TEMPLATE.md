# TASK: `<task_id>`

> 复制本文件到对应里程碑目录并填写。**九字段缺一不可**。任务完成后另写 `handoffs/<task_id>.md`。

- **task_id**: `M5.3-01`（格式：里程碑-序号）
- **task_goal**: 一句话，只写本任务要交付什么
- **scope**:
  - 包含：（明确本任务改哪些模块）
  - 不包含：（明确不碰什么，防止范围蔓延）
- **input_dependencies**: 上游任务 / 只读契约 / 数据表（写清版本或文档位置）
- **relevant_files**: 具体路径清单（只列需要读/改的，查 `MODULE_DEPENDENCIES.md`）
- **expected_output**: 文件与可观测产物（代码、测试、文档、migration）
- **acceptance_criteria**:
  1. （可验证的判据，不用「完成即可」）
  2. （数值/命令/计数要具体）
- **test_plan**:
  - Quick Check：`<命令>` — 为什么跑
  - Module Check：`<命令>` — 为什么跑
  - Full Audit：`<命令>` — 为什么跑（仅跨模块/持久化任务）
- **risk_level**: `low` / `medium` / `high`（high 必须写风险来源与回滚点）

---

## 交接报告（完成后另存 `handoffs/<task_id>.md`）

七项：完成内容 / 修改文件 / API 变化 / 数据模型变化 / 测试结果 / 未解决问题 / 下一任务所需上下文。
模板见 `handoffs/_HANDOFF_TEMPLATE.md`。
