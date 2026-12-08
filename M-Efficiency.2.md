# NEBULA CITY
# M5.3 — M5.5 Development Roadmap
## DeepSeek Agent Efficiency Protocol

**项目名称：** NEBULA CITY  
**当前阶段：** M5.2 已完成，准备进入 M5.3  
**开发工具：** DeepSeek Harness（DSH）  
**开发模式：** AI Agent 主导实施，人工负责架构审查与验收  
**核心目标：** 构建从知识图谱到 3D 知识世界，再到空间化学习训练的完整引擎。

---

# PART 0 — DeepSeek Agent Efficiency Protocol

本协议适用于 M5.3、M5.4、M5.5 全部开发工作。

## 0.1 核心开发原则

### 原则一：先理解，再修改

每个阶段开始时：

1. 检查项目已有的架构文档和当前状态。
2. 检查当前阶段直接依赖的代码。
3. 明确已有实现与待实现内容。
4. 制定本阶段实施计划。
5. 等待计划明确后再开始编码。

禁止没有检查现有代码就重新设计已有功能。

### 原则二：增量开发

必须优先复用：

- M5.1 World Blueprint
- M5.2 World Generation Planner
- 已有 Knowledge Graph
- 已有数据库模型与 Repository
- 已有 API 和认证体系
- 已有 Three.js / React Three Fiber 场景
- 已有建筑点击、选中、高亮和镜头控制机制

禁止为了实现新功能，重复建设已经存在的模块。

### 原则三：限制上下文范围

采用四层上下文：

**L0：项目规则**

只包含开发规范、技术栈、架构原则。

**L1：项目索引**

只包含目录结构、模块职责、依赖关系、核心入口。

**L2：当前任务上下文**

只读取当前模块直接依赖的文件。

**L3：必要源码细节**

遇到明确问题时才读取具体实现。

禁止每次任务都扫描整个仓库。

如果已有项目文档，优先复用；如果没有，不要为了执行任务临时创建大量重复文档。

### 原则四：避免无效循环

禁止以下行为：

- 反复读取没有变化的文件。
- 反复生成同一份架构方案。
- 未发现新问题却重复修改代码。
- 每次修改都运行全项目测试。
- 为了消除无关警告而扩大任务范围。
- 在没有失败证据时反复重构正常代码。
- 把简单问题升级成整个模块的重新设计。

如果同一个问题连续两次修复失败：

1. 停止继续盲目修改。
2. 分析根因。
3. 提供已尝试方案和失败证据。
4. 给出新的解决方案。
5. 再继续实施。

### 原则五：阶段边界

每个阶段必须遵守：

PLAN → IMPLEMENT → VERIFY → HANDOFF

- PLAN：分析依赖、明确交付范围。
- IMPLEMENT：完成当前阶段功能。
- VERIFY：执行针对性测试。
- HANDOFF：输出交接报告。

未经当前阶段验收，不得开始下一阶段。

---

## 0.2 Token 与时间优化

### Token 控制

每项任务尽量使用：

- 简短明确的执行目标。
- 已有架构文档。
- 当前模块相关文件。
- 精简的阶段报告。
- 增量修改。

不要每次都向 Agent 重新输入完整项目背景。

### 输出控制

DSH 不需要反复输出：

- 完整项目架构。
- 所有已完成需求。
- 大段重复代码。
- 所有成功日志。
- 无关文件的详细说明。

只输出：

1. 修改了什么。
2. 为什么修改。
3. 关键实现。
4. 测试结果。
5. 尚存问题。
6. 下一步工作。

### 测试分级

**Quick Check**

适用于小修改：

- 类型检查。
- Lint。
- 相关单元测试。

**Module Check**

适用于模块完成：

- 当前模块单元测试。
- 模块集成测试。
- API 契约测试。
- 异常场景测试。

**Full Audit**

适用于阶段验收：

- 完整测试。
- 跨模块集成。
- 关键业务流程。
- 数据一致性。
- 权限隔离。
- 性能与兼容性。

不能为了节省 Token 而省略关键安全、持久化和数据一致性测试。

### 时间与 Token 观测

如果 DSH 或底层模型能够提供真实统计信息，应记录：

