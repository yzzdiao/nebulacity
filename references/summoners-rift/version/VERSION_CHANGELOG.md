# 版本变更流水

> 基准日期：2026-12-16 · 版本：DDragon 16.24.1 / Patch 26.24 · 资料库：references/summoners-rift
> 证据分级：A=Riot 官方或当前实机 / B=可验证版本可靠第三方 / C=社区或版本不明。C 级不得作关键结构唯一依据。
| 日期 | 事件 | 证据 | 对 BASE_MAP 的影响 |
|---|---|---|---|
| 2023-11-23 | Season 2024 Map Changes（Wayback 存档 LEN=167193，含 geometry/Dragon/towers） | SR_GLOBAL_OVERVIEW_V2024_001 | 历史结构变更参考；不直接当当前几何 |
| 2025-12-01 | 2026 Season One Gameplay Preview（LEN=181624，HAS_GEOMETRY=False） | SR_GLOBAL_MECHANICS_V2026_001 | 仅机制/中立目标，非几何依据 |
| 2026-11-18 | Patch 26.23：Winter Map 回归 | SR_GLOBAL_SEASONAL_V26_23_001 | 仅 SEASONAL_VARIANTS，不并入 BASE_MAP |
| 2026-12-09 | Patch 26.24：当前补丁锚点 | SR_GLOBAL_PATCHNOTES_V26_24_001 | 无地图几何变更声明 |
| 2026-12-16 | 本库基准锁定（DDragon 16.24.1） | SR_GLOBAL_VERSION_CURRENT_001/_002 | 基准日 |

变更流程：新版本 → 新建 `version/` 版本记录 → 追加本表 → 更新 `CURRENT_VERSION.md` 并保留旧版快照 → 重跑检查脚本。
