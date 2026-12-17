# SEASONAL_VARIANTS_SPECIFICATION — M5.8.1.1 季节覆盖规格

> 基准日期：2026-12-16。本文件只定义 SEASONAL_VARIANTS：可开关的季节视觉覆盖层；不进入 BASE_MAP。
> 硬规则：季节层关闭时 BASE_MAP 必须完整；季节层不得改变地图几何、塔位、河道走向、野区拓扑、碰撞与导航。

## 1. 当前季节状态（VERIFIED）

| 项 | 值 | 来源 |
|---|---|---|
| 季节层 | Winter Map（冬季地图） | Patch 26.23 wikitext（Fandom 镜像官方补丁原文） |
| 起始版本 | Patch 26.23，上线 2026-11-18 | 同上 `|date=2026-11-18` |
| 官方持续声明 | 「Those skins will remain in the Shop through the Winter Map being on early next year」 | 26.23 Winter Map 章节原文 |
| 当前判定 | 当前 26.24（2026-12-09）仍在冬季地图期 | 官方持续声明 + 26.24 无结束文字 |
| 精确结束日期 | UNKNOWN（官方只说 early next year） | — |
| 具体视觉资产清单 | UNKNOWN_VERSION（积雪/冰冻河流/节日装饰的具体形态未查到官方清单） | — |

## 2. 可进入 SEASONAL_VARIANTS 的类别（概念层，不虚构具体资产）

| 类别 | 是否允许 | 约束 |
|---|---|---|
| 地表积雪 / 霜冻覆盖 | 允许 | 只作为材质/薄覆盖，**不改地形高差与碰撞** |
| 河道冰冻 / 冰面视觉 | 允许 | 只改材质与反射，河道几何不变 |
| 节日装饰（非官方具体造型） | 允许但标原创 | 不得声称是官方当前 Winter Map 具体资产 |
| 冬季天空/光照色调 | 允许 | 可与 `PerfGovernor` 档位并存，不破坏曝光基准 |
| 冬季粒子（雪） | 允许 | 受性能预算约束，可整体关闭 |
| Riot 官方冬季贴图/模型/地图文件 | **禁止** | 授权边界见 `SUMMONERS_RIFT_REFERENCE_RESEARCH.md` |
| 改变塔位、道路宽度、河道位置、野区拓扑 | **禁止** | 季节不得破坏基础几何 |

## 3. 与 BASE_MAP 的分离契约

```
BASE_MAP (永久结构)
  ├─ 双基地 / Nexus / Inhibitor / 22 塔层级
  ├─ 三路 / 斜向河道 / 双野区 / 龙坑 / 男爵坑 / Rift Herald
  └─ 墙体 / 草丛 / 地形起伏（结构层，量化尺寸原创）

SEASONAL_VARIANTS (可开关外观)
  └─ WINTER_2026 (start=26.23, through=early 2027)
       ├─ snow_overlay (材质薄层)
       ├─ frozen_river (材质替换)
       ├─ winter_lighting (色调/曝光覆盖)
       └─ optional_festival_decor (原创造型，标 UNKNOWN_VERSION)
```

- `seasonalEnabled=false` 时必须只渲染 BASE_MAP。
- `seasonalEnabled=true` 时按当前版本决定挂载 `WINTER_2026`；不得把冬季状态写进 BASE_MAP 文件。
- 季节层不得新增/删除碰撞体、不得移动任何业务节点（知识节点 ID 与建筑业务 ID 保持不变）。
- 季节层切换必须可回退，不触发全场景重建（复用 M5.4 增量装配能力）。

## 4. 版本一致性

- 冬季层元数据必须记录：`startPatch=26.23`、`startDate=2026-11-18`、`through="early 2027"`、`endDate=UNKNOWN`、`assetDetail=UNKNOWN_VERSION`。
- 不得把历史冬季截图当作 26.24 官方美术事实；版本不可确认的图标 UNKNOWN_VERSION。
- 具体积雪/冰河/装饰造型由原创程序化规则决定，文档不得写成「官方资产复刻」。

## 5. 验收判据

1. 关闭季节层后，BASE_MAP 结构清单逐项可读（BASE_MAP_SPECIFICATION §2）。
2. 开启/关闭季节层前后，塔位、河道、野区拓扑与导航坐标完全一致。
3. 季节层所有视觉元素集中在独立层，不散落到 BASE_MAP 节点。
4. 任一季节元素可单独关闭且无残留。
5. 文档中所有冬季具体资产描述均带 UNKNOWN_VERSION 或「原创」标记。
