# NEBULA CITY · M2 面试答辩材料

> 用途：把当前交付拆成「做了什么 / 设计思想 / 全栈架构 / 技术难点 / 面试话术」五段，可直接口述。
> 口径：只写已验证的事实；静态展示与未接入部分单独标注，不冒充已实现。

---

## 0. 一句话定位

NEBULA CITY 是一个**把 AI 全栈知识点编码到 3D 空间里的记忆宫殿**：中央核心塔 + 四个知识城区 + 33 栋建筑，每栋建筑挂一组知识节点；点击建筑可聚焦、查看详情、进入内部空间查看知识点。它同时是「空间记忆法」的可交互载体和前端 3D 工程练习。

---

## 1. 当前做了什么

### M1.1 城市底图（已交付）
- 程序化生成 33 栋建筑：1 中央塔（236u）+ 4 区 × 8 栋，五类建筑组件。
- 场景：平台、路网、天空桥、轨道环、灯柱、漂浮碎片、深空背景。
- 后处理：Bloom + Vignette + SMAA；ACESFilmic 色调映射。
- HUD：品牌区、城区面板、图例、状态栏；四档画质自适应。
- 验证：headless Chrome + CDP 真实渲染、点击命中、镜头控制、无错误。

### M2 交互与产品 UI（本轮交付）
1. **建筑交互**：每栋唯一 `id / name / type / districtId / description / knowledgeNodeIds / masteryStatus`；点击 → 识别 ID → 地面光圈 + 上升扫描环 → 镜头平滑聚焦 → 右侧详情面板；点击空白取消。
2. **城区导航**：四区点击定位、镜头平滑移动、该区建筑高亮、城区介绍卡、RESTORE CITY VIEW 回全景。
3. **详情面板**：名称 / 城区 / 类型 / 简介 / 知识点列表 / 学习状态 / 进入建筑。
4. **室内空间**：程序化中央知识核心（旋转 + 三层轨道环）+ 多个悬浮知识交互点 + 点击开知识详情 + 返回城市。
5. **UI 优化**：面板收起、知识弹层、室内 HUD、小屏与矮屏适配。

数据规模：4 城区、33 建筑、65 个静态知识节点。

---

## 2. 设计思想（六条，答辩可直接列）

### 2.1 数据驱动，渲染层零业务常量
`types/city.ts` 定义 `BuildingSpec / KnowledgeNode / DistrictMeta`；`cityData.ts` 程序化生成全部实例；渲染层 `engine/**` 只接收 props。新增建筑类型只需在 `REGISTRY` 登记一个组件。
**为什么**：避免"数据散落在组件里"，让点击识别、详情、室内节点共用同一个 ID。

### 2.2 单一真源 SceneFocus
`SceneFocus = city | district | building` 一个联合类型同时驱动四件事：镜头目标、选中高亮、面板内容、室内场景。
**为什么**：不用四个独立 state 互相打架；连续点击、退出室内、恢复全景都只改一个源，状态不会分叉。

### 2.3 命令式镜头 + 单调递增 seq
`CameraCommand{seq, position, target}`；`CameraRig` 收到新 seq 时从**当前相机位置**重新起算，动画期禁用 OrbitControls，结束后恢复。
**为什么**：连续点击不同建筑时，旧动画不能再往相机写值，否则会出现跳回起点、target 漂移。seq 保证每次点击都是新命令，可任意打断。

### 2.4 强调层级三态，选中不只是改颜色
`Emphasis = none | district | selected`。选中用地面双层能量光圈 + 沿塔身上升的扫描环；城区聚焦用弱底盘 + 弱环。
**为什么**：3D 场景里单纯变色在远距离和发光建筑上几乎看不出来，需要几何级、运动级的反馈。

### 2.5 契约先行，不伪造功能
知识节点数据明确写"静态展示，不含学习进度写入"；`masteryStatus` 是展示值。先把接口留在 data 层，将来接后端只替换数据来源，不动渲染。
**为什么**：面试时最忌讳把 mock 说成已接入；也避免后面接真实系统时全链路返工。

### 2.6 验收先行，证据分层
先写可测量验收项（点击 ID、镜头 target、面板字段、console error、截图），再用 CDP 在真实浏览器里逐条取证。区分「构建通过 / 可交互 / 视觉真实 / 端到端」四个层级。

---

## 3. 全栈架构思想

### 3.1 五层结构