- Input Tokens
- Output Tokens
- Cache Tokens（如果支持）
- Tool Calls
- Files Read
- Test Duration
- Total Duration
- Retry Count

如果当前环境不支持某项统计，标记为 unavailable。

禁止编造 Token 数据或声称某项缓存优化已经生效。

### 模型与任务分配

先检查当前 DSH 支持哪些模型、推理模式和工具。

建议分配：

| 任务 | 推荐策略 |
|---|---|
| 文件定位、代码检索 | 快速模式 |
| 普通 CRUD、类型定义 | 常规模式 |
| 布局算法 | 深度推理 |
| 数据一致性与事务 | 深度推理 |
| 复杂 Bug | 深度推理 |
| 安全与架构审查 | 深度推理 |
| 文档整理 | 常规模式 |

不要在每个简单任务上都使用最高推理成本。

---

# PART 1 — M5.3
# Procedural Layout Engine

## 1.1 阶段目标

将 M5.2 生成的 World Planning Draft 转换成具有确定性、空间合理性、无碰撞、可复现的 Spatial Layout Result。

简单理解：

M5.2 决定城市应该有什么。

M5.3 决定这些建筑应该在哪里，以及它们之间如何连接。

本阶段不负责渲染 Three.js 场景，也不负责最终视觉资产。

### 输入

- World Planning Draft
- World Blueprint
- Knowledge Graph
- Generation Config
- Layout Preferences
- Seed

### 输出

Spatial Layout Result。

输出必须包含：

- District Layout
- Building Placement
- Road Network
- Spatial Connections
- Collision Report
- Layout Quality Report
- Layout Version
- Algorithm Version

---

## 1.2 核心模块

### Module A：Coordinate System

建立统一空间坐标契约。

要求：

- 统一 X、Y、Z 轴定义。
- 明确单位。
- 明确建筑中心点、锚点和地面高度。
- 明确城区边界。
- 明确建筑尺寸和占地范围。
- 与 M5.1 Blueprint 保持兼容。

禁止不同模块各自定义坐标系统。

### Module B：District Layout Engine

实现城区空间布局算法。

至少支持：

- circular / ring
- grid
- radial
- organic
- custom

默认策略：

中心核心区 + 环形知识城区。

算法需要考虑：

- 城区面积。
- 城区数量。
- 城区重要程度。
- 城区之间的语义关系。
- 城区边界。
- 城区间距。
- 城区扩展空间。

### Module C：Building Placement Engine

负责建筑空间分布。

输入：

- Building Type
- Footprint
- Height
- Importance
- District Bounds
- Semantic Connections
- Layout Config

输出：

- Position
- Rotation
- Scale
- Bounds
- Placement Status

要求：

- 建筑不能超出城区边界。
- 建筑之间不能发生非法重叠。
- 建筑间距必须符合规则。
- 重要建筑应获得合理空间位置。
- 同一输入和 Seed 必须产生相同布局。

### Module D：Geometry & Collision Engine

建立几何检测机制。

至少实现：

- AABB 碰撞检测。
- 旋转建筑的 OBB 或多边形碰撞检测。
- Bounds 检查。
- 最小间距检查。
- 建筑与道路碰撞检查。
- 城区边界检查。

空间索引可根据规模选择：

- Uniform Grid
- R-tree
- 其他适合当前数据量的索引方案。

不要为了技术复杂度过早引入不必要的空间索引。

### Module E：Road & Route Engine

区分两个概念：

**Semantic Connection：**

知识之间的语义关系。

**Physical Route：**

城市中真实存在的道路或连接路径。

例如：

两个建筑在知识图谱中存在依赖关系，不代表它们之间必须直接修建一条直线道路。

要求：

- 道路端点与建筑入口匹配。
- 避免穿过建筑。
- 支持障碍绕行。
- 保留原始语义关系 ID。
- 支持主干道与支路。
- 支持必要的桥梁或特殊连接。

路径算法可采用 A*，但需要结合实际场景确定是否必要。

### Module F：Layout Optimization

建立布局质量评分机制。

至少评估：

- Collision Rate
- District Balance
- Building Spacing
- Accessibility
- Road Length
- Isolated Buildings
- Space Occupancy
- Boundary Violations

输出结构化质量报告。

不允许只返回一个模糊的 success。

