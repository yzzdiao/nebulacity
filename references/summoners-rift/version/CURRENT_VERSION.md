# 当前版本锚点

> 基准日期：2026-12-16 · 版本：DDragon 16.24.1 / Patch 26.24 · 资料库：references/summoners-rift
> 证据分级：A=Riot 官方或当前实机 / B=可验证版本可靠第三方 / C=社区或版本不明。C 级不得作关键结构唯一依据。
## 双口径（不可互相替代）

| 口径 | 值 | 来源 | 用途 |
|---|---|---|---|
| 数据版本 | **16.24.1** | DDragon `api/versions.json` / `realms/na.json`，抓取 2026-12-16 | 静态数据 CDN 路径、版本新鲜度 |
| 玩家补丁号 | **Patch 26.24** | Fandom 镜像官方补丁原文，2026-12-09 | 补丁/季节判定 |

「16.24.1 ↔ 26.24」是**推断映射**（命名规则不同），不是官方逐字声明。

## 季节状态

- Patch 26.23（2026-11-18）：Winter Map 回归，原文 "through the Winter Map being on early next year"。
- Patch 26.24（2026-12-09）：无 Winter Map/Rift 章节，5 处 winter/snow 均为皮肤或 Arena snowball 修复；赛季结束公告为 2027-01-06 23:59。
- **结论**：2026-12-16 冬季地图状态 = **INFERRED（likely active）**；结束精确日期 = **UNKNOWN_VERSION**。

## 版本变更的硬规则

基准日（2026-12-16）之后的更新不得静默修改本库。新补丁出现时新建版本记录，并在 `VERSION_CHANGELOG.md` 追加，不覆盖本文件。
