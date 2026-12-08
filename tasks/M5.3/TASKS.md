# M5.3 Procedural Layout Engine — 拆分任务索引（11 张卡）

> 依据 `../M5.3.md`（400 行）§4–§14 与 §17 交付物拆分。**未开始执行**，仅为后续任务提供九字段索引。
> 开工时把对应行复制成独立卡（`tasks/_TEMPLATE.md`），完成后写 `tasks/handoffs/M5.3-NN.md`。
> 拆分原则：每张卡只覆盖一个可独立验证的算法模块，互不相关的功能不合并。

---

## 0. 全局约束（所有 M5.3 卡共用，不逐卡重复）

- 输入：M5.2 已确认的 `World Planning Draft` + M5.1 `WorldBlueprint`；**只读**，不改 M5.1/M5.2 核心契约。
- 输出：`Spatial Layout Result`，**独立于 Three.js**（坐标 + 尺寸 + 路由数据，不含 Mesh）。
- 稳定 ID 追溯上游 Blueprint / Planning Draft；确定性可复现；支持增量更新不重置未变对象。
- 不破坏 33 栋静态城市兼容；不引微服务；不引 LangGraph；不改数据库以外的数据结构。
- 测试口径：Quick Check / Module Check / Full Audit（见 `DEVELOPMENT_RULES.md` §2），绿灯需带命令与计数。

---

## 1. 任务卡九字段索引

| task_id | task_goal | scope（含 / 不含） | input_dependencies | relevant_files | expected_output | acceptance_criteria | test_plan | risk |
|---|---|---|---|---|---|---|---|---|
| **M5.3-01** | 审查 M5.1/M5.2 契约并定坐标规范 | 含：§2 审查 + §4 坐标系与量化规则；不含：任何布局算法 | M5.1/M5.2 交付文档、`world/schemas.py` | `world/schemas.py` `world_planning/schemas.py` `docs/03-3d-world-spec.md` | 坐标规范文档 + `AlgorithmConfig` Schema | 坐标轴/单位/量化步长有明确定义；与现有 `Point2D{x,z}` 与 0.5u 量化一致 | Quick: `compileall`；Module: `test_world.py` | medium |
| **M5.3-02** | 城区布局引擎 | 含：§5 城区位置/边界/半径；不含：建筑摆放 | 01 坐标规范 + Blueprint.districts | `world/layout.py`(复用 `_district_center`) | `district_layouts` 计算函数 | 城区无非法重叠；同输入同坐标；按 domain 稳定 ID | Quick + Module(`test_world.py`) | medium |
| **M5.3-03** | 建筑摆放引擎 | 含：§6 建筑位置/朝向/尺寸；不含：碰撞解算 | 02 + Blueprint.buildings | `world/layout.py`(`_slot_positions`/`_building_size`) | `building_layouts` | 每栋规划建筑有布局；位于所属城区内；坐标是量化步长整数倍 | Quick + Module | medium |
| **M5.3-04** | 几何与碰撞引擎 | 含：§7 包围盒/碰撞检测与解算；不含：道路 | 03 + `KIND_ENVELOPE` | `world/layout.py`(`_resolve_collisions`) | 碰撞检测 + 解算器（可独立跑） | 解算后无非法重叠；收敛或显式 warning；O(n²) 有上限说明 | Quick + Module + 100/500/1000 规模基准 | high |
| **M5.3-05** | 道路与语义路由生成 | 含：§8 道路生成；不含：建筑几何 | 02/03 + `SpatialConnection` | `world/mapping.py`(`_CONNECTION_TABLE`) | `physical_routes` | 端点合法；六关系形态可区分；道路不穿越建筑；方向可追溯 | Quick + Module(`test_world.py` 连接断言) | high |
| **M5.3-06** | 布局优化 | 含：§9 质量评分与迭代改进；不含：新算法替换 | 02–05 的布局结果 | 新建 `layout/optimizer.py` | `quality_report` + 优化器 | 评分可解释；优化不破坏确定性；不降低 04/05 的硬约束 | Quick + Module | medium |
| **M5.3-07** | 确定性与增量更新 | 含：§10 同输入复现 + 局部重建；不含：持久化 | 01–06 | `world/builder.py`(`diff_against`) | 增量 diff + 稳定 ID 策略 | 同版本同配置逐字节一致；新增节点不位移既有对象；不重置未变对象 | Quick + Module(`test_world.py` 增量组) | high |
| **M5.3-08** | Spatial Layout Result Schema | 含：§11 结果数据结构；不含：生成逻辑 | 01–07 的产出形状 | `world/schemas.py`(参照) | `SpatialLayoutResult` Pydantic Schema + TS 契约 | §11 的 15 字段齐全；无 Three.js 类型；可 JSON 往返 | Quick: `compileall` + `tsc`；Module: schema 往返测试 | low |
| **M5.3-09** | Layout Validation | 含：§12 十一项校验；不含：生成 | 08 Schema + 02–07 结果 | `world_planning/validator.py`(参照) | `layout_validation` 模块 | §12 十一项全覆盖；校验不通过不得发布；结构化报告 | Quick + Module | high |
| **M5.3-10** | 持久化与 API | 含：§13 Job/Result/Report 端点 + migration；不含：算法 | 08/09 + 现有 Store/Pg 架构 | `models/` `api/v1/` `alembic/versions/` | 新表 migration + 端点 + 幂等/乐观锁 | 禁用进程内字典；用户隔离；双库迁移往返 EXIT 0；版本冲突检测 | Quick + Module + **Full Audit**(迁移+全量) | high |
| **M5.3-11** | 性能基准 + 交付 + M5.4 交接 | 含：§14 基准 + §17 十二项交付；不含：新功能 | 01–10 全部 | `docs/` + 根目录交付文档 | 性能基准报告 + 架构/算法/交接文档 | 100/500/1000 建筑有真实测量；不虚构数据；§17 十二项齐全 | Quick + Module + Full Audit | medium |

---

## 2. 依赖顺序（箭头 = 必须在前）

```
01 → 02 → 03 → 04 ┐
             05 ──┼→ 06 → 07 → 08 → 09 → 10 → 11
                  ┘
```
- 02/03 可并行；04/05 依赖 03 但彼此可并行；其余串行。
- 每完成一张卡立即写交接报告，下一张只读交接报告 + 直接依赖卡，不重审前面全部。

## 3. 拆分理由（为什么不合并）

- **04 碰撞 / 05 道路 / 06 优化**是三类不同的失败模式（几何重叠、拓扑不可达、质量退化），合并会让测试判据互相掩盖。
- **09 校验**必须独立于 02–07 生成，否则「自己验自己」等于没验。
- **10 持久化**涉及 migration 与双库往返，属 Full Audit，不能跟算法卡混在一个 Quick Check 里。
- **11 性能**需要真实测量，依赖前面全部稳定后才跑，提前跑会得到无意义数据。
