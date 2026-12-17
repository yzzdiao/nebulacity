# REFERENCE_COVERAGE_REPORT

> 生成时间：2026-12-16T23:43:19+08:00（自动检查，勿手改）

| 指标 | 值 |
|---|---|
| source records | 11 |
| 图片本体 | 24 |
| A / B / C | 5 / 3 / 3 |
| 区域覆盖（A/B 级） | 11/11 = 100.0% |
| 未覆盖区域 | 无 |
| 版本未知关键项 | 4 |

## 解读

图片本体已含真实下载图 + link-only 记录；link-only 仍属合法状态（任务书 §4.4），不是损坏。覆盖率只统计 A/B 级结构来源；C 级社区条目不计入承重覆盖。图片数按实际本体统计，每图登记见 `manifests/reference-index.json`。

未覆盖区域全部来自 `manifests/missing-references.json`，补救方案见 `REFERENCE_MISSING_REPORT.md`。
