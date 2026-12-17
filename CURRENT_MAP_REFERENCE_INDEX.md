# CURRENT_MAP_REFERENCE_INDEX — M5.8.1.1 当前地图参考源索引

> 基准日期：2026-12-16。来源优先级按 M5.8.1.1 §1：① Riot 官方当前补丁/dev blog/实机截图；② 官方美术作品/可靠百科；③ 历史截图/社区分析/第三方 3D。
> 本机事实：`leagueoflegends.com` 直连被重写到 `lol.qq.com`（GBK 中文腾讯首页，非正文）；`wiki.leagueoflegends.com` 超时/403；`lol.fandom.com/api.php` 可用（必须带 User-Agent）；Wayback 存档可读取 Riot 官方 dev blog 正文。**索引中的每个 URL 均为实测可访问或实测存档可读，未访问的不写具体 URL。**

## 1. 索引表

| # | 来源 | URL | 优先级 | 版本/日期 | 可作 Blender 建模依据 | 取证状态 |
|---|---|---|---|---|---|---|
| 1 | Riot /dev: Season 2024 Map Changes | https://www.leagueoflegends.com/en-us/news/dev/dev-season-2024-map-changes/ ；正文存档 http://web.archive.org/web/20260523230127id_/https://www.leagueoflegends.com/en-us/news/dev/dev-season-2024-map-changes/ | ① 官方 dev | 2023-11-23（存档页日期） | 是 — 结构布局（历史变更参考） | 直连不可取；Wayback STATUS=200 LEN=167193，含 geometry/Dragon/towers |
| 2 | Riot /dev: 2026 Season One Gameplay Preview | https://www.leagueoflegends.com/en-us/news/dev/dev-2026-season-one-gameplay-preview/ ；正文存档 https://web.archive.org/web/20261106172540id_/https://www.leagueoflegends.com/en-us/news/dev/dev-2026-season-one-gameplay-preview/ | ① 官方 dev | 2025-12-01 | 是 — 机制/中立目标，非几何 | 直连不可取；Wayback STATUS=200 LEN=181624，HAS_DRAGON/TOWERS=True、HAS_GEOMETRY=False |
| 3 | Riot Patch Notes 入口 | https://www.leagueoflegends.com/en-us/news/tags/patch-notes/ | ① 官方入口 | UNKNOWN_VERSION（直连不可取正文） | 仅入口记录 | 本机返回腾讯跳转中间件，不引用正文 |
| 4 | Patch 26.23 notes（Fandom 镜像官方补丁原文） | https://lol.fandom.com/api.php?action=parse&format=json&prop=wikitext&page=Patch%2026.23 | ② Fandom 镜像官方补丁 | 2026-11-18 | 是 — 季节判定（冬季覆盖，非几何） | wikitext LEN=30385，含 Winter Map 章节原文 |
| 5 | Patch 26.24 notes（Fandom 镜像） | https://lol.fandom.com/api.php?action=parse&format=json&prop=wikitext&page=Patch%2026.24 | ② Fandom 镜像官方补丁 | 2026-12-09 | 是 — 当前补丁号锚点/非季节冬图 | wikitext LEN=23275，无 Winter Map/Rift 提及 |
| 6 | DDragon versions.json / realms | https://ddragon.leagueoflegends.com/api/versions.json ；https://ddragon.leagueoflegends.com/realms/na.json | ① 官方静态数据 | 抓取 2026-12-16 | 是 — 版本锁定 | versions_count=505，latest=16.24.1，realm v/dd=16.24.1 |
| 7 | Wikipedia Summoner's Rift | https://en.wikipedia.org/wiki/Summoner%27s_Rift | ② 可靠百科 | 页面最后修订 2023-05-23T14:30:27Z | 是 — 结构清单 | 原文：三路/11 塔/3 inhibitor/野区/河道/龙/男爵/Rift Herald |
| 8 | lol.fandom Summoner's Rift | https://lol.fandom.com/api.php?action=query&prop=extracts&explaintext=1&format=json&titles=Summoner%27s%20Rift | ② 社区百科 | UNKNOWN_VERSION | 是（有限）— 蓝左下/紫右上、三路、斜向河道 | extract LEN=1581 |
| 9 | lol.fandom Tower (Structure) | https://lol.fandom.com/api.php?action=parse&format=json&prop=wikitext&page=Tower%20(Structure) | ② 社区百科 | UNKNOWN_VERSION | 是（有限）— 四类塔层级 | wikitext LEN=59270 |
| 10 | wiki.leagueoflegends.com/en-us/Summoner's Rift | https://wiki.leagueoflegends.com/en-us/Summoner%27s_Rift | ② 官方新百科 | 不可验证 | 否 | 本轮 403/超时，不可取证 |
| 11 | Riot 官方美术团队公开作品 | — | ② | — | 否 | 未取到可访问直链；不编造 URL |
| 12 | 历史版本截图/社区地图分析/第三方 3D | — | ③ | UNKNOWN_VERSION | 否 | 未取证、未下载；授权边界见 SUMMONERS_RIFT_REFERENCE_RESEARCH.md |
| 13 | DDragon CDN 版本新鲜度 | https://ddragon.leagueoflegends.com/cdn/16.24.1/data/en_US/champion.json (HEAD) | ① 官方静态数据 | Last-Modified Tue, 15 Dec 2026 21:29:41 GMT；ETag `d50b4067a4c894225899fd16a7eb13a6` | 是 — 版本新鲜度佐证 | STATUS=200 |

## 2. 可作 Blender 建模依据的判定

- **可用（结构层）**：#1 2024 地图改动 dev blog（结构布局/历史变更参考）、#2 2026 preview（机制/目标，非几何）、#4/#5 补丁页（版本与季节状态）、#6/#13 DDragon（版本锚点）、#7 Wikipedia（三路/塔/inhibitor/野区/河道/中立目标清单）、#8/#9 Fandom（方位/塔层级，社区来源要标）。
- **不可用（视觉描摹/资产）**：#11 官方美术作品未取到直链；#12 社区整图导出模型作者声明材质属 Riot、CC BY-NC-ND 禁改，不是建模数据来源。历史版本截图、第三方 3D 展示按 M5.8.1.1 §4 只能补充空间分析，且版本不可确认写 UNKNOWN_VERSION。
- **建模口径**：结构节点和拓扑从上述来源抽象；几何、材质、植被、环境细节全部原创程序化生成。任何「当前官方实机视觉」主张都缺直证，标 UNKNOWN_VERSION。

## 3. 缺可靠参考的区域

- 精确塔位坐标、河道宽度、墙体高差、草丛精确分布：全部来源均未给量化数据。
- 当前实机俯视图/截图稳定直链：官方入口不可直取，无可靠实机图。
- 2026-12 冬季地图是否仍在生效的明确文字：26.23 说回归且持续到明年初，26.24 无「冬季结束」也无独立章节 → 当前生效状态为推断。
- 官方美术团队公开作品直链：未找到。

## 4. 事实 / 推断 / UNKNOWN 分层

- **已查证事实**：#1/#2 存档正文可读；#4/#5 wikitext 原文；#6/#13 DDragon 实测；#7 Wikipedia 原文与修订时间；#8/#9 Fandom API 原文。
- **推断**：DDragon 16.24.1 ↔ Patch 26.24 命名映射；冬季地图 2026-12 仍生效的可能性；蓝左下/紫右上作为方位约定（Fandom 文字可证，但非官方像素级坐标）。
- **UNKNOWN_VERSION**：官方补丁页直连正文、当前实机截图、全部量化尺寸、新官方百科内容、历史截图具体版本。
