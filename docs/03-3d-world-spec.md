# NEBULA CITY · 3D 世界设计规范

> 目标：**电影级可探索知识宇宙，同时是一台能跑 50fps 的机器**。
> 所有资产模块化复用，所有布局程序化生成，LLM 不产出任何几何。

---

## 1. 世界尺度与坐标系统

### 1.1 单位

| 概念 | 单位 | 说明 |
|---|---|---|
| 1 unit (u) | ≈ 1 米 | 与 Blender 一致 |
| 建筑基准高 | 8u | 一栋 3 层小楼 |
| 城市半径 | 60–90u | 由节点数决定：`R = 22 + 1.6*sqrt(n)*4` |
| 星球半径 | 1200u | 仅作背景，不承载行走 |
| 相机近/远 | 0.1 / 2000 | |

### 1.2 坐标约定

- 右手系，**Y 轴向上**（Three.js 默认），Blender 导出时 `+Y up` 已勾选
- 城市平面 = XZ 平面；原点 = 城市中心
- 所有对象 transform 最终量化到 **0.5u 网格**（避免浮点抖动引起的 z-fighting）
- 旋转统一欧拉 XYZ，单位弧度；只允许 0 / 90° 倍数 + 黄金角偏移

### 1.3 三层世界

| 层 | 内容 | 相机距离 | 加载 |
|---|---|---|---|
| L0 星系 | 星云、星球、城市光点 | 800–1500u | 常驻，极低模 |
| L1 城市 | 建筑群、道路、分区 | 12–120u | 进入城市加载 |
| L2 房间 | 知识体、记忆物、室内 | 2–10u | 进入房间加载 |

**切换即卸载**：L1→L2 时城市建筑降级为 `low` 档远景（保留在视野外，用于穿门时的连续感），房间资产加载完毕后城市子树 `visible=false`。

---

## 2. L0：宇宙背景与星球

### 2.1 星空

| 元素 | 实现 |
|---|---|
| 远景星点 | 单个 `Points`，8000 顶点，`PointsMaterial` size 1.2，sizeAttenuation false；贴在半径 900 的球面内 |
| 星云 | 3 层半透明平面（billboard），噪声贴图，蓝紫，缓慢自转（0.002 rad/s） |
| 近景尘埃 | 200 个 `Points`，在相机前 60u 内，随相机平移产生视差 |

**性能**：星点与尘埃合计 1 个 draw call（合并到一个 Points）。星云 3 个 draw call。

### 2.2 星球

```
Geometry: SphereGeometry(radius=6, 64, 64)   // 城市级视距下
Material:
  base: 深蓝黑 (#0a1226)，带程序化城市灯火贴图（canvas 生成，不用外部贴图）
  atmosphere: 额外一层 sphere(6.6)，背面渲染，Fresnel 着色器
  emissive: 火点带（夜间侧）
```

大气着色器（关键视觉）：
```glsl
// 简化版 Fresnel 边缘光
float f = pow(1.0 - dot(normalize(vNormal), viewDir), 3.0);
gl_FragColor = vec4(ionColor, f * 0.85);
```

### 2.3 城市热点（星球上的光点）

- 每个城市一个 `Sprite`（发光点），scale 随相机距离反比缩放（保持屏幕尺寸恒定）
- hover → DOM 标签（城市名 + 掌握度环）
- 数量上限 12，超过则在星球另一面时隐藏（点积判定）

---

## 3. L1：AI Engineering Planet（首个星球）

### 3.1 星球视觉身份

| 属性 | 值 |
|---|---|
| 名称 | AI Engineering Planet |
| 主色 | 深蓝 `#0a1226` + 紫辉 `#6f42f5` |
| 大气色 | 青蓝 `#34e0c8` → 透明 |
| 环带 | 无（一期不加行星环，避免抢焦点） |
| 特征 | 表面有网格状"文明光带"（程序化噪声） |

一期只有这一个星球。`worlds.planet` 字段预留多星球。

---

## 4. L1：Agent City

### 4.1 城市总体构图

```
                    ┌─ 外圈：远景建筑剪影（不可交互，instanced）
                    │
        ┌───────────┴────────────┐
        │   District 5           │
        │      ╱╲                │
        │  D4  ╱  ╲   D1          │  ← 分区沿黄金角螺旋排布
        │     ╱    ╲              │
        │  D3 ╲    ╱  D2          │
        │      ╲  ╱               │
        └───────╲╱────────┘
              主干道环
```

- 6–8 个 district，按 domain 数量决定
- 中心留白（半径 8u 的广场，一期放"城市核心"地标，象征目标本身）
- 外围一圈远景剪影建筑（instanced，100 个，不可交互）——**这是让城市"看起来像城市"的关键，成本极低**

### 4.2 District 分区

| 属性 | 规格 |
|---|---|
| 形状 | 不规则多边形（Voronoi 边界裁切），footprint 面积 ∝ 节点数 |
| 地面 | 半透明色块（域色 8% 不透明度）+ 网格线（1u 间距，极淡） |
| 边界 | 光墙：高 2u，`doubleSide`，additive，opacity 0.06，边缘 0.25 |
| 地面文字 | 3D 平面贴图（canvas 生成文本次），平铺在地面，大字 5u 高 |
| 域色映射 | `domain` hash → 从 8 色域色板取色（见 4.6） |

### 4.3 建筑系统（核心复用机制）

#### Archetype 表（一期 5 种，够用）