| 层 | 文件 | 职责 |
|---|---|---|
| 契约层 | `src/types/city.ts` | 类型定义，跨层唯一语言 |
| 数据层 | `src/data/cityData.ts` `knowledge.ts` `rng.ts` | 确定性程序化生成 + 静态知识目录 |
| 引擎层 | `src/engine/**` | 场景装配、镜头编排、建筑注册表、室内、性能分档、对象池 |
| UI 层 | `src/ui/**` | React DOM HUD：面板、详情、弹层、状态栏 |
| 验证层 | `.shots/verify-m2.mjs` | CDP 端到端脚本 + 截图 + 报告 |

### 3.2 端到端数据流（面试画在白板上的那条线）

```
click BuildingInstance(id)
  → SceneCanvas 用 id 查 ALL_BUILDINGS 得 spec
  → App.handleSelect：setFocus({kind:'building',spec}) + issue(focusBuilding(seq,spec))
  → 三个消费者同时响应：
       CameraRig  → 移动相机与 OrbitControls.target
       emphasisFor → 该建筑 selected、同区 district
       Inspector  → 读 spec 渲染详情
  → 点知识点 → activeNodeId → findKnowledgeNode → KnowledgeDetail
  → 进入建筑 → viewMode='interior' → InteriorScene 渲染同一 spec 的 knowledgeNodeIds
```

**架构要点**：一个事件，三个消费者，靠同一个 `focus` 对齐。这就是"契约决定行为"。

### 3.3 "全栈"视角的诚实说法
本项目本身是**前端 3D 可视化 + 静态数据**，没有后端。但它按全栈思路设计：契约先行、数据/渲染/控制分离、状态机编排、可观测性（DEV 钩子 + CDP）、性能治理。若要接入真实知识库和进度系统，替换 `data/knowledge.ts` 与 `masteryStatus` 的数据来源即可，UI 和引擎不用改——这就是"先保接口，再替换资产"。

---

## 4. 技术难度细节（八个真问题）

### 4.1 可中断镜头动画
难点在三方协作：React 状态、`useFrame` 帧循环、OrbitControls 内部阻尼。解法是 seq 版本控制 + `fromPos.fromTarget` 每命令重取当前值 + `easeInOutCubic` + 动画期 `controls.enabled=false` + 结束恢复 `autoRotate` 偏好。验证方式是 CDP 读 `window.__NEBULA_CAMERA__`（DEV-only 钩子）看 seq 与 animating。

### 4.2 相机距离被 clamp
小楼高度低，`focusBuilding` 原 distance 下限 74，低于城市模式 `OrbitControls.minDistance=110`，导致镜头被拉回、target 漂移。改为 `max(130, height*1.6)`。这是"参数看似合理但被另一个组件的约束吃掉"的典型坑。

### 4.3 室内场景三处视觉修复
- 镜头从 `[0,9.6,34]` 退到 `[0,15,52]`，`maxDistance` 110，核心装置完整入画；
- 地板从 `mat.ground` 换 `mat.bodyDark`——强光下原材质过曝成纯白；
- 删掉横贯画面的顶金属环，栅格柱外移（半径 28）并压低，避免前景遮挡；
- `<Html zIndexRange={[4,0]}>` 防止 3D 标签盖住知识弹窗（弹层 z-index 20）。

### 4.4 确定性程序化生成
`mulberry32(seedBase + hashString(districtId))` 生成四区 8 栋的排布、尺寸、知识节点偏移。不用 `Math.random()`，保证两次运行布局一致、验收可复现。

### 4.5 性能分档与"辨伪"
四档 `high/medium/low/minimal` 控制 DPR、阴影贴图尺寸、后处理、装饰层；连续两次 <40fps 降档、>58fps 升档。
**关键判断**：HUD 的 `DRAW=1 / TRIS=0K` 不是真实几何量——EffectComposer 用 `useFrame(priority=1)` 接管渲染，`gl.info.autoReset=true` 在帧间重置计数，采样时机落在后处理最后一个 pass。SwiftShader 下 FPS 1–3 也不代表真实 GPU。这两项不作为验收硬指标。

### 4.6 Headless WebGL 验证
没有 Playwright 包时，用 Node 全局 WebSocket 直连 Chrome CDP：`Runtime/Log/Page.enable` → `Page.navigate` → 派发 mousePressed/Released → 读 Inspector DOM → `Page.captureScreenshot`。同时采集 console error 和 page error。证明"真的渲染 + 真的可交互"，而不是只截一张图。

### 4.7 点击拾取与对象池
`BuildingInstance` 的 group 带 `userData={buildingId, kind}`，点击 `stopPropagation` 后上报 id；几何体与材质通过 `GeometryPool / MaterialPool` 复用，33 栋建筑不各建一份资源。组件 `memo` 包裹，React 状态更新不重建几何。