### Module G：Deterministic Layout

实现确定性布局。

必须支持：

- Seed
- Algorithm Version
- Stable IDs
- Layout Version
- Input Fingerprint

相同输入、算法版本和 Seed 应产生相同结果。

不能依赖不可控的随机坐标。

### Module H：Incremental Layout Update

支持局部更新：

- 新增建筑。
- 删除建筑。
- 修改建筑尺寸。
- 修改城区边界。
- 修改建筑重要程度。
- 新增或删除空间连接。

尽量保留未变化建筑的位置。

不能每次新增一个知识节点，就无条件重建整个城市。

---

## 1.3 数据与 API

建议实现以下服务边界：

- DistrictLayoutService
- BuildingPlacementService
- CollisionDetectionService
- RoadNetworkService
- LayoutOptimizationService
- LayoutGenerationService
- LayoutRepository

具体命名以现有项目风格为准。

API 至少需要支持：

- 创建 Layout。
- 获取 Layout。
- 查询 Layout 质量报告。
- 重新生成 Layout。
- 局部更新 Layout。
- 查询 Layout 版本。

必须具备：

- 用户数据隔离。
- 幂等机制。
- 输入校验。
- 事务一致性。
- 错误处理。
- 版本追溯。

不得让前端直接调用布局算法。

---

## 1.4 性能目标

建立性能基准：

- 100 个建筑。
- 500 个建筑。
- 1000 个建筑。

记录：

- 生成耗时。
- 碰撞检测耗时。
- 路径规划耗时。
- 内存使用。
- 算法复杂度趋势。

先测量实际性能，再决定是否优化。

禁止没有性能证据就提前引入复杂优化。

---

## 1.5 测试要求

必须覆盖：

1. 坐标契约测试。
2. 城区边界测试。
3. 建筑碰撞测试。
4. 建筑间距测试。
5. 道路绕行测试。
6. 路径端点测试。
7. Seed 确定性测试。
8. 稳定 ID 测试。
9. 增量更新测试。
10. 用户隔离测试。
11. 数据持久化测试。
12. 100 / 500 / 1000 建筑性能测试。

### M5.3 最终验收标准

- 能读取 M5.2 Draft。
- 能生成完整空间布局。
- 建筑不存在非法重叠。
- 建筑不会超出城区边界。
- 道路不非法穿过建筑。
- 布局可以复现。
- 支持局部更新。
- 质量报告完整。
- Layout 可持久化和版本追溯。
- API 可供 M5.4 使用。

### M5.3 禁止事项

- 不开发 Three.js Mesh。
- 不直接修改现有 3D 场景。
- 不让 LLM 计算具体建筑坐标。
- 不用随机坐标代替布局算法。
- 不把语义关系直接当成道路。
- 不为了布局算法重新实现 M5.2。
- 不提前实现 M5.4 的资产装配。

---

# PART 2 — M5.4
# 3D Asset & Scene Assembly Engine

## 2.1 阶段目标

将 M5.1 Blueprint、M5.2 Planning Draft 和 M5.3 Spatial Layout 转换成完整的、可渲染、可交互、可增量更新的 3D 世界。

简单理解：

M5.3 已经决定了城市规划图。

M5.4 负责把规划图变成真正可以进入、观察、点击和探索的 3D 城市。

### 输入

- World Blueprint
- World Planning Draft
- Spatial Layout Result
- Asset Registry
- Material Theme
- Environment Config

### 输出

Render Scene Data。

注意：

Render Scene Data 是前后端之间的数据契约，不是直接将 Three.js Mesh 存进数据库。

---

## 2.2 Module A：Asset Registry

建立统一资产注册中心。

资产类型至少包括：

- Building
- Road
- Bridge
- Vegetation
- Prop
- Landmark
- Environment
- Skybox

每个资产应支持：

- Asset ID
- Asset Type
- Version
- URI
- Bounds
- Anchor
- Origin
- Transform
- Material Config
- LOD Config
- Tags
- License
- Metadata

资产管理必须与场景装配逻辑分离。

### 重要要求

第一阶段不要求用户提供图片或购买 3D 模型。

优先使用：

1. 现有项目资产。
2. 程序化几何体。
3. 已有可用 GLB。
4. 后续再逐步替换核心建筑资产。

