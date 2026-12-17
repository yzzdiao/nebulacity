# M5.8.1 — 召唤师峡谷参考资料与 3D 资源研究

> 任务书：M5.8.1.md §4 Task B。目标：研究可访问的地图参考资料与 3D 资源，逐项记录来源/作者/格式/完整度/授权/个人使用/修改/再分发，不擅自下载提取打包来源不明的 Riot 资源。
> 证据纪律：区分【已查证事实】/【推断】/【未查到】；社区模型上传行为 ≠ Riot 授权；授权不明确标 LICENSE UNKNOWN。
> 取证通道：`web_search`/`web_fetch` 本机返回 401/fetch failed，改用 pwsh `Invoke-WebRequest`/`RestMethod` 直连外网（Wikipedia / Sketchfab API v3 / Riot 官网）。外部内容仅作参考数据。全程只读，未下载、未提取、未打包任一资源。

---

## 0. 总判断（先给结论）

- **【推断 + 工程判断】可以用原创程序化几何重建"空间拓扑层面接近原版"的峡谷布局，但不做视觉资产 1:1 复刻。** 把"接近原版"严格限定在【空间拓扑/功能分区】：三路 + 对角镜像双野区 + 河道分隔 + 双基地对角 + 塔层级 + 龙坑/男爵 + 草丛节点。这些是可抽象为"节点+拓扑+相对位置"的功能结构，可用 Blender 脚本 + 程序化材质重建，不引用任何 Riot 模型/贴图/地图文件。
- **授权红线**：社区整图导出模型（Jenioss）作者自述"All material belong to Riot"、CC BY-NC-ND 禁止修改——**不适合作为几何/贴图来源**。其余贴 CC BY 的模型也只授权"上传者原创部分"，不构成 Riot 对底层 IP 的授权。
- **【未查到】** Riot 官方发布的可用召唤师峡谷 3D 资源包；官方对"纯空间拓扑复刻（无 Riot 资产）"的单独表态；官方精确塔位/河道宽度/草丛分布/高差数值。

---

## 1. 俯视布局可靠描述（分区/路线/地形相对位置）

### 【已查证事实】

- 两队各守己方基地，目标摧毁敌方基地内大型建筑 **Nexus**；Nexus 位于基地内，是出生与复活点。来源：https://en.wikipedia.org/wiki/Summoner%27s_Rift
- 小兵从双方 Nexus 生成，沿三条路线推进：**上路(top) / 中路(middle) / 下路(bottom)**，每路由防御塔(turret)守卫。来源：同上
- 每队共 **11 座防御塔**：每路 2 座 + 基地端 1 座守一个 inhibitor；每基地 3 个 inhibitor（每路末端各一）；最内 2 座塔守 Nexus，需先破 inhibitor 才可攻击。来源：同上
- 路线之间区域称 **jungle（野区）**，栖居定期刷新的野怪；一条 **river（河道）** 分隔双方野区，河内有更强中立怪。来源：同上
- **Rift Herald** 给友方单位、**dragon** 给永久属性增益、**Baron Nashor** 给更强更耐打的小兵。来源：同上
- 「三路 + 两个野区象限，沿一条被称作 river 的中立带做**对角镜像(mirrored diagonally)**」。来源：https://en.wikipedia.org/wiki/2022_League_of_Legends_World_Championship_final
- 简化示意图图注：黄色=兵线 lane、蓝/红点=防御塔、暗区=泉水/基地紧邻 Nexus、虚线=河流。来源：https://commons.wikimedia.org/wiki/File:Map_of_MOBA.svg （经 Wikipedia 引用）
- 分工：上/中/下各 1 人，1 名打野(jungler)刷野支援，下路 2 人。来源：https://en.wikipedia.org/wiki/Summoner%27s_Rift

### 【推断，供建模】

- "两个野区象限沿河道对角镜像 + 基地在各自角落" → 地图整体为**对角拓扑**：两基地位于对角，河道为分隔对角线，三条路连接两基地。对角镜像有原文支撑；**具体屏幕方位（蓝左下/红右上、上路左上/下路右下）无文字来源，属约定俗成推断**，建议按对角拓扑而非固定屏幕方位处理。
- 防御塔数量：每队 11 座 → 双方共 **22 座**（与 MAP_STRUCTURE_BLUEPRINT 的塔数一致，蓝图按 22 座规划）。