| archetype | 用途 | 难度 | 三角面 | GLB 大小 | 参数化 |
|---|---|---|---|---|---|
| `bld.block` | 基础楼（入门概念） | 1-2 | ~1.2k | 180KB | 层数 2-5、窗格密度、屋顶类型 |
| `bld.lab` | 实验楼（实践概念） | 3-4 | ~2.4k | 320KB | 塔冠高度、侧翼数量、玻璃比例 |
| `bld.core` | 核心塔（架构判断） | 5 | ~3.6k | 420KB | 天线高度、环数量、发光带层数 |
| `bld.archive` | 档案馆（参考资料密集） | 任意 | ~1.8k | 240KB | 书架密度（视觉） |
| `bld.bridge` | 连接体（跨域节点） | 任意 | ~900 | 150KB | 跨度、高度 |

> 5 个模型 × 参数化 = 视觉上看起来有 20+ 种建筑。**这是"模块化资产"的核心。**

#### 参数化机制（不改 GLB，只改 transform + 材质 + 子对象开关）

```ts
type BuildingParams = {
  floors: number;          // bld.block: 2-5
  crown: 'none'|'spire'|'ring';
  glass_ratio: number;     // 0..1，控制玻璃材质占用面
  emissive_strips: number; // 0-4 条发光带
  roof_type: 'flat'|'dome'|'antenna';
  wings: 0|1|2;            // bld.lab 侧翼
  palette: 'cold'|'warm'|'neutral';
};
```

实现方式：
- GLB 内预置多个可切换子节点（`crown_spire`, `crown_ring`, `wings_l`, `wings_r`），通过 `object.visible` 开关
- `floors` 通过 `scale.y` 拉伸（材质 UV 会拉伸 → 用 triplanar 材质或在 GLB 内做 3–5 层变体，一期选后者：`block_2f`, `block_3f`, `block_5f` 三个变体，避免 UV 拉伸）
- `glass_ratio` 通过两套材质（实墙/玻璃）按 parameter 切换

**结论**：GLB 内做「变体子节点」，运行时只开关，不重建几何。

#### 尺寸公式

```
h   = 4 + 10 * importance + 1.5 * difficulty
w   = 5 + 3 * importance
footprint = w × w
```

`importance` 由 `relate` 阶段的入度/出度计算：`importance = clamp(0.3 + 0.7 * normalized_degree, 0, 1)`

#### 视觉编码（状态）

| 状态 | 建筑表现 |
|---|---|
| locked | 材质去饱和 60%，无 emissive，外包一层极淡的灰蓝雾（`fog` 局部） |
| available | 边缘光开启（rim light 材质层），入口光柱（cone，additive） |
| in_progress | 窗格 emissive 琥珀，顶部旋转环（`crown_ring` 转动 0.3 rad/s） |
| mastered | 紫辉 + Bloom，高度 +8%（scale.y 动画 0.6s），顶部悬浮光环（torus 旋转） |

**状态切换是动画，不是瞬变**：材质 emissive 强度 lerp 0.8s；scale.y 用 spring。

### 4.4 道路系统（= 依赖关系）

#### 道路类型

| 类型 | 来源 | 宽度 | 材质 |
|---|---|---|---|
| 主干道 | `prerequisite` 边（跨 district） | 1.6u | 深色沥青 + 流动光带 |
| 区内路 | `prerequisite` 边（同 district） | 1.2u | 同上 |
| 支路 | `related` 边 | 0.6u | 细线，无光带，低透明度 |
| 环路 | 算法生成（district 外环） | 1.4u | 仅装饰，连接主干道，不成网 |

#### 道路几何

```ts
// 两点间生成带曲率的道路
const curve = new THREE.CatmullRomCurve3([
  from, from.clone().add(midOffset), mid, mid.clone().add(midOffset2), to
]);
// 沿曲线挤出平面条带（不走 TubeGeometry，省面）
const geo = extrudeRibbon(curve, width, segments=24, y=0.06);
```
- 抬高 0.06u 避免与地面 z-fighting
- 交汇处用圆形平台（radius = width × 1.6）遮盖接缝

#### 流动光带（方向感）

```glsl
// 沿 U 方向流动的条纹
float flow = fract(vUv.x * 3.0 - uTime * 0.35);
float band = smoothstep(0.85, 1.0, flow);
gl_FragColor = vec4(ionColor, band * 0.9);
```
- 方向：`from → to`，即「先学 → 后学」
- 速度 0.35 u/s，低亮度（opacity 0.55），不抢建筑
- **只需 1 个 ShaderMaterial + 顶点 UV 烘焙**，全城道路合批为 1–3 个 mesh

### 4.5 记忆物（Artifact）

| kind | 几何 | 语义 | 位置 |
|---|---|---|---|
| `cube` | 0.6u 立方，内部有符号 | 核心定义 | 建筑入口正前 1.2u，悬浮 1.5u |
| `shard` | 三棱锥 | 易错点 | 入口左侧 1.8u |
| `orb` | 0.5u 球 | 类比/直觉 | 入口右侧 1.8u |
| `tablet` | 0.8×0.1×0.5 板 | 原文引文 | 入口上方 3u，倾斜 15° |
| `ring` | 0.9u 环 | 关联关系 | 环绕建筑底部，缓慢旋转 |

- 所有 artifact 共用一套材质（玻璃 + 内部 emissive），**共 5 个 GLB，全城 instanced**
- 悬浮动画：`y += sin(t*0.8 + phase) * 0.08`
- 点击进入对应房间并定位到对应段落

### 4.6 域色板（8 色，低饱和但可分辨）