程序化模型必须保留统一 Asset ID，以便未来替换成 Blender 制作的高质量模型。

---

## 2.3 Module B：Building Asset Selector

根据建筑语义自动选择合适资产。

匹配因素：

- Building Type
- Semantic Theme
- District Theme
- Footprint
- Height
- Visual Style
- Asset Bounds
- Asset Version

示例：

AI Core Tower 应匹配核心科技塔类资产。

RAG Research 建筑应匹配研究中心类资产。

Memory Building 应匹配记忆主题建筑。

当没有合适资产时，必须使用程序化 fallback。

禁止因为缺少模型而导致整座城市无法装配。

---

## 2.4 Module C：Scene Assembly Engine

核心输入：

World Blueprint + Spatial Layout + Asset Registry + Material Theme + Environment Config。

输出：

Render Scene Data。

需要支持：

- 城市装配。
- 城区装配。
- 建筑装配。
- 道路装配。
- 环境装配。
- 对象更新。
- 对象删除。
- 局部重新装配。

建立清晰的数据转换边界。

禁止把业务数据直接混进 Three.js Mesh 对象。

建议划分：

- Static Scene Layer
- Dynamic Scene Layer
- Interactive Scene Layer

### Scene Object Registry

每个场景对象必须具备：

- Scene Object ID
- Entity Type
- Entity ID
- Asset ID
- Transform
- Interaction Config
- Visibility
- Render State

业务主键必须使用稳定业务 ID。

禁止使用 Three.js UUID 作为业务主键。

---

## 2.5 Module D：Material & Lighting System

延续 NEBULA CITY 的视觉方向：

- 深空蓝紫背景。
- 青色核心科技光。
- 紫色霓虹。
- 全息玻璃。
- 金色记忆线索。
- 科幻知识城区。

建立统一材质主题：

- Core Blue
- Neon Purple
- Holographic Cyan
- Memory Gold
- Deep Space

要求：

- 材质可复用。
- 主题可切换。
- 建筑状态可动态表现。
- 重要知识节点可视觉强调。
- 避免滥用高成本实时灯光。
- 避免每个 Mesh 重复创建材质。

---

## 2.6 Module E：R3F Scene Adapter

负责将 Render Scene Data 转换为 React Three Fiber 场景。

要求：

- API DTO 与 Render Data 分离。
- Adapter 负责数据转换。
- Scene Components 负责渲染。
- Mesh 不负责业务数据请求。
- useFrame 不负责 API 请求。
- 业务 ID 必须贯穿点击和选中流程。

必须兼容已有能力：

- 建筑点击识别。
- 选中高亮。
- 镜头聚焦。
- 详情面板。
- 城区定位。
- 全景恢复。
- 室内场景。

不要重复实现已经存在的交互系统。

### 异步加载

支持：

- GLB 异步加载。
- Suspense。
- Error Boundary。
- Asset Cache。
- 资源释放。
- 加载失败 fallback。

---

## 2.7 Module F：Performance & LOD

必须考虑：

- Frustum Culling
- LOD
- InstancedMesh
- GLB Cache
- Texture Reuse
- Meshopt / Draco（根据实际资产选择）
- 按需加载。
- 资源释放。

必须统一 DPR 控制。

当前项目已有 PerfGovernor，优先保留其作为唯一 DPR 管理者，禁止再引入第二套冲突控制系统。

性能指标至少包括：

- Draw Calls
- Triangles
- Visible Objects
- Loaded Assets
- Frame Time
- FPS

先建立基准，再做优化。

---

## 2.8 Module G：Scene Versioning & Incremental Assembly

支持：

- Scene Version
- Layout Revision
- Blueprint Version
- Asset Version
- Material Theme Version

场景发生变化时：

- 新增建筑只装配新增对象。
- 删除建筑只移除对应对象。
- 修改建筑只更新对应对象。
- 替换资产不应导致整个城市重建。
- 未变化对象尽量保持原有实例和状态。
- 相机状态不应因局部更新而无故重置。

---

## 2.9 安全与资产管理

必须检查：

- 资产 URI 合法性。
- 文件格式。
- 文件大小。
- 加载超时。
- 资源异常。
- 许可证信息。
- 不可信外部资产。
- 资源缓存和释放。