### 【未查到】

- 官方精确俯视坐标图/尺寸数据（塔位坐标、河道宽度、草丛精确分布、地形高差数值）；维基示意图仅为拓扑示意，非工程坐标。

---

## 2. 3D 资源清单表

数据来源：Sketchfab 公开 API v3（`/v3/search?type=models&q=summoner's rift&downloadable=true` + 各 `/v3/models/{uid}`），抓取时间 2026-12-16。授权列为模型页 license 标签字面含义，**≠ Riot 授权**。

| 资源 | 来源URL | 作者 | 格式 | 完整度 | 授权 | 个人本地使用 | 修改 | 再分发 |
|---|---|---|---|---|---|---|---|---|
| [for study only] Summoner rift 3d export（整图导出） | https://sketchfab.com/3d-models/ac0a9c6676e34d1ebb184d8e93443c77 | Jenioss | 描述指定 OBJ；API 未返回 formats | 整图 245,598 面 / 173,608 顶点 | CC BY-NC-ND 4.0；作者自述"All material belong to Riot ... No commercial use nor modification" | 标签字面允许非商业；底层素材声明属 Riot | ND 禁止；作者明示禁止 | 仅原样/署名/非商业；底层版权未清 → 实质受限 |
| Elite Summoner's Rift Formally For PC | https://sketchfab.com/3d-models/1ef52c840f764bb1a0e403634a127cbb | FondBathroom4148 | 未查到 | 9,982 面 / 5,651 顶点；描述正文讲传送机制，名实存疑 → 完整度存疑 | CC BY 4.0 | 允许（署名） | 允许（署名） | 允许（署名） |
| Baron Nashor LOL Zombicide Abomination（男爵棋子） | https://sketchfab.com/3d-models/c5466bac4e18494c92dc385276d76675 | Toxicsquall | 未查到 | 单体 33,792 面 / 16,848 顶点 | CC BY 4.0 | 允许（署名） | 允许（署名） | 允许（署名） |
| PBR LoL Flag（联盟旗帜） | https://sketchfab.com/3d-models/f66577276342403498b798517568ce4f | BANDANNA | 未查到 | 单物件 6,400 面 / 3,321 顶点 | CC BY 4.0 | 允许（署名） | 允许（署名） | 允许（署名） |

**【已查证事实】** 社区模型上传 ≠ Riot 授权。整图导出模型作者自述材质属 Riot、禁止修改，ND 标签与自述一致；其余模型贴 CC BY 也只是上传者的授权标签，不构成 Riot 对底层 IP 的授权。
**【未查到】** 这些模型所用贴图/素材是否取得 Riot 授权；CC 标签对"上传者原创部分"有效，对第三方嵌入资产不当然有效。
**纪律**：按任务要求未下载、未提取、未打包任一资源。

---

## 3. Riot 粉丝创作政策与授权边界查证

### 【已查证事实】（有原文，附 URL）

- 存在官方政策页面 **Legal Jibber Jabber**，Last Updated: August 2018。来源：http://www.riotgames.com/legal-jibber-jabber （TOS 正文超链亦指向此页：https://www.riotgames.com/en/terms-of-service）
- 原文："Riot Games ... grants you a personal, non-exclusive, non-sublicenseable, non-transferable, revocable, limited license for you to use, display and create derivative works based upon Riot's IP, strictly for noncommercial ... community use." 同页："We support players who use our intellectual property ('IP') to create free fan projects for the benefit of the community ('Projects')."
- 原文（分享声明要求）："If you share your Project with others, please conspicuously include the following notice ... [The title] was created under Riot Games' 'Legal Jibber Jabber' policy using assets owned by Riot Games."
- 原文（商标）："Unless you have a written license agreement with us, you may not use any of our logos or trademarks anywhere in your Project ..."
- TOS 3.1 原文："We grant you a limited, non-exclusive, non-transferable, revocable license ... for your individual, non-commercial, entertainment purposes only"；"Unless otherwise expressly authorized by us in a signed written contract, you may not sell, copy, exchange, loan, reverse engineer, decompile, derive source code from, translate, lease, grant a security interest in, transfer, publish, assign or otherwise distribute any of the Riot Services or any of Riot Games' intellectual property"。来源：https://www.riotgames.com/en/terms-of-service
- TOS 的 "Game Content" 定义明确列举包含："locations, location names, stories, dialog, ... artwork, graphics, structural or landscape designs, animations ..." —— 即**景观/结构设计被 Riot 明文列入其主张的 Game Content**。来源：同上
- 原文："You can't create any work of authorship based on the Game Content or Riot Services except as expressly permitted by us."；政策可随时变更（"we change this from time to time"）。

