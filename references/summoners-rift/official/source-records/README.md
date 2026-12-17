# source-records — 14 字段来源记录

> 基准日期：2026-12-16 · 版本：DDragon 16.24.1 / Patch 26.24 · 资料库：references/summoners-rift
> 证据分级：A=Riot 官方或当前实机 / B=可验证版本可靠第三方 / C=社区或版本不明。C 级不得作关键结构唯一依据。
## schema

每条来源一个 JSON：`SR_{REGION}_{CATEGORY}_{VERSION}_{INDEX}.json`。必填 14 字段：

`reference_id, filename, original_url, source_name, source_type, game_version, map_variant, region, category, purpose, capture_date, confidence, license_or_usage_notes, remarks`

- `filename`：有本体=相对路径；无本体=`LINK_ONLY`。
- `game_version`：具体版本/赛季锚点或 `UNKNOWN_VERSION`。
- `map_variant`：`BASE_MAP` / `WINTER_MAP` / `N/A` / `UNKNOWN`。
- `confidence`：A / B / C（定义见根 README）。
- 无 `original_url` 不建 record → 进 `missing-references.json`。

## 命名

`SR_{REGION}_{CATEGORY}_{VERSION}_{INDEX}`，INDEX 三位数字。例：`SR_RIVER_TERRAIN_CURRENT_001`。

## 当前记录

11 条（均有实测 URL）：5 条 A、3 条 B、3 条 C。索引 #11（官方美术作品，无直链）与 #12（历史截图/社区 3D，未取证且授权受限）不建 record，进 MISSING。