禁止直接加载任意不可信 URL。

---

## 2.10 测试要求

必须覆盖：

1. Asset Registry 测试。
2. Asset Selector 测试。
3. Fallback 测试。
4. Scene Assembly 测试。
5. Schema 测试。
6. Business ID 映射测试。
7. Scene Object Registry 测试。
8. Material Theme 测试。
9. Incremental Assembly 测试。
10. GLB Cache 测试。
11. Resource Disposal 测试。
12. LOD 测试。
13. 加载失败测试。
14. 旧版 33 建筑兼容测试。
15. 点击、选中、镜头聚焦、详情面板端到端测试。

### M5.4 最终验收标准

- 能读取 M5.3 Layout。
- 能根据资产规则自动选择模型。
- 缺少资产时能正常 fallback。
- 能生成完整 3D 城市。
- 城市建筑和道路位置符合 Layout。
- 点击建筑可以识别业务 ID。
- 原有高亮、镜头、详情功能正常。
- 支持局部更新。
- 不需要每次重新构建整个场景。
- 性能指标可观测。
- 旧版静态城市仍然兼容。

### M5.4 禁止事项

- 不重写整个 Three.js 场景。
- 不删除旧版 33 建筑。
- 不用 Mesh UUID 替代业务 ID。
- 不将 API 请求写进 useFrame。
- 不让 LLM 直接生成整个 Three.js 场景代码。
- 不因为资产缺失而阻塞场景生成。
- 不提前开发 M5.5 的完整学习闭环。

---

# PART 3 — M5.5
# Spatial Learning Interaction Engine

## 3.1 阶段目标

让 NEBULA CITY 从一个可以观察的 3D 知识城市，升级为一个真正可以帮助用户学习、记忆、测试和复习的 AI 空间学习系统。

简单理解：

M5.4 让用户可以进入知识城市。

M5.5 让用户在城市中学习知识，并通过主动回忆和间隔复习真正记住知识。

核心闭环：

EXPLORE → LEARN → ENCODE → RECALL → EVALUATE → REINFORCE

---

## 3.2 Module A：Spatial Navigation

实现空间导航。

功能：

- 城市漫游。
- 城区切换。
- 建筑进入。
- 房间探索。
- 知识点定位。
- 学习路线导航。
- 当前学习位置显示。
- 返回城市全景。

要求：

- 镜头移动有明确状态。
- 用户可以中断镜头动画。
- 支持导航历史。
- 导航状态与学习状态分离。
- 不能让高频 3D 动画引发整个 React 应用重渲染。

---

## 3.3 Module B：Knowledge Space Interaction

建立知识空间交互。

空间映射：

- 学科 → 城市 / 星球。
- 领域 → 城区。
- 主题 → 建筑。
- 概念 → 房间。
- 记忆线索 → 物品。
- 知识关系 → 道路 / 桥梁。

交互功能：

- 点击建筑查看主题。
- 进入建筑查看知识结构。
- 进入房间学习概念。
- 点击物品查看记忆线索。
- 查看知识依赖关系。
- 查看知识关联路径。

必须保证空间对象可以追溯到真实 KnowledgeNode。

---

## 3.4 Module C：Spatial Memory Encoding

实现空间记忆编码。

目标：

帮助用户把抽象知识转化成容易回忆的空间、图像和故事。

功能：

- AI 根据知识点生成记忆线索。
- 生成空间位置建议。
- 为抽象概念设计视觉隐喻。
- 生成记忆故事。
- 将知识点绑定到空间物品。
- 用户可以编辑和确认记忆线索。

例如：

学习 RAG 时：

- 检索器可以表现为图书馆入口。
- 向量数据库可以表现为知识档案室。
- 重排序可以表现为筛选大厅。
- 生成器可以表现为答案工作室。

要求：

- 记忆线索必须关联真实知识节点。
- AI 生成内容必须经过结构校验。
- 用户可编辑。
- 支持重新生成。
- 不能让错误的视觉隐喻替代准确知识定义。

---

## 3.5 Module D：Active Recall Engine

实现主动回忆系统。

核心理念：

不是反复阅读，而是让用户尝试在没有答案提示的情况下回忆知识。