| # | 名称 | HEX | 用于 |
|---|---|---|---|
| 1 | 离子青 | `#34e0c8` | tool-use |
| 2 | 等离子紫 | `#8f6bff` | context-engineering |
| 3 | 深空蓝 | `#4a6fd0` | agent-loop |
| 4 | 星尘金 | `#ffb84d` | evaluation |
| 5 | 极光绿 | `#5ee39a` | rag |
| 6 | 脉冲红 | `#ff6b7a` | memory |
| 7 | 铅灰蓝 | `#7f93b8` | 其他/默认 |
| 8 | 靛紫 | `#c084fc` | 备用 |

分配规则：`index = hash(domain) % 8`，保证同域恒同色。

### 4.7 光照方案（决定"电影感"）

三光源 + 环境：

| 光源 | 类型 | 参数 | 作用 |
|---|---|---|---|
| Key | DirectionalLight | 冷白 `#cfe0ff`，intensity 1.6，castShadow，shadow.mapSize 2048，范围 ±80u | 主光，长阴影 |
| Fill | HemisphereLight | sky `#1a2a4d`, ground `#050810`，0.55 | 环境补光，防死黑 |
| Rim | DirectionalLight | 紫 `#8f6bff`，0.8，无阴影，从背面 | 轮廓分离（电影感关键） |
| Accent | 每区 2-3 个 PointLight | 域色，intensity 8-15，distance 20 | 局部发光点缀 |

**阴影纪律**：只有 Key 光投影；只有建筑投影（记忆物/道路不投影）。shadow.mapSize 按档位 2048→1024→0。

### 4.8 大气与雾

```ts
scene.fog = new THREE.FogExp2(0x070b16, 0.0075);
```
- 密度 0.0075：80u 处物体约 45% 雾化，产生纵深
- 低档位改为线性雾（便宜）
- 雾色与天空色一致，避免"灰幕"

### 4.9 后处理（档位化）

| 效果 | high | medium | low |
|---|---|---|---|
| Bloom | ✓ (strength .55, radius .6, threshold .82) | ✓ (strength .35) | ✗ |
| Vignette | ✓ | ✓ | ✗ |
| SMAA | ✓ | ✗（用 MSAA 4x） | ✗ |
| 色差 | 极轻 (0.0008) | ✗ | ✗ |
| ToneMapping | ACESFilmic, exposure 1.05 | 同 | 同 |

---

## 5. L2：房间（知识学习空间）

### 5.1 空间语法

房间 = 一个「内向的容器」：

```
       ┌─────────────────────────┐
      ╱                           ╲
     │      · 记忆物环绕 ·        │   ← 半径 6u 的圆形空间
     │          ◇ 知识体           │   ← 中心，悬浮 2.2u
     │      ·            ·        │
      ╲                           ╱
       └─────────────────────────┘
         地面：镜面反射（低强度）
```

| 元素 | 规格 |
|---|---|
| 地面 | CircleGeometry(6)，深色金属，roughness .35，metalness .8，反射环境 |
| 穹顶 | 半透明球（内面），域色极淡，营造"在知识内部" |
| 知识体 | 见 02 文档 6.2，中心 2.2u |
| 记忆物 | 环绕半径 3.2u，5 个位置（36°间隔的黄金分割） |
| 光 | 1 个 PointLight 在知识体内部（域色）+ 1 个顶部柔光 |

**进入演出**：相机从建筑门口位置推入，穹顶从 0 淡入，知识体从 scale 0.4 → 1（1.1s spring）。

---

## 6. 交互规范

### 6.1 拾取（Raycast）

```ts
// 关键：只对交互层 raycast，不对整个场景
const targets = useMemo(() => layerRef.current?.children ?? [], []);
useFrame(() => {
  if (now - lastCast < 80) return;          // 节流 80ms
  raycaster.setFromCamera(pointer, camera);
  const hit = raycaster.intersectObjects(targets, false)[0];
  setHover(hit?.object.userData.id ?? null);
});
```

- `intersectObjects` 只传建筑根节点（不用 recursive），每个建筑用简化包围盒（`Box3`）做初筛
- hover 态不进 React state 高频更新 → 用 `useRef` + 直接改材质 uniform，React 只在 id 变化时 setState

### 6.2 相机控制器（三模式）

```ts
type CameraMode =
  | { kind: 'orbit'; target: Vector3; distance: number }   // 城市探索
  | { kind: 'fly'; path: Vector3[]; duration: number }     // 转场
  | { kind: 'focus'; target: Vector3; offset: Vector3 }    // 房间
```

- `orbit`：自定义实现（不用 OrbitControls，因为它与 fly 冲突）。球坐标 + 阻尼
- `fly`：CatmullRom 曲线 + easeInOutCubic
- 模式切换用状态机，任一时刻只有一种，切换时相机位置连续（无跳变）

**防眩晕**：相机移动中屏幕边缘轻微动态模糊（仅 high 档）；`prefers-reduced-motion` 时改为瞬移 + 淡入。

### 6.3 鼠标/键盘映射

| 输入 | 城市 | 房间 |
|---|---|---|
| 左拖 | 轨道旋转 | 小范围环视 |
| 右拖/中拖 | 平移 | 无 |
| 滚轮 | 缩放 12–120u | 缩放 3–9u |
| 单击 | 选中 | 选中记忆物 |
| 双击 | 进入 | — |
| WASD | 平移 | — |
| F | 聚焦选中 | — |
| Esc | 取消/回退 | 退出房间 |

---

## 7. 分区加载与性能优化

### 7.1 加载顺序（进入城市）

