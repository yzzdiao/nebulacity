# REFERENCE_MISSING_REPORT

> 生成时间：2026-12-16T23:43:19+08:00（自动检查，勿手改）

## 自动检查发现的差异

| 类别 | 数量 | 明细 |
|---|---|---|
| 不可读图片 | 0 | 无 |
| 损坏图片 | 0 | 无 |
| 悬空索引项 | 0 | 无 |
| 未索引图片 | 0 | 无 |
| 版本未知关键项 | 4 | ['SR_GLOBAL_TOPOLOGY_V2023_001', 'SR_GLOBAL_TOPOLOGY_UNKNOWN_002', 'SR_GLOBAL_TURRETS_UNKNOWN_001', 'SR_GLOBAL_OVERVIEW_UNKNOWN_003'] |
| 区域缺 A/B 参考 | 0 | 无 |

## 登记的缺失（含补救方案）

- [blocker] `official/official-images/` — 未取到 Riot 官方地图实机截图直链；直连被重写到 lol.qq.com → 取得官方公开直链后按 14 字段建 A 级 record；在此之前仅 link-only
- [warn] `official/official-videos/` — 未取到官方地图视频直链 → 只记录 URL/标题，不转存未授权视频
- [blocker] `map-overview/top-down/` — 无当前版本完整俯视图本体 → 用 A 级实机图补齐；不得用社区整图导出
- [warn] `map-overview/isometric/` — 无当前版本斜视图本体 → 同上
- [warn] `map-overview/full-map/` — 无全地图合成图本体 → 同上
- [blocker] `regions/` — 11 个区域全部缺少俯视/斜视/近景/远景实机图，仅有文字结构证据 → 按区域逐项补 A/B 级来源；C 级不得单独承重
- [blocker] `structures/turrets/` — 精确塔位坐标无任何官方量化来源 → M5.8.2 按折线比例插值，全程标 ESTIMATED
- [blocker] `regions/river/` — 河道宽度/水面高度无量化依据 → 按蓝图 ESTIMATED 值建模，内部一致性验收
- [warn] `structures/walls/` — 墙体高差无量化依据 → 同上
- [warn] `environment/bushes/` — 草丛精确分布无来源 → 按路侧/河岸/野区规则程序化布置，标 ESTIMATED
- [blocker] `materials/` — 6 类材质均无当前实机贴图或参数 → 采用原创程序化材质，不复制 Riot 贴图
- [blocker] `lighting/` — 4 类光照均无当前实机参考 → 固定机位/曝光/时段后才做对照；当前不写数值
- [warn] `seasonal/winter-map/` — 冬季实机图与资产清单缺失，当前是否生效为 INFERRED → endDate 保持 UNKNOWN_VERSION；不并入 BASE_MAP
- [info] `official/source-records/` — wiki.leagueoflegends.com 403/超时，正文不可取证 → 保留 URL 指针，内容 MISSING
- [blocker] `official/official-images/` — 索引 #12 历史截图/社区 3D 未取证，整图导出 CC BY-NC-ND 且作者自述材质属 Riot → 禁止下载/提取/打包；只保留授权研究结论
- [info] `official/official-images/` — 索引 #11 Riot 官方美术作品未取到可访问直链 → 不编造 URL；取得后再建 record

## 口径

MISSING = 完全无证据；INFERRED = 有文字推断无直证；UNKNOWN_VERSION = 版本不明。三者不可互换。link-only 记录属合法状态，不因缺图片本体单独判为 BLOCKED；已下载图须通过魔数+结束标记校验。