功能：

- 根据知识节点生成问题。
- 支持选择题。
- 支持简答题。
- 支持口头回答（如果语音能力已有基础）。
- 支持查看答案。
- 支持答案解析。
- 支持知识关联追问。
- 支持错题回顾。

问题类型：

- 定义类。
- 原理类。
- 流程类。
- 对比类。
- 场景应用类。
- 架构设计类。

AI 评估必须有明确标准。

不能只依赖 LLM 返回一个分数。

至少需要：

- 标准答案。
- 评分维度。
- 关键知识点。
- 证据依据。
- 反馈建议。

---

## 3.6 Module E：Learning Progress Engine

建立学习进度系统。

每个知识节点需要记录：

- Learning Status
- Mastery Level
- Attempt Count
- Correct Count
- Incorrect Count
- Last Reviewed At
- Next Review At
- Learning Duration
- Confidence Level

用户能够看到：

- 已掌握知识。
- 待学习知识。
- 薄弱知识。
- 高频错误。
- 当前学习路线。
- 学习完成度。

掌握度不能只由阅读时长决定。

应结合答题结果、主动回忆表现、复习情况等数据。

---

## 3.7 Module F：Spaced Repetition Engine

实现间隔复习。

功能：

- 复习队列。
- 复习计划。
- 复习提醒。
- 复习优先级。
- 遗忘风险评估。
- 错误知识点重新安排。
- 用户主动调整复习时间。

可先采用成熟的间隔重复算法或简化的 SM-2 思路。

不要一开始就训练复杂的遗忘预测模型。

算法必须可解释、可测试、可调整。

复习调度需要考虑：

- 掌握程度。
- 最近答题表现。
- 连续正确次数。
- 错误次数。
- 上次复习时间。
- 知识重要程度。

---

## 3.8 Module G：Learning UI Integration

将学习系统整合进 3D 城市。

界面至少包括：

- 当前学习目标。
- 当前知识节点。
- 知识详情。
- 学习任务。
- 主动回忆面板。
- 答题反馈。
- 掌握度显示。
- 复习任务。
- 学习进度。
- 城市中的知识状态可视化。

视觉状态建议：

- 未学习：低亮度。
- 学习中：青色。
- 已掌握：稳定高亮。
- 薄弱知识：金色提醒。
- 待复习：动态提示。

颜色和动效必须有明确语义，不要只追求装饰。

---

## 3.9 Module H：Learning Record & Data Integrity

建立可靠的学习记录。

需要记录：

- User ID
- Knowledge Node ID
- Question ID
- Attempt ID
- Answer
- Evaluation
- Mastery Change
- Review Schedule
- Created At

要求：

- 用户数据隔离。
- 学习记录可追溯。
- 答题提交幂等。
- 重复提交不能重复增加学习次数。
- 评分失败不能产生错误掌握度。
- 复习计划更新必须保持事务一致性。

---

## 3.10 AI 能力与知识可靠性

AI 可以负责：

- 知识解释。
- 记忆故事生成。
- 记忆线索生成。
- 题目生成。
- 答案分析。
- 个性化学习建议。

程序负责：

- 数据持久化。
- 答题记录。
- 掌握度状态。
- 复习时间。
- 权限控制。
- 幂等。
- 学习进度计算。

AI 不得直接绕过业务服务修改核心学习记录。

所有 AI 生成内容都必须经过结构化输出校验。

---

## 3.11 测试要求

必须覆盖：

1. 空间导航状态测试。
2. KnowledgeNode 映射测试。
3. 记忆线索生成测试。
4. 记忆线索编辑测试。
5. 题目生成测试。
6. 主动回忆测试。
7. 答案评分测试。
8. 评分失败处理测试。
9. 掌握度更新测试。
10. 间隔复习算法测试。
11. 学习记录幂等测试。
12. 用户隔离测试。
13. 复习队列测试。
14. 前后端学习闭环 E2E 测试。

### M5.5 最终验收标准

用户能够：

1. 进入自己的知识城市。
2. 选择一个城区。
3. 进入一个主题建筑。
4. 进入知识房间。
5. 学习其中的知识点。
6. 查看 AI 生成的记忆线索。
7. 通过主动回忆回答问题。
8. 获得准确的反馈和解析。
9. 更新知识掌握度。
10. 获得下一次复习安排。
11. 在城市中看到自己的学习进度。