```
t=0    地形（1 个平面 + 网格纹理）              ~50ms
t=100  district 色块 + 光墙                      ~120ms
t=200  bld.block 变体（3 个 GLB 并行）           ~400ms  ← 覆盖 70% 建筑
t=450  建筑逐个"打印"（stagger 40ms × n）        n×40ms
t=600  bld.lab / bld.core（按需）                ~500ms
t=800  道路（合批 1 次 draw）                     ~100ms
t=900  记忆物 instanced                          ~80ms
t=1000 后处理链启用（避免首帧卡顿）
```

**关键**：`bld.block` 先加载，因为它是数量最多的；`bld.core` 最后（数量 ≤ 3）。

### 7.2 渲染批次预算（high 档）

| 类别 | draw call 上限 |
|---|---|
| 建筑（InstancedMesh 分组） | ≤ 20 |
| 道路（合批） | ≤ 3 |
| 记忆物（5 个 InstancedMesh） | 5 |
| 远景剪影（1 个 InstancedMesh） | 1 |
| 地面/分区/光墙 | ≤ 10 |
| 星空/星云 | 4 |
| **合计** | **≤ 45** |

实现手段：
- 同 archetype + 同材质 → `InstancedMesh`（每实例独立矩阵，无法独立开关子节点 → 子节点变体按组拆 instanced：`block_2f`, `block_3f`, `block_5f` 各一个 instanced）
- 状态发光用 **per-instance color/emissive**（`InstancedBufferAttribute`），避免每建筑一个材质

### 7.3 LOD 策略

| 距离 | 建筑 | 记忆物 | 道路 |
|---|---|---|---|
| < 30u | 全细节（含子节点、阴影） | 全细节 | 光带开 |
| 30–60u | 主壳 + 无子节点 | 简化为 sprite | 光带关 |
| 60–120u | 单色包围盒 | 隐藏 | 单色 |
| > 120u | 隐藏（除核心塔） | 隐藏 | 隐藏 |

用 Drei `<Detailed>` + 距离阈值，或自定义 `useLOD`。

### 7.4 冻结静态渲染

```ts
// 相机静止 2s → frameloop="demand"
const [frameloop, setFrameloop] = useState<'always'|'demand'>('always');
useEffect(() => {
  const t = setTimeout(() => setFrameloop('demand'), 2000);
  return () => clearTimeout(t);
}, [cameraVersion]);   // 相机一动就恢复 always
```
省电 + 省 GPU，笔记本用户感知明显。

### 7.5 内存预算

| 项 | 预算 |
|---|---|
| GLB 总大小 | ≤ 4MB（Draco 压缩后） |
| 纹理 | ≤ 8 张 512×512（程序化生成为主，零外部贴图） |
| Geometry 顶点 | ≤ 80k |
| 显存 | ≤ 180MB |

**纹理纪律**：优先程序化（canvas 生成网格、噪声、文字），避免 PNG 加载与解码开销。

---

## 8. Blender 资产清单（推荐）

### 8.1 生产规范（所有资产共用）

| 项 | 规范 |
|---|---|
| 单位 | 1 Blender Unit = 1m，场景 `Unit Scale = 1.0` |
| 朝向 | `-Z forward`, `+Y up`（glTF 导出默认） |
| 原点 | 模型底部中心（方便落地摆放） |
| 命名 | `前缀_名称_变体`：`bld_lab_v2`, `prop_lamp_a` |
| 材质 | 每资产 ≤ 3 个 material slot；PBR（baseColor / roughness / metalness / emissive） |
| 贴图 | 单张 512 atlas；**禁止** 4K 贴图 |
| 面数 | 见下表 |
| UV | 必须 UV 展开（材质切换需要）；允许重叠（重复纹理） |
| 导出 | GLB + Draco (position/uv/normal)，`export_apply=True` |
| 碰撞 | 不导出碰撞体，运行时用 AABB |

### 8.2 建筑资产（5 个 + 变体）

| ID | 名称 | 面数 | GLB 目标 | 变体子节点 |
|---|---|---|---|---|
| `bld.block` | 基座楼 | 1.2k | 180KB | `floors_2`, `floors_3`, `floors_5`（三个 loD/变体，实际为三份 GLB：block_2f/3f/5f） |
| `bld.lab` | 实验楼 | 2.4k | 320KB | `wing_l`, `wing_r`, `crown_spire`, `crown_ring` |
| `bld.core` | 核心塔 | 3.6k | 420KB | `antenna`, `ring_1`, `ring_2`, `strip_1..4` |
| `bld.archive` | 档案馆 | 1.8k | 240KB | `shelf_dense`, `shelf_sparse` |
| `bld.bridge` | 连接体 | 900 | 150KB | `span_8`, `span_12` |

> 若时间紧，一期可只做 `bld.block`（3 变体）+ `bld.lab` + `bld.core`，archive/bridge 用 base 模型换参数代替。

### 8.3 道具资产（instanced）

| ID | 名称 | 面数 | 用途 |
|---|---|---|---|
| `prop.lamp` | 路灯 | 180 | 沿主干道间隔 8u |
| `prop.pipe` | 管道/线缆 | 120 | 建筑之间横跨（视觉丰富度） |
| `prop.platform` | 交汇平台 | 240 | 道路交叉处 |
| `prop.beacon` | 信标塔 | 320 | 分区中心 |
| `prop.fence` | 光栅栏 | 60 | 分区边界（替代光墙的高档位方案） |

### 8.4 记忆物资产

| ID | 名称 | 面数 | 说明 |
|---|---|---|---|
| `artifact.cube` | 记忆立方 | 200 | 内部符号用自发光面片 |
| `artifact.shard` | 记忆碎片 | 120 | 三棱锥 |
| `artifact.orb` | 记忆球 | 320 | 低面球 + 内部核 |
| `artifact.tablet` | 记忆碑 | 80 | 板 + 边缘光 |
| `artifact.ring` | 记忆环 | 400 | Torus 低分段 |

