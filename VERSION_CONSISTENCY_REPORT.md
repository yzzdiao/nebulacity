# VERSION_CONSISTENCY_REPORT — M5.8.1.1 版本一致性报告

> 基准日期：2026-12-16。任务：按 M5.8.1.1 §4 规则核验版本混用风险，并回答 §6 第 6、7 问。
> 核心纪律：实测 > 原文存档 > 社区镜像 > 推断；不可确认写 UNKNOWN_VERSION，不把训练印象当官方当前版本。

## 0. 结论

- **存在不同版本资料并存，但已按层级分离，不构成不可控混用。**
- 当前正式服基准锁定双口径：DDragon **16.24.1**（官方静态数据）/ Patch **26.24**（2026-12-09，Fandom 镜像官方补丁页）。二者是同一时点的两套编号，映射为推断，不合并成一个「官方补丁号」。
- 当前视觉处于 **Winter Map** 季节期（起 Patch 26.23，官方声明持续到 2027 年初），冬季层归 `SEASONAL_VARIANTS`；BASE_MAP 以 2024 map changes 后的结构 + 2026 机制调整为基准。
- 参考源只有结构/版本/季节判定可用；**任何视觉细节、量化坐标、当前实机截图都缺可靠直证**，标 UNKNOWN_VERSION，不用于「官方当前视觉」主张。

## 1. 版本一致性规则逐条核验（任务书 §4）

| 规则 | 核验结果 | 证据 |
|---|---|---|
| 当前正式服版本为主要视觉基准 | 已锁定双口径：16.24.1 / Patch 26.24 | DDragon versions/realms；Fandom Patch 26.24 date=2026-12-09 |
| 不允许混合不同版本的基地和野区模型 | 未引入任何 Riot 模型；BASE_MAP 抽象仅用 2024 结构说明 + 2026 机制预览交叉校验；季节层独立 | 2024/2026 官方 dev blog Wayback 存档；BASE_MAP_SPECIFICATION.md |
| 历史地图只允许用于补充空间分析 | 2023 发布 2024 map changes、2025 发布 2026 preview 均标历史日期与用途，未用于当前视觉声称 | CURRENT_MAP_REFERENCE_INDEX.md |
| 无法确认版本的图片必须标 UNKNOWN_VERSION | 本轮未使用任何未定版本图片；官方实机截图未取得，标 UNKNOWN_VERSION；社区整图模型未下载 | CURRENT_MAP_REFERENCE_INDEX.md §3 |
| 无法确认的视觉细节不得声称官方当前版本 | 冬季积雪/冰河/装饰细节、量化塔位/河道宽度/高差全部标 UNKNOWN_VERSION | SEASONAL_VARIANTS_SPECIFICATION.md / BASE_MAP_SPECIFICATION.md |

## 2. 七问完整回答（任务书 §6）

### Q1 当前正式服地图的准确版本是什么？

- 补丁说明口径：**Patch 26.24**，日期 2026-12-09（Fandom 镜像官方补丁页 wikitext）。
- 客户端资源口径：**16.24.1**（Data Dragon `versions.json` 首项；`realms/na.json` 的 `v/dd=16.24.1`；抓取 2026-12-16）。
- 关系：`16.24.1 ≈ Patch 26.24` 为命名映射**推断**，两套编号并列保留。

### Q2 当前视觉是否包含临时季节效果？

- **是。**冬季地图自 Patch 26.23（2026-11-18）回归，官方原文「the Winter Map's back」「through the Winter Map being on early next year」。当前 26.24 仍在冬季地图期内。
- 精确结束日期 UNKNOWN；具体雪/冰/装饰资产清单 UNKNOWN_VERSION。

### Q3 哪些地图元素属于永久基础结构？

- 双基地对角、蓝左下/紫右上（方位为社区百科）、Nexus、每队 3 inhibitor、每队 11 塔（Outer/Inner/Inhibitor/Nexus 四类）、top/middle/bottom 三路、斜向河道、双野区、龙坑、男爵坑、Rift Herald、墙体/草丛/地形起伏（存在性）。
- 逐项依据见 `BASE_MAP_SPECIFICATION.md` §2；精确坐标/宽度/高差为 UNKNOWN_VERSION。

### Q4 哪些属于季节覆盖？

- 冬季积雪、冰冻河道、冬季光照/天空、节日装饰、临时纹理与粒子一律属 `SEASONAL_VARIANTS`。
- 当前季节层元数据：`WINTER_2026`，`startPatch=26.23`、`startDate=2026-11-18`、`through=early 2027`、`endDate=UNKNOWN`、`assetDetail=UNKNOWN_VERSION`。
- 季节层不得改变 BASE_MAP 几何、塔位、河道、野区拓扑与导航。

### Q5 哪些参考图可以作为 Blender 建模依据？

- **结构依据可用**：Riot 2024 map changes dev blog（存档，结构布局历史变更）、2026 Season One preview（机制/目标，非几何）、Wikipedia Summoner's Rift（结构清单）、Fandom Summoner's Rift / Tower (Structure)（方位与塔层级，社区层级）、DDragon（版本锚点）。
- **季节判定可用**：Fandom 镜像 Patch 26.23/26.24 notes 原文。
- **不可作建模/描摹依据**：社区整图导出模型（作者声明材质属 Riot、CC BY-NC-ND 禁改）、版本不可确认图片、第三方 3D 展示、未取到直链的官方美术作品、官方 patch notes 直连腾讯壳。
- 建模口径：抽象拓扑与相对位置，几何与材质全原创程序化生成。

### Q6 哪些区域还缺少可靠参考？

- 精确塔位坐标、河道宽度、墙体高差、草丛精确分布：全部来源未给量化数据。
- 当前实机俯视图/截图稳定直链：官方入口本机不可直取，未取得可靠实机图。
- 冬季地图具体视觉资产清单（雪/冰/装饰/天空）：未查到官方清单。
- 冬季结束精确日期：官方只说 early next year。
- 新官方百科 `wiki.leagueoflegends.com`：403/超时，未取证。
- Riot 官方美术团队公开作品直链：未找到。

### Q7 是否存在不同版本资料混用？

- **存在并存，但无失控混用。**并存的四组：① DDragon 16.x 客户端号 vs Fandom 26.x 补丁号（同点双口径，已并列标注）；② 2023 发布的 2024 map changes（历史结构基准）与 2025 发布的 2026 preview（机制预览）；③ 社区百科方位与官方结构说明；④ Winter Map 季节层与 BASE_MAP 结构层。
- 防护：五份文档按来源层级、版本日期、BASE/SEASONAL 分离标记；未引入 Riot 模型/贴图；版本不明标 UNKNOWN_VERSION。
- 残留风险：2024 地图说明之后的 2025 全年地图几何改动未找到对应 dev blog，BASE_MAP 是否完全等同 2024 版需要后续地图专项复核——这是约束，不是当前结论的否证。

## 3. 交付物交叉引用

- `CURRENT_VERSION_VERIFICATION.md`：版本锚点与 §2 九项核验。
- `CURRENT_MAP_REFERENCE_INDEX.md`：13 项参考源索引与可用性判定。
- `BASE_MAP_SPECIFICATION.md`：永久结构清单与排除项。
- `SEASONAL_VARIANTS_SPECIFICATION.md`：冬季覆盖层与分离契约。
- 本文件：一致性规则与七问回答。