### 4.8 知识状态不伪造
`KnowledgeDetail` 底部明确写"静态知识展示 · 学习进度系统尚未接入"。宁可少宣称，不把演示数据包装成产品能力。

---

## 5. 面试细节

### 5.1 90 秒口述版（问题—约束—方案—取舍—结果）

> "我做一个叫 NEBULA CITY 的 3D 知识记忆宫殿，把 AI 全栈知识点挂到城市建筑的坐标上。
> 问题是抽象知识难记，而且多数 3D demo 只能看不能交互。
> 约束是保留已有视觉、不能重建项目、还要能在低性能环境验证。
> 方案上我先定类型契约，把建筑数据和渲染彻底分开；用一个 `SceneFocus` 联合类型做单一真源，同时驱动镜头、高亮和面板；镜头做成带递增序号的命令，从当前位置起算，所以连续点击能随时打断；选中反馈用地面光圈加上升扫描环，不只是换颜色。
> 取舍是我没有接后端，学习状态明确标成静态展示——先把接口留在数据层，后面换数据源不用改引擎。
> 结果：33 栋建筑、4 个城区、65 个知识节点全部可交互；typecheck 和 build 通过；用 CDP 在真实浏览器跑了 10 项端到端验收，包括连点、进出室内、刷新恢复，控制台和页面错误都是 0。"

### 5.2 高频追问与答法

**Q：为什么用一个状态机而不是多个 state？**
A：多个 state 会产生组合爆炸和不一致窗口——镜头到了 A 楼、面板还显示 B 楼。联合类型让非法状态在编译期就表达不出来，三个消费者同源派生。

**Q：连续点击怎么保证镜头不乱？**
A：命令带 seq，新命令覆盖旧命令；动画起点每次取当前相机位置而非初始位置；动画期禁用 OrbitControls 防止用户拖动和程序写入打架；结束恢复控制。

**Q：为什么高亮要做几何效果，不直接改材质？**
A：发光建筑本身就很亮，改色在 Bloom 下几乎不可见；地面光圈和上升扫描环提供运动和空间位置信息，远距离也能识别。

**Q：R3F 性能怎么治理？**
A：对象池复用几何材质、组件 memo、四档 DPR/阴影/后处理、自适应降档、`AdaptiveDpr`。同时要能辨伪——后处理会重置 `gl.info`，HUD 计数偏低，不能拿它当真实 draw call。

**Q：怎么证明不是截图摆拍？**
A：CDP 脚本真实派发点击、读 DOM 里的建筑 ID、读 DEV 钩子的相机 seq 和 target、采集 console/page error，再截图。每一步都有结构化报告 `m2-report.json`。

**Q：如果接真实后端你怎么扩展？**
A：`data/knowledge.ts` 和 `BuildingSpec.masteryStatus` 改为 API 来源；`findKnowledgeNode` 换成异步查询并在 UI 层加加载/失败态；引擎层不动，因为渲染只消费 props。

**Q：最难的地方是什么？**
A：不是建模，是"状态一致性"和"证据可信度"。状态一致性靠单一真源 + seq 命令；证据可信度靠端到端 CDP 验证，而不是看构建过关就说做完了。

### 5.3 可量化指标（答辩可用）
- 33 栋建筑 / 4 城区 / 65 知识节点 / 5 类建筑组件
- 10 项端到端验收全过，`CONSOLE_ERRORS []`、`PAGE_ERRORS []`
- `pnpm run typecheck` 通过；`pnpm run build` 通过（chunk 1.19 MB 仅体积提示）
- 0 个 git commit（遵守用户约定）

### 5.4 主动说明的局限
- SwiftShader 软件渲染下 FPS 低，不代表真实 GPU；
- HUD `DRAW/TRIS` 采样偏差沿用 M1.1 记录；
- 室内标签在近距离会重叠；
- 知识学习状态为静态展示，无后端持久化；
- 本项目是前端 3D 可视化，不是完整全栈应用——讲它时强调架构思想，不夸大服务范围。

---

## 6. 交付物与证据路径

- 交付记录：`M2-DELIVERY.md`
- 验证脚本：`apps/web/.shots/verify-m2.mjs`
- 验证报告：`apps/web/.shots/m2-report.json`
- 截图：`apps/web/.shots/m2-01-overview.png` ～ `m2-06-reload.png`
- 核心源码：`apps/web/src/App.tsx`、`src/engine/camera/{CameraRig,focus}.tsx/ts`、`src/engine/SceneCanvas.tsx`、`src/types/city.ts`、`src/data/{cityData,knowledge}.ts`