### 8.5 环境资产

| ID | 名称 | 说明 |
|---|---|---|
| `env.ground` | 城市地面 | 不建 GLB，程序化 Plane + 程序纹理 |
| `env.planet` | 星球 | 程序化 Sphere + 着色器（无需 GLB） |
| `env.skybox` | 星空 | 程序化 Points（无需 GLB） |
| `env.room_shell` | 房间穹顶 | 程序化（无需 GLB） |

**结论**：真正需要 Blender 的只有 5 栋楼 + 5 个道具 + 5 个记忆物 = **15 个 GLB**，总计 ≤ 3MB。

### 8.6 Blender 制作检查表

- [ ] 原点在底部中心
- [ ] 应用所有变换（`Ctrl+A` all transforms）
- [ ] 材质用 Principled BSDF，无节点黑魔法（导出会丢）
- [ ] 自发光用 Emission 通道，不用发光贴图
- [ ] UV 无重叠到不同语意图层（重复纹理可重叠）
- [ ] 无 N-gon（导出前三角化）
- [ ] 导出后 `npx gltf-transform inspect` 核对顶点/材质数
- [ ] 在 three.js 里单独预览（`gltf-viewer`）确认无黑面/无翻转法线

---

## 9. GLB 复用策略（核心）

### 9.1 三种复用层次

| 层次 | 手段 | 复用倍数 |
|---|---|---|
| **几何复用** | InstancedMesh（同 archetype 同变体） | ×20–50 |
| **变体复用** | GLB 内子节点开关 + 参数 | ×3–6 |
| **材质复用** | 共享 material 实例 + per-instance attribute 调色 | ×∞ |

### 9.2 实例化实现

```ts
// 按 (archetype, variant) 分组
const groups = groupBy(buildings, b => `${b.archetype}__${b.params.floors}`);
for (const [key, list] of groups) {
  <InstancedMesh
    args={[geometryMap[key], materialMap[key], list.length]}
    ref={ref => {
      list.forEach((b, i) => {
        ref.setMatrixAt(i, composeMatrix(b.transform));
        ref.setColorAt(i, stateColor(b.state));   // per-instance 状态色
      });
      ref.instanceMatrix.needsUpdate = true;
    }}
  />
}
```

**注意**：InstancedMesh 无法单独开关子节点。所以 `bld.lab` 的 `wing_l/r` 变体必须拆成独立 instanced 组：
- `lab__nowing`, `lab__1wing`, `lab__2wing`（3 组）
- `core__ring`, `core__noring`（2 组）

组数控制在 ≤ 20 个。

### 9.3 几何合并（静态装饰）

远景剪影建筑：100 个 → 1 个 `InstancedMesh`（同一个极简 box 变体）。
路灯/管道：200+ 个 → 各 1 个 InstancedMesh。

### 9.4 资产版本与缓存

```
/glb/
  manifest.json          // { version: "2026-12-01", assets: {...}, hash }
  bld_block_2f.glb
  bld_block_3f.glb
  ...
```
- 文件名带内容 hash（`bld_block_3f.a1b2c3.glb`），`Cache-Control: immutable, max-age=31536000`
- 版本升级只改 manifest，旧文件自然过期

---

## 10. 视觉验收标准（可客观判定）

| # | 标准 | 判定方式 |
|---|---|---|
| V1 | 任意截图里 3D 占屏 ≥ 55% | 目测 + 像素统计 |
| V2 | 未选中时，同屏发光元素 ≤ 3 处 | 截图清点 |
| V3 | 建筑状态在 3u 距离外可辨（不靠标签） | 灰度截图后仍可区分 |
| V4 | 道路光带方向与实际依赖方向一致 | 抽查 5 条边 |
| V5 | 城市无建筑穿模/悬浮/重叠 | 俯视图目测 |
| V6 | 雾使 100u 处建筑可见但不清晰（有纵深） | 截图对比 |
| V7 | 进入房间时相机无跳变（连续帧位置差 < 1u/frame） | 录屏逐帧 |
| V8 | 全掌握状态下城市明显比全锁定状态亮 | 平均亮度差 ≥ 25% |
| V9 | 无 z-fighting 闪烁（道路/地面/分区） | 慢速环视录屏 |
| V10 | 低档位下仍能看出城市结构（不是一堆方块） | 切 low 截图 |

---

## 11. 3D 反模式（明确不做）

- ❌ 用 LLM 生成 3D 模型或场景（PRD 明令禁止）
- ❌ 每个知识点单独建模
- ❌ 4K 贴图、PBR 全套高模
- ❌ 实时全局光照（GI）/ 光线追踪（一期）
- ❌ 粒子特效满屏（星尘即可）
- ❌ 相机自由飞（眩晕），必须限制在轨道 + 受控飞行
- ❌ 城市里放可交互 NPC / 角色（一期不涉及）
- ❌ 真实物理引擎（无碰撞模拟，只做包围盒）
- ❌ 建筑内部做成完整楼层（房间是"概念空间"，不是建筑剖面）

---

## 12. M5.1 实现现状（蓝图契约层的真实落地）

> 本章由 M5.1 追加。§1–§11 是 2025 年写下的目标规范，其中一部分已经落地、一部分仍是设计。
> **判据是 `backend/app/world/` 里的真实代码与 25 项测试，不是本章之外的任何描述。**
> 完整契约见 [M5.1-DESIGN.md](../M5.1-DESIGN.md)，示例见 [m5.1-blueprint-sample.json](m5.1-blueprint-sample.json)。

