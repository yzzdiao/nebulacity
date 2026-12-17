# 资产拆分分析

> 基准日期：2026-12-16 · 版本：DDragon 16.24.1 / Patch 26.24 · 资料库：references/summoners-rift
> 证据分级：A=Riot 官方或当前实机 / B=可验证版本可靠第三方 / C=社区或版本不明。C 级不得作关键结构唯一依据。
## 资源授权结论（已查证，不重做）

| 资源 | 授权 | 可用性 |
|---|---|---|
| Jenioss Summoner rift 3d export（整图 245,598 面） | CC BY-NC-ND 4.0，作者自述材质属 Riot | **禁用**：ND 禁改、底层版权未清 |
| Elite Summoner's Rift Formally For PC（9,982 面） | CC BY 4.0 | 名实存疑，不作几何依据 |
| Baron Nashor 棋子（33,792 面） | CC BY 4.0 | 单物件，非地图结构 |
| PBR LoL Flag（6,400 面） | CC BY 4.0 | 单物件；商标使用受限 |

Riot Legal Jibber Jabber：个人非商业可撤销有限许可；分享须带声明；无书面协议不得用 logo/trademark。TOS 把 "structural or landscape designs" 列入 Game Content。

## 工程拆分（14 chunk，来自 MAP_STRUCTURE_BLUEPRINT）

`chunk-terrain-base` / `chunk-river` / `chunk-blue-base` / `chunk-red-base` / `chunk-top-lane` / `chunk-mid-lane` / `chunk-bot-lane` / `chunk-blue-jungle` / `chunk-red-jungle` / `chunk-dragon-pit` / `chunk-baron-pit` / `chunk-walls` / `chunk-skyline` / `data-instances`（JSON）。

三角面量级为规划预算（NOT MEASURED）：地形 ~130k、基地各 ~20k、草/树/岩走 Instancing。重复件不进 GLB 主块；业务挂点不写进模型。
