# BASE_MAP_SPECIFICATION — M5.8.1.1 永久基础地图规格

> 基准日期：2026-12-16。本文件只定义 BASE_MAP：地形、道路、建筑、野区、河道与固定环境资产的**结构层级**；不含季节覆盖。
> 硬规则：季节积雪/冰冻/装饰不得进入本层；量化尺寸无可靠来源 → UNKNOWN_VERSION，不得声称官方数值；几何与材质全部原创程序化生成。

## 1. BASE_MAP 判定原则

- 能跨季节稳定存在的结构与功能分区进入 BASE_MAP。
- 官方 dev blog 反复调整的地形结构（2024 map changes）属 BASE_MAP 布局变更，而非季节覆盖。
- 任何季节天气/节庆装饰一律归 `SEASONAL_VARIANTS`。
- 参考源只提供「节点 + 拓扑关系 + 相对位置」；具体米制坐标、宽度、高差、草丛分布没有可靠来源，标 UNKNOWN_VERSION，建模时由原创程序化规则填充。

## 2. 结构清单（VERIFIED）

### 2.1 宏观布局

| 元素 | 规格 | 来源层级 |
|---|---|---|
| 基地 | 双基地对角分布；蓝方在左下、紫/红方在右上 | Fandom 社区百科（方位）；Wikipedia（双基地） |
| 线路 | top / middle / bottom 三路，由防御塔守卫 | Wikipedia（可靠百科） |
| 河道 | 斜向分割地图，分隔双方野区；内含更强中立怪 | Wikipedia + Fandom |
| 野区 | 三路之间的区域，双方各一象限，栖居野怪 | Wikipedia + Fandom |
| 中立目标 | Rift Herald、dragons（永久增益）、Baron Nashor | Wikipedia |

### 2.2 建筑与塔层级

| 元素 | 规格 | 来源 |
|---|---|---|
| Nexus | 每基地核心建筑，出生与复活点，胜利目标 | Wikipedia |
| Inhibitor | 每队 3 个，每路末端各一 | Wikipedia |
| 防御塔 | 每队 11 座（双方共 22）；四类：Outer / Inner / Inhibitor / Nexus | Wikipedia + Fandom Tower (Structure) |
| 塔层级规则 | 每路 2 座线上塔 + 1 座守 inhibitor；最后 2 座守 Nexus，需先破 inhibitor 才能攻击 | Wikipedia |

### 2.3 地形与固定环境

| 元素 | 规格 | 来源 |
|---|---|---|
| 地形 | 有地形起伏、墙体、草丛；2024 官方 dev blog 调整过 jungle geometry、Dragon pit walls、tri brush、center of river brush、top/bot 不对称 | Riot 2024 map changes dev blog（存档） |
| 龙坑 / 男爵坑 | 结构存在，位于河道/野区关键节点；具体坑位与墙体形状为 UNKNOWN_VERSION | Wikipedia + 2024 dev blog |
| 植被 / 草丛 | 存在性 VERIFIED；精确分布 UNKNOWN_VERSION | Wikipedia + 2024 dev blog |
| 泉水 / 基地内部 | 每方 Nexus 旁有 fountain；结构存在 VERIFIED | Wikipedia |

## 3. 不属于 BASE_MAP 的元素（必须排除）

- 冬季积雪、冰冻河流、雪人/节日装饰、冬季天空色调与冬季光照 → `SEASONAL_VARIANTS`。
- 临时纹理、特殊环境粒子、限定活动装饰 → `SEASONAL_VARIANTS`。
- 社区整图导出模型的几何/贴图 → 不属于任何层，禁止引入。
- 精确像素级描摹、Riot 模型、Riot 贴图 → 禁止。

## 4. 版本与口径

| 字段 | 值 |
|---|---|
| 结构基准 | 2024 map changes 后结构 + 2026 机制调整；Patch 26.24（2026-12-09）未见当期结构重做 |
| 版本锚点 | DDragon 16.24.1（官方静态数据）/ Patch 26.24（社区镜像） |
| 量化坐标 | UNKNOWN_VERSION：塔位坐标、河道宽度、草丛分布、墙体高差 |
| 建模表达 | 原创程序化几何 + 原创程序化材质；只抽象拓扑与相对位置 |

## 5. 对后续 Phase 的约束

1. 后续建模先构造 BASE_MAP 拓扑，再叠加可选季节层；不得反过来。
2. 蓝左下/红右上按 Fandom 文字约定实现，但不作为官方像素级坐标。
3. 所有量化尺寸由原创设计决定，文档中禁止写成「官方数值」。
4. 塔数、inhibitor 数、三路、斜向河道、双野区、龙/男爵/Herald 必须可在结构清单中逐项验收。
5. 季节层关闭时，BASE_MAP 必须仍完整可读、可导航。