### 12.1 已对齐（规范写的与蓝图实际产出一致）

| 规范条款 | 蓝图字段 | 实测 |
|---|---|---|
| §4.5 记忆物五种 `cube / shard / orb / tablet / ring` | `AnchorKind` 五值枚举 | `_CATEGORY_ANCHOR = {concept: cube, fact: tablet, procedure: orb, skill: shard, meta: ring}` |
| §4.6 八色域色板 | `DistrictGenerationConfig.palette` | 八色常量逐字相同：`#34e0c8 #8f6bff #4a6fd0 #ffb84d #5ee39a #ff6b7a #7f93b8 #c084fc` |
| §5 房间 `radius 6u`、记忆物环绕 `radius 3.2u` | `SpatialRoom.radius=6.0`、`MemoryAnchor.radius=3.2` | 与规范同值 |
| §4.4 主干道 `1.6u`、区内路 `1.2u` | `_GEOMETRY_HINTS[trunk_road]=(1.6, True)`、`[local_road]=(1.2, True)` | 宽度与是否带流动光带都一致 |
| §4.4 流动方向即「先学 → 后学」 | `SpatialConnection.directed` + `source/target` | `prerequisite/contains/depends_on/implements` 有向；`related_to/contrasts_with` 无向 |
| §4.1 「district 数量按 domain 决定」 | `BuildingGenerationConfig.group_by_domain` + `DistrictGenerationConfig.max_districts=8` | 城区数 = 知识域数，超 8 个时把成员最少的域并入最大域并留 `warnings` |
| §4.3 Archetype 五类资产 | `layout.KIND_ASSET` | `knowledge-tower→bld.core`、`research-building→bld.lab`、`data-center→bld.archive`、`residential-tower→bld.block`、`energy-core→bld.bridge` |
| §9 GLB 复用（资产引用不塞文件） | `AssetReference{asset_id, manifest_version, variant_params, scale}` | 蓝图里 **0 个 mesh、0 个几何参数、0 个文件内容**，只有 id 与参数 |

### 12.2 未实现（仍是设计，不要按本文档验收）

| 规范条款 | 现状 | 归属阶段 |
|---|---|---|
| §1 城市半径公式 `R = 22 + 1.6*sqrt(n)*4` | 蓝图用固定平台半径 `platform_radius=300` + 比例参数（`district_ring_ratio=0.68`、`district_radius_ratio=0.26`），不随节点数缩放 | M5.3 或更后 |
| §4.2 Voronoi 不规则多边形城区边界 | `SpatialDistrict.bounds` 是轴对齐矩形，够做剔除与相机取景，不够做视觉边界 | M5.2（视觉）/ M5.3（几何） |
| §4.3 尺寸公式 `h = 4 + 10*importance + 1.5*difficulty` | 蓝图用 `KIND_ENVELOPE` 区间 + `importance` 与难度加成混合取高度，并按 `0.5u` 量化 | 不需要改（现写法可复现且受包络约束） |
| §4.4 支路（`related`）宽度 `0.6u` | 蓝图里 `related_to` 走 `span_bridge`、宽度 `0.9u` —— **有意偏离**：跨区连廊比地面支路宽，否则 300u 平台上会看不见 | 已在 M5.1-DESIGN §5 记录 |
| §4.4 环路（算法生成 `1.4u`） | 蓝图里没有「环路」这一形态，只有六种关系映射出的八种连接 | M5.2 渲染层可叠加装饰环路 |
| §4.3 状态视觉编码（locked / available / in_progress / mastered 四态） | 蓝图不含学习状态 —— 它属于用户维度，不属于世界设计图 | M5.4 |
| §6 交互（raycast 节流 80ms、三模式相机、键位表） | 现有 `CameraRig` + `OrbitControls` 已实现 orbit/focus，未接蓝图 | M5.2 |
| §7 性能（LOD 四档、draw call ≤45、InstancedMesh、视锥剔除、`frameloop="demand"`） | 全部未做。蓝图层已把「按城区查对象」做成 `world_objects` 表（`ix_world_object_world_kind`），供后续分区加载 | M5.3 |
| §8 Blender 15 个 GLB | 未制作；蓝图只写 `assetId` 与 `variantParams`，资产缺失不影响蓝图正确性 | 资产阶段 |

### 12.3 与现有静态城市的关系

现有 33 栋静态建筑（`apps/web/src/data/cityData.ts`）**一行未改，仍是默认首屏**。

蓝图生成的是一座**平行**的世界，两者共存：

| | 静态城市 | 蓝图世界 |
|---|---|---|
| 数据来源 | `cityData.ts` 硬编码 + `mulberry32(seedBase + hash(districtId))` | `graph_versions.snapshot` + `uniform(*parts)`（sha256） |
| 城区 | 固定 4 个，写死在 `DistrictId` 字面量联合里 | 按知识域动态生成，数量与名字都不固定 |
| 建筑 | 每区 8 栋，共 33 栋 | `max_buildings_per_district=12`，由节点数与 `degree` 决定 |
| 房间 | 无（`InteriorScene` 按 index 均分圆周） | 每栋楼 0–16 间，按成员节点分配 + 溢出不丢弃 |
| 连接 | 区级装饰 Bezier，与知识零关联 | 每条连接对应一条真实 `knowledge_relation` |
| 可复现 | 同 seed 可复现 | 同图谱版本 + 同配置 → checksum 逐字节相同（跨 `PYTHONHASHSEED` 实测） |