最终实现完整学习闭环。

### M5.5 禁止事项

- 不把阅读时长当成掌握度。
- 不让 AI 随意修改学习记录。
- 不把记忆故事当成知识事实。
- 不用单次答题决定长期掌握度。
- 不将导航状态和学习业务状态混为一谈。
- 不忽略重复提交和用户隔离。
- 不在没有数据基础时过早训练预测模型。

---

# PART 4 — 三阶段统一交付标准

每个阶段都必须提交以下内容：

## 4.1 代码交付

- 新增文件。
- 修改文件。
- 删除文件及删除原因。
- 核心模块说明。
- API 变化。
- 数据库变化。
- 配置变化。

## 4.2 测试交付

- 执行的测试命令。
- 测试通过数量。
- 测试失败数量。
- 跳过数量及原因。
- 未覆盖风险。
- 是否执行真实 PostgreSQL 测试。
- 是否执行前后端集成测试。

禁止只说“测试通过”，必须给出可验证证据。

## 4.3 架构交付

说明：

- 本阶段架构。
- 关键数据流。
- 核心模块职责。
- 与上游模块的依赖。
- 与下游模块的接口。
- 重要技术选型。
- 为什么采用该方案。
- 有哪些替代方案。

## 4.4 性能交付

有条件时提供：

- Token 消耗。
- 开发耗时。
- 测试耗时。
- 性能基准。
- 资源使用。
- 发现的性能瓶颈。

无法测量的指标明确标注 unavailable。

## 4.5 阶段交接

每个阶段完成后更新：

- CURRENT_STATUS.md
- CHANGELOG.md
- MODULE_DEPENDENCIES.md（如果依赖发生变化）
- 对应阶段交付报告

如果项目已有等效文档，直接更新，不重复创建。

---

# PART 5 — 三阶段执行顺序

必须严格按照以下顺序：

**M5.3 Procedural Layout Engine**

完成空间布局、碰撞检测、道路规划、确定性和增量更新。

↓

**M5.4 3D Asset & Scene Assembly**

完成资产管理、场景装配、R3F Adapter、交互兼容、性能优化。

↓

**M5.5 Spatial Learning Interaction Engine**

完成空间学习、记忆编码、主动回忆、掌握度和间隔复习。

不允许跳过阶段，不允许三个阶段同时大规模开发。

---

# PART 6 — DSH 执行指令

## 当前立即执行：M5.3

请先读取本项目已有的 M5.1、M5.2 相关架构和实现，不要重新读取整个仓库。

先完成以下工作：

1. 检查 M5.2 是否有完整可用的 World Planning Draft 输出。
2. 检查 M5.1 Blueprint 与 M5.2 Draft 的实际数据契约。
3. 找出 M5.3 所需的现有依赖。
4. 检查是否已有坐标、布局、几何、空间关系相关实现。
5. 给出 M5.3 的最短可靠实施计划。
6. 标记所有可能阻塞 M5.3 的上游问题。

第一轮只做分析与计划，不要立即开始大规模编码。

计划确认后，按照模块增量实施。

每完成一个核心模块：

- 运行对应测试。
- 记录修改文件。
- 更新必要文档。
- 不重复扫描整个仓库。

如果遇到阻塞：

- 提供证据。
- 说明影响。
- 给出最小解决方案。
- 不擅自扩大范围。

最终完成 M5.3 后，输出完整验收报告，并等待用户确认。

**当前只执行 M5.3，不执行 M5.4 和 M5.5。**

---

# 最终产品目标

NEBULA CITY 不应该只是一个 3D 展示 Demo。

它应该成为一个真正的数据驱动、AI 驱动、可持续演化的空间化知识系统：

Knowledge Acquisition
→ Knowledge Brain
→ World Planning
→ Procedural Layout
→ 3D World Assembly
→ Spatial Learning
→ Active Recall
→ Memory Reinforcement
→ World Evolution

知识是核心资产，3D 世界是知识的空间表达，AI 是知识获取与学习辅助引擎。

所有工程决策都应围绕这个长期产品目标展开。