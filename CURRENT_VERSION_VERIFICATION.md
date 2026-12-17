# CURRENT_VERSION_VERIFICATION — M5.8.1.1 当前正式服版本核验

> 基准日期：2026-12-16（Asia/Shanghai）。目标：锁定 2026-12 当前正式服 Summoner's Rift 版本与季节状态，只研究不建模。
> 证据纪律：实测/原文优先；官方页本机直连被重写到腾讯中国站，官方正文改走 Wayback 存档；社区镜像须标层级；不可确认写 UNKNOWN_VERSION。

## 0. 结论（先给结果）

- **版本锚点（官方静态数据实测）**：Data Dragon `versions.json` 最新 = **16.24.1**；`realms/na.json` 的 `v=16.24.1`、`dd=16.24.1`。抓取 2026-12-16。这是当前客户端/正式服可核验的官方静态数据版本。
- **补丁号锚点（社区镜像官方补丁原文）**：Fandom 补丁页最高正式补丁 = **Patch 26.24**，页面头部 `date=2026-12-09`，teaser=`Welcome to the last patch of 2026!`。`16.24.1 ↔ 26.24` 是命名映射**推断**（年份后两位偏移命名），不是官方明示的同号字段。
- **季节状态**：**当前存在冬季地图覆盖（SEASONAL_VARIANTS），但它不是 BASE_MAP。** Patch 26.23（2026-11-18）官方补丁原文明确「the Winter Map's back」「remain in the Shop through the Winter Map being on early next year」；Patch 26.24 wikitext 无 Winter Map 章节，但也没有「冬季结束」文字。结论：**冬季地图自 26.23 回归，官方明确持续到 2027 年初，故当前 26.24 仍在冬季地图期（VERIFIED=起始与持续到明年初；精确结束日期 UNKNOWN）。具体积雪/冰河/装饰资产清单未查到 → 视觉细节 UNKNOWN_VERSION**，建模时冬季只能作为可关闭覆盖层。
- **版本混用风险**：存在（DDragon 16.x 客户端号 / Fandom 26.x 补丁号 / 2024 与 2026 dev blog 历史结构说明三套坐标），必须在文档中并列标注，不合并成单一「官方补丁号」。

## 1. 取证通道与失败记录

| 通道 | 结果 | 证据 |
|---|---|---|
| `web_search` / `web_fetch` | 本机 401 / fetch failed | 本轮实测不可用，降级 pwsh |
| `leagueoflegends.com` 官方页直连 | **不可直取**：响应头 `X-Middleware-Rewrite: https://lol.qq.com/`，返回 GBK 中文腾讯首页 3307B | 多 URL 一致；不引用其正文 |
| Wayback 存档 | **可取**：两条官方 dev blog 正文均 STATUS=200 | 2024 map changes LEN=167193；2026 preview LEN=181624；本轮复验 `HAS_GEOMETRY=True/False`、`HAS_DRAGON=True`、`HAS_TOWERS=True` |
| `wiki.leagueoflegends.com/en-us/api.php` | 超时 / 403 | 新官方百科本轮不可取证 |
| `lol.fandom.com/api.php` | 可用，**必须带 User-Agent** | extract/wikitext/parse 均可取 |
| Data Dragon CDN | 可用 | versions.json / realms/na.json / cdn champion.json HEAD 200 |

## 2. 九项当前版本核验（任务书 §2）

### 2.1 当前最新正式服补丁

| 项 | 值 | 来源 | 日期 |
|---|---|---|---|
| 客户端/静态数据版本 | **16.24.1** | https://ddragon.leagueoflegends.com/api/versions.json ；https://ddragon.leagueoflegends.com/realms/na.json | 抓取 2026-12-16 |
| 补丁页 | **Patch 26.24** | https://lol.fandom.com/api.php?action=parse&format=json&prop=wikitext&page=Patch%2026.24 | 页面 date=2026-12-09 |
| 上一补丁 | Patch 26.23 | 同上 API `page=Patch%2026.23` | date=2026-11-18 |
| 版本链佐证 | versions.json 共 505 项，Top12：16.24.1,16.23.1,16.22.1,16.21.1,16.20.1,16.19.1,16.18.1,16.17.1,16.16.1,16.15.1,16.14.1,16.13.1 | Data Dragon | 2026-12-16 |
| CDN 新鲜度 | `cdn/16.24.1/data/en_US/champion.json` HEAD 200；Last-Modified Tue, 15 Dec 2026 21:29:41 GMT；ETag `d50b4067a4c894225899fd16a7eb13a6` | Data Dragon CDN | 2026-12-16 |

**判定**：当前正式服版本基准锁定为 **16.24.1（客户端）/ Patch 26.24（补丁页）**，映射为推断需随文档标注。

### 2.2 当前 Summoner's Rift 地图状态

- Patch 26.24 wikitext 有 `== Classic ==` 与多项 Summoner's Rift 平衡改动，无地图几何重做章节；2026 Season One Gameplay Preview（2025-12-01，Wayback 存档）原文「we're making some changes to major neutral objectives, towers, and minions」，未提地图几何重做。
- **判定**：BASE_MAP 结构沿用 2024 地图改动后的形态 + 2026 机制调整，无 26.24 当期结构性重做证据。