前端侧由 `apps/web/src/data/blueprintAdapter.ts` 把蓝图转成 `RenderBuildingSpec` / `RenderDistrictMeta`，**放宽 `districtId` 类型而不改动 `types/city.ts`** —— 改那个四值联合会让现有 `DISTRICTS[...]` 全部下标访问失去类型保障。

**M5.1 只交付 Adapter 纯函数，不接线 `SceneCanvas`。** 接线属 M5.2，理由写在 `blueprintAdapter.ts` 文件头：M5.1 的可验收性必须独立于 3D 渲染，同一蓝图输出的渲染数据必须逐字节相同，这样才能用测试而不是截图证明它对。

---

## 13. M5.4 实现现状（装配层落地，实测为准）

> 本章由 M5.4 追加。判据是 `apps/web/src/scene/` 的 9 个模块与 40 项测试，不是 §1–§11 的目标描述。

### 13.1 §7 性能条款的落地情况

| §7 条款 | M5.4 状态 | 说明 |
|---|---|---|
| 视锥剔除（Frustum Culling） | **部分** | `scene/lod.ts` 的 `visibleWithin()` 做球判据粗筛；真实视锥剔除仍交给 three 的 `frustumCulled` |
| LOD 四档 | **三档已实现** | `lod.ts` 只做 `high/medium/low`；规范里的第四档（贴图降级）没有资产可降，`uri` 全为 `null` |
| InstancedMesh | **未实现** | 已产出 `layers.static/dynamic/interactive` 分层与 LOD 档位，但未合同类建筑；属性能阶段 |
| Draw Call ≤ 45 | **未验证** | `ScenePerfBridge` 能采到 `gl.info.render.calls`，但**没有真实浏览器基线**，不编造数字 |
| `frameloop="demand"` | **未采用** | 主题呼吸（`ThemeBreath`）要求持续帧；改 demand 会让光效停摆 |
| 贴图复用 / Meshopt | **未实现** | 无真实 GLB 与纹理 |

### 13.2 §6 交互条款的落地情况

| §6 条款 | M5.4 状态 |
|---|---|
| 点击建筑识别业务 ID | **已实现**：`userData.businessId`（`building:sb-xxx`），不用 Mesh UUID |
| 高亮 | **已实现**：复用 M2 的 `BuildingInstance` 选中环 + 扫描环 |
| 镜头聚焦 | **已实现**：新增 `focusPoint(seq, center, from, {height=70, distance=240})`，与 `focusDistrict` 视觉不跳变 |
| 详情面板 | **已实现**：`onSelectBusinessId` → `App` 查 `buildings.find(b => b.id === businessId)` → 既有 Inspector 链路 |
| raycast 节流 80ms | **未实现**（沿用 M2 的 `onPointerMissed` 机制，没加节流） |
| 三模式相机 / 键位表 | **未改**（`CameraRig` 一行未动） |

### 13.3 §8 Blender 资产清单的落地情况

**15 条资产全部是程序化占位，`uri` 为 `null`**。规范列的 15 个 GLB 一个都没做，理由是先把「资产管理架构 + 加载器能力 + 装配流程」做成可验证的骨架；有真实文件时只需在 `DEFAULT_ASSETS` 里把 `uri` 填上、把 `format` 从 `'procedural'` 改成实际格式，装配层不用改。

### 13.4 五套材质主题（§10 视觉验收的对应）

| 主题 | emissive | 强度 | baseColor | accent |
|---|---|---|---|---|
| `core-blue` | `#5aa8ff` | 3.6 | `#0a1e40` | `#4f9dff` |
| `neon-purple` | `#a583ff` | 4.0 | `#1b1040` | `#8f6bff` |
| `holographic-cyan` | `#48f2d8` | 4.2 | `#062a28` | `#34e0c8` |
| `memory-gold` | `#ffc266` | 3.4 | `#2e1f08` | `#ffb84d` |
| `deep-space` | `#2b6fff` | 2.6 | `#080d18` | `#7f93b8` |

**只改 4 个 glow 槽位**（`glowCyan/glowViolet/glowBlue/glowAmber`），`body`/`bodyDark`/`bodyLight`/`glass`/`metal`/`trim`/`ground`/`platformEdge` 不动——那八个材质全城共用，改一次全城变色，且会触发 shader 重编译。

### 13.5 与 §12（M5.1 现状）的衔接

§12.2 列的「未实现」项里，M5.4 关掉了两项：

| 项 | §12 状态 | M5.4 后 |
|---|---|---|
| §4.3 状态视觉编码（四态） | 未实现，归 M5.4 | **已接**：M5.4 建 `statusVisual(status)` 三态底座，M5.6 扩成五态并接到 `LearningService` 真实进度（见 §14） |
| §7 分区加载 | 未实现，归 M5.3 | **骨架已备**：`RenderSceneData.layers` 三层分组 + `assemblePartial` 局部重装配；InstancedMesh 与按城区异步挂载未做 |

§12.3 的「平行世界」结论在 M5.4 后依然成立，只是多了一条切换开关：`dataSource` 默认 `'static-city'`，给 `?layout=lay-xxx` 才走装配。两条路径共用 `DeepSpace` / `LightingRig` / `CameraRig` / `PerfGovernor` / 后处理。

---

## 14. M5.6 实现现状（视觉演化，实测为准）

M5.6 只解决一件事：**世界长什么样，要跟着你学到哪一步变**。它不重建、不改相机、不碰学习交互、不用 Three 的 UUID 当业务键。

### 14.1 五态视觉编码（§4.3 的最终落地）