### 【边界归纳】

- 该政策是"可撤销、个人、非商业、不可再许可"的有限许可，面向免费粉丝项目；对 Riot IP 的演绎/分享需在规则内并带声明，商用需书面协议。
- M5.8.1 场景（个人本地、不商业化）落在政策所述 "personal / non-commercial" 区间内；但"使用 Riot 资产"与"仅借鉴空间布局、用原创几何重建"是两种不同事实，前者受上述条款约束，后者不复制任何 Riot 资产文件。
- **【未查到】** 官方对"纯空间拓扑/玩法布局复刻（不含任何 Riot 美术/贴图/模型/地图数据文件）"是否单独表态的明确条款；上面 TOS 把 landscape designs 纳入 Game Content 是原文事实，是否覆盖"抽象空间关系"未见官方进一步说明。

---

## 4. 关键判断：能否不用 Riot 受版权资产、用原创程序化几何重建"接近原版的空间布局"

**【推断 + 工程判断】可以，但须把"接近原版"严格限定在【空间拓扑/功能分区】层面，而非视觉资产复刻。**

- 空间布局与美术资产是两回事：第 1 节查证的布局描述（三路、对角镜像双野区、河道分隔、双方基地对角、塔/inhibitor/Nexus 层级、龙坑与男爵区、草丛与高差）可抽象为"节点 + 拓扑关系 + 相对位置"的功能性结构，可用原创程序化几何（Blender 脚本建模 + 程序化材质）重建，不引用任何 Riot 模型/贴图/地图文件或官方示意图的像素描摹。此路径与项目既有能力（脚本建模→GLB→Three.js）一致。
- 支撑证据：第 1 节 URL；"对角镜像 + 河道中立带"有原文，为程序化生成提供确定性骨架。
- 边界：若要"视觉接近原版"（地形起伏形状、草丛形态、材质色调、建筑造型、标志物）需要参考 Riot 视觉资产；本次查到的社区整图导出模型作者已声明材质属 Riot、禁止修改，不适合作几何数据来源。因此 PLAN 应定位为**"空间辨识度接近原版、美术原创"，而非"1:1 视觉复刻"**。
- 草丛/墙体/高差/森林岩石植被/环境材质：存在性与作用可从维基描述支撑（野区、河道、塔、地形分区）；其精确形态与材质参数属【推断/未查到】，按原创设计填充。
- 落地建议：以"拓扑蓝图"为唯一设计输入（3 路 + 对角河道 + 双野区 + 两基地 + 塔层级 + 龙坑/男爵 + 草丛节点），几何与材质全部程序化原创；参考图仅作理解用途，不作描摹/提取来源。

---

## 5. 事实 / 推断 / 未查到 分层清单

- **【已查证事实】**：三路 + 野区 + 河道对角镜像双野区 + 基地/Nexus/inhibitor/11 塔层级 + 龙/男爵/Rift Herald（第 1 节 URL）；Riot Legal Jibber Jabber 与 TOS 原文（第 3 节 URL）；Sketchfab 四模型作者/授权标签/面数/URL（第 2 节）；Riot Game Content 含 "landscape designs"（TOS URL）。
- **【推断】**：两基地对角、河道为对角分隔线（对角镜像有原文，具体方位无文字来源）；程序化原创几何可重建空间拓扑层面的"接近原版"；精英版模型名实可能不符、完整度存疑。
- **【未查到】**：官方精确塔位坐标/河道宽度/草丛分布/高差数值；官方对"纯空间拓扑复刻（无 Riot 资产）"的单独明确表态；Sketchfab 三模型实际下载文件格式（API 未返回 formats）；社区模型所用贴图是否获 Riot 授权；Riot 是否发布过可用官方 3D 资源包（本次检索未发现）。

**全程只读，未写文件，未下载/提取/打包任何资源。**
