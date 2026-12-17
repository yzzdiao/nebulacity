# references/summoners-rift — 当前召唤师峡谷重建资料库

> 基准日期：2026-12-16 · 版本：DDragon 16.24.1 / Patch 26.24 · 资料库：references/summoners-rift
> 证据分级：A=Riot 官方或当前实机 / B=可验证版本可靠第三方 / C=社区或版本不明。C 级不得作关键结构唯一依据。
## 1. 这个目录是什么

这是 M5.8 地图重建过程的**唯一视觉与结构参考依据**，不是图片堆放处。它被组织为「可核查来源记录 + 结构化分析 + 机器清单」三层：

- `version/`：版本锚点。BASE_MAP 与 SEASONAL_VARIANTS 分离，基准日之后的更新不得静默混入。
- `official/`：官方/镜像来源索引与 14 字段 source-records。
- `map-overview/`、`regions/`、`structures/`、`environment/`、`materials/`、`lighting/`、`seasonal/`：分类参考位。当前**零图片本体**，全部为 link-only + 文字结构证据。
- `analysis/`：六份结构分析文档，供 M5.8.2 直接消费。
- `manifests/`：四个 JSON 清单与自动检查程序 `check_references.py`。

## 2. 使用纪律（硬性）

1. **link-only 是合法状态**：本机 leagueoflegends.com 直连被重写到 lol.qq.com、wiki.leagueoflegends.com 403、官方实机截图无可靠直链。任务书 §4.4 允许只保存原始链接、页面标题、截图说明与区域分析。**目录里的 README 说明"该位置应放什么"，不代表图片已经存在。**
2. **禁止虚构**：不得把搜索引擎缩略图当已验证素材；不得下载、提取、打包 Riot 游戏内部资产；不得把社区整图导出模型（Jenioss，CC BY-NC-ND，作者自述材质属 Riot）当作几何/贴图来源。
3. **MISSING / INFERRED / UNKNOWN_VERSION 三态分开**：完全没有证据=MISSING；有文字推断无直证=INFERRED；版本无法确认=UNKNOWN_VERSION。三者不可互相替代。
4. **C 级不得单独承重**：社区百科只作旁证，关键结构（三路、河道、双基地、塔层级、龙坑/男爵）以 A/B 级为主。
5. **不复制视觉资产**：本项目采用「空间拓扑接近原版、美术原创」。Riot TOS 把 landscape designs 纳入 Game Content，因此只抽象节点与相对关系，几何/材质全部程序化原创。

## 3. 与既有文档的关系

| 既有文档（不覆盖） | 本库对应位置 |
|---|---|
| `CURRENT_VERSION_VERIFICATION.md` | `version/CURRENT_VERSION.md`、`version/VERSION_CONFIDENCE.md` |
| `CURRENT_MAP_REFERENCE_INDEX.md` | `official/source-records/*.json`、`manifests/source-attribution.json` |
| `BASE_MAP_SPECIFICATION.md` / `SEASONAL_VARIANTS_SPECIFICATION.md` | `README.md` §4、`seasonal/winter-map/README.md` |
| `SUMMONERS_RIFT_REFERENCE_RESEARCH.md` | `analysis/asset-breakdown.md`、授权纪律 |
| `MAP_STRUCTURE_BLUEPRINT.md` | `analysis/map-topology.md`、`analysis/coordinate-planning.md` |

## 4. BASE_MAP 与 SEASONAL_VARIANTS（不可混）

- **BASE_MAP**：地形、河道、三路、双基地、野区、防御塔、龙坑、男爵坑、墙体、草丛、植被、地图装饰。永久结构。
- **SEASONAL_VARIANTS**：WINTER_2026（startPatch=26.23，startDate=2026-11-18，through=early 2027，endDate=UNKNOWN_VERSION）、季节植被/材质/装饰、特殊活动视觉。
- 26.24 无冬季结束声明，当前是否仍在冬季期为 **INFERRED**，不得写成官方事实。

## 5. 自动检查

```
python references/summoners-rift/manifests/check_references.py
```
输出三份报告（项目根）：`REFERENCE_COVERAGE_REPORT.md`、`REFERENCE_DUPLICATE_REPORT.md`、`REFERENCE_MISSING_REPORT.md`。检查九项：图片可读、损坏、SHA-256 重复、无来源图片、版本未知关键项、目录分类、悬空索引、未索引图片、重要区域缺参考。