M5.4 的 `statusVisual()` 只有三态。M5.6 按「是否到期 / 是否薄弱」拆成五态，判据全部来自真实学习进度（`LearningService` 的 `learning_progress`）而非前端猜：

| 视觉态 | 判据（后端 `classify_learning_visual`） | saturation | emissiveScale | haloOpacity | showOrbit | pulse |
|---|---|---|---|---|---|---|
| `due` | `attempts > 0` 且 `next_review_at <= now` | 1.30 | 1.50 | 1.00 | true | true |
| `weak` | `attempts > 0` 且 `mastery_score < 0.5` | 0.90 | 0.85 | 0.75 | false | true |
| `mastered` | `status == "mastered"` 或 `mastery_score >= 0.8` | 1.15 | 1.35 | 0.90 | true | false |
| `learning` | `status == "learning"` 或 `attempts > 0` | 1.00 | 1.00 | 0.55 | true | false |
| `not-started` | 其余（含从未作答） | 0.65 | 0.60 | 0.00 | false | false |

`pulse` 只给 `due` 与 `weak` 打开——**时间驱动的提醒态才闪，长期状态不闪**，否则整城频闪既干扰阅读也吃电量。

**优先级 `due > weak > mastered > learning > not-started`**。三条设计理由：

1. **到期压过掌握**：一栋「已掌握但该复习」的楼必须看起来在叫你复习，否则回头率全丢。所以 `due` 排第一，即使 `mastery_score = 1.0`。
2. **薄弱压过已掌握**：`mastery_score < 0.5` 但 `status` 可能还停在 `learning`，用 `weak` 单独标出来，才能在城里一眼看到「学得最烂的几栋」。
3. **未作答与刚起步必须区分**：两者在数据上都可能 `attempts = 0`，靠 `status` 分流，否则整座新城开局全亮，失去「待探索」的观感。

**阅读时长不参与视觉判定**（`learning_duration_ms` 不进入 `classify_learning_visual`）。理由：翻页时长不等于掌握，用它染色会让「挂着页面没看」的楼误判为已掌握。

### 14.2 增量应用：只改参数，不重建场景

`apps/web/src/scene/evolutionAdapter.ts` 是唯一入口，两个函数分工：

| 函数 | 做什么 | 不做什么 |
|---|---|---|
| `applyVisualStates(scene, response)` | 按 `buildingId` 找对象，只改 `userData.renderParams` 的五个键（`visualState` / `statusVisual` / `masteryScore` / `due` / `nodeRef`）；视觉态未变的对象**保持原引用**，不触发 React 重渲染 | 不建楼、不删楼、不改几何、不改材质实例 |
| `applyStructuralOperations(scene, nextLayout, operations, registry)` | 结构变化（CREATE/DELETE/REPOSITION/RELINK）走 `assemblePartial` 局部重装配 | 忽略 `VISUAL_STATE_UPDATE`（计入 `visualOperationsIgnored`），因为视觉态由上一行走 |

三条硬约束（文件头注释即为契约）：

- **只用业务 ID**：`buildingId` / `nodeRef`，绝不使用 Three 的 `UUID`。Three 对象重建后 UUID 会变，用它当键会让「同一栋楼」在两次装配后对不上。
- **未知 ID 记 `skipped`，绝不就地建楼**：前端不得凭视觉态数据凭空造出一栋楼——楼的来源只能是蓝图/布局。`applyVisualStates` 对找不到的 `buildingId` 只累计 `skipped`，`renderState === 'failed'` 的降级为 `not-started` 并计入 `fallbackCount`。
- **资源释放与失败恢复**：`createEvolutionVisualStore()` 的 `release()` 清空快照并通知监听者；`applyStructuralOperations` 走 `assemblePartial` 时复用 M5.4 的 loader 缓存，卸载的城区对象由对象注册表 `release()` 回收。

### 14.3 旁路 store：不重建 Canvas 的实现方式

`createEvolutionVisualStore()` 不走 React 树，用 `useSyncExternalStore` 旁路订阅（与 M5.5 的 `navigationStore` 同一模式）：

```ts
const store = createEvolutionVisualStore();
store.set(response);        // 同 version 不通知，防抖重复投影
store.subscribe(listener);  // 返回 unsubscribe
store.getSnapshot();        // { version, byBuilding, byNode }
store.listenerCount();      // 测试用，确认无泄漏
store.release();            // 清空 + 通知
```

**为什么不塞进 `CityDataProvider`**：视觉态更新频率远高于结构变化（每次提交作答都可能变），塞进主数据流会让整棵场景树按 `useMemo` 依赖重算。旁路 store 只在订阅者内部触发重渲染，Canvas 稳态挂载（`SceneCanvas.tsx` 的相机与后处理链）完全不动——这是「不重建整个 Canvas」在代码层的落点。

### 14.4 与 §13（M5.4 装配层）的衔接

| 能力 | M5.4 | M5.6 后 |
|---|---|---|
| `assemblePartial` | 已实现，但无生产调用 | **已接**：`applyStructuralOperations` 是它的第一个真实消费者 |
| 对象注册表 | 用业务 ID 作键 | 复用，未改 |
| 五主题 | 可切换 | 复用，未改；视觉态与主题正交（主题管色相，视觉态管亮度/辉光/光环） |
| 相机 | `CameraRig` 稳态 | 复用，未改；演化更新不触发相机重置 |
| LOD | 三档 | 复用，未改 |

§12.2 剩下的「§7 分区加载」仍未做 InstancedMesh 与按城区异步挂载——M5.6 只把 `assemblePartial` 接进真实链路，没有扩大这个范围。