### 2.3 蓝红基地布局

- lol.fandom Summoner's Rift extract 原文：「Blue Team on the bottom-left corner, and the Purple Team on the top-right corner」。紫色即红方基地的历史用语。
- **判定**：蓝方左下、红/紫方右上来自**社区百科**。可用作布局方向依据，标来源层级；不作官方原文。

### 2.4 三条线路

- Wikipedia Summoner's Rift（页面最后修订 2023-05-23）原文：「advance ... along three lanes guarded by turrets: top, middle, and bottom」。
- Fandom 同页 extract：「battle down one of three different lanes」。
- **判定**：VERIFIED — top / middle / bottom 三路为永久基础结构。

### 2.5 河道与两侧野区

- Wikipedia：「The regions in between the lanes are known as the 'jungle' ... Another, more powerful class of monster resides within the river that separates each team's jungle.」
- Fandom：「the river halving the map diagonally, and the jungle between the lanes」。
- Riot 2024 dev blog 存档原文：「we adjusted the geometry in the jungle」「add a lot of new interest to Dragon and Baron fights」。
- **判定**：VERIFIED — 斜向河道分隔双野区为永久基础结构；季节积雪/冰冻仅覆盖外观。

### 2.6 龙坑、男爵坑

- Wikipedia：dragon 给永久属性增益，Baron Nashor 给更强小兵；Rift Herald 作为中立目标。
- Riot 2024 dev blog：`Dragon pit walls` / `Dragon and Baron fights` 有原文；2026 preview：epic monsters (grubs/dragons/Baron) 机制调整。
- **判定**：VERIFIED 结构存在；精确坑位尺寸与墙体几何无可靠数值 → UNKNOWN_VERSION。

### 2.7 防御塔、基地建筑

- Wikipedia：「Each team has 11 turrets... Every lane features two turrets in the lane, with a third at the end protecting the base and one of the three inhibitors. The last two turrets guard the Nexus...」；「Each team's base contains three 'inhibitors'」。
- Fandom Tower (Structure) wikitext（LEN=59270）：「There are 11 turrets per team on Summoner's Rift.」并分 Outer / Inner / Inhibitor / Nexus Turrets 四类。
- **判定**：VERIFIED — 每队 11 塔、3 inhibitor、Nexus、四类塔层级为永久基础结构。

### 2.8 地形、墙体、草丛、植被

- Riot 2024 dev blog 存档原文涉及 top/bot 不对称、Dragon pit walls、tri brush、center of river brush、jungle geometry；明确「we adjusted the geometry in the jungle」。
- Wikipedia/Fandom 只支撑野区/河道/草丛存在性，未给精确分布与高差。
- **判定**：结构存在 VERIFIED；精确塔位坐标/河道宽度/草丛分布/墙体高差 **UNKNOWN_VERSION**（无可靠量化来源）。

### 2.9 当前季节性视觉变化

- Patch 26.23 wikitext 官方补丁原文（Fandom 镜像）：「It's winter ... that means the Winter Map's back, y'all!」「those skins will remain in the Shop through the Winter Map being on early next year」；TOC 有独立 `Winter Map` 章节；patch teaser `Winter map returns`。
- Patch 26.24（2026-12-09）wikitext LEN=23275，无 `Winter Map` / `Winter Rift` 提及（5 处 winter/snow 命中全部是皮肤或 Arena snowball bugfix）；无「冬季结束」文字。
- 26.22（2026-11-04）无 winter map/rift 提及；26.23 回归；26.24 无独立章节但皮肤继续。
- **判定**：WINTER_VARIANT 自 26.23 回归，官方原文明确持续到「early next year」→ **当前 26.24（2026-12-09）仍在冬季地图期，VERIFIED**。但具体积雪/冰河/节日装饰资产清单与精确结束日期未查到 → **视觉细节 UNKNOWN_VERSION / 结束日期 UNKNOWN**。不可并入 BASE_MAP。Riot 官方 patch notes 页本机直连不可取，实机截图/录屏未取得稳定直链 → UNKNOWN_VERSION。

## 3. 版本一致性结论

| 字段 | 锁定值 | 类型 |
|---|---|---|
| `CLIENT_DATA_VERSION` | 16.24.1 | 实测官方静态数据 |
| `PATCH_LABEL` | 26.24 | 社区镜像官方补丁页 |
| `PATCH_DATE` | 2026-12-09 | Fandom wikitext 原文 |
| `SEASONAL_STATE` | Winter Map active since 26.23, documented through early 2027; current 26.24 in winter period | 26.23 官方原文 + 持续声明 |
| `STRUCTURE_ERA` | 2024 map changes 后的结构 + 2026 机制调整 | 历史官方 dev blog |
| `POSITION_QUANTITY` | UNKNOWN_VERSION | 未查到官方量化数据 |
| `CAPTURE_DATE` | 2026-12-16 | 本轮取证 |

## 4. 七问关联

本文件回答 M5.8.1.1 §6 的第 1、2 问；第 3、4 问见 `BASE_MAP_SPECIFICATION.md` / `SEASONAL_VARIANTS_SPECIFICATION.md`；第 5 问见 `CURRENT_MAP_REFERENCE_INDEX.md`；第 6、7 问见 `VERSION_CONSISTENCY_REPORT.md`。
