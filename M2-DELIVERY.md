# NEBULA CITY — M1.2 / M1.3 交付记录

## 范围

基于现有项目继续开发，未重建、未破坏 M1.1 视觉。对应 `M2.md` 五项任务：建筑交互系统、城区导航、建筑详情面板、建筑内部空间、产品 UI 优化。

## 实现概览

- 建筑元数据：每栋楼唯一 `id / name / kind / districtId / description / knowledgeNodeIds / masteryStatus`，数据与渲染分离（`src/data/cityData.ts`、`src/data/knowledge.ts`、`src/types/city.ts`）。
- 交互：点击建筑 → 选中高亮（地面双环 + 上升扫描）+ 平滑镜头聚焦 → 右侧 Inspector；点击城区 → 镜头移动 + 城区高亮 + 介绍卡；RESTORE CITY VIEW 恢复全景。
- 相机：可中断的命令队列（`src/engine/camera/CameraRig.tsx`），seq 单调递增，连续点击不会状态串线；`easeInOutCubic`。
- 知识：Inspector 与室内节点均可打开知识详情弹层；明确标注「静态知识展示 · 学习进度系统尚未接入」。
- 室内场景：中央旋转知识核心 + 三层轨道环 + 环形栅格柱 + 多个悬浮知识交互点；进入/退出按钮。
- UI：保留 HUD 设计语言，新增面板收起、城区介绍、Inspector 增强、知识弹层、室内 HUD、小屏适配。

## 验收核对（CDP 真实浏览器，Chrome headless + SwiftShader）

| 验收项 | 结果 | 证据 |
|---|---|---|
| 点击四个城区定位 | 通过 | `m2-report.json` DISTRICT_0..3：active 正确、介绍卡标题正确、camera target 对应四区中心 |
| 恢复全景 | 通过 | RESTORE：active 全 false、camera 回到 [430,305,470]/target[0,62,0] |
| 点击建筑识别正确 ID | 通过 | BUILDING_CLICK：`core-ai-tower`；BUILDING_CLICK_2：`python-backend-07` |
| 镜头平滑聚焦建筑 | 通过 | camera seq 递增，位置/目标随点击变化；无 clamp 漂移 |
| 详情面板显示对应数据 | 通过 | Inspector name/type/status/nodes/desc 与建筑数据一致 |
| 进入/退出室内 | 通过 | ENTER_INTERIOR mode=interior；EXIT_INTERIOR mode=city，返回原建筑选中 |
| 连续点击不同建筑 | 通过 | 两次点击 ID 不同、Inspector 更新正确 |
| 刷新后基础城市正常 | 通过 | RELOAD mode=city、canvas 存在、33 建筑、无 console/page error |
| 知识点详情 | 通过 | INSPECTOR_NODE / INTERIOR_NODE 均弹出「错误处理中间件」 |
| 无关键控制台错误 | 通过 | CONSOLE_ERRORS []、PAGE_ERRORS [] |

截图（`.shots/`）：`m2-01-overview.png`（全景）、`m2-02-district.png`（城区聚焦）、`m2-03-building.png`（建筑选中+Inspector）、`m2-04-interior.png`（室内）、`m2-05-knowledge.png`（知识弹层）、`m2-06-reload.png`（刷新恢复）。原始验证报告：`apps/web/.shots/m2-report.json`，脚本：`apps/web/.shots/verify-m2.mjs`。

## 构建

- `pnpm run typecheck`：通过。
- `pnpm run build`：通过；仅有 chunk >500 kB 的 Vite 提示（3D 引擎体积，非错误）。

## 已知限制

- HUD 的 `DRAW/TRIS` 数值在软件渲染与后处理 autoReset 下偏低/不稳定；M1.1 已记录，不作为验收硬指标。
- SwiftShader 下 FPS 约 1–3，不代表真实 GPU 性能。
- 室内交互点的标签在近距离会互相重叠；不影响点击与详情打开。

## 文件修改清单

修改：
- `apps/web/src/types/city.ts`
- `apps/web/src/data/cityData.ts`
- `apps/web/src/engine/SceneCanvas.tsx`
- `apps/web/src/engine/city/buildings/BuildingInstance.tsx`
- `apps/web/src/engine/camera/CameraRig.tsx`（新建后修改）
- `apps/web/src/engine/camera/focus.ts`（新建后修改）
- `apps/web/src/engine/interior/InteriorScene.tsx`（新建后修改）
- `apps/web/src/App.tsx`
- `apps/web/src/ui/DistrictPanel.tsx`
- `apps/web/src/ui/Inspector.tsx`
- `apps/web/src/ui/StatusBar.tsx`
- `apps/web/src/ui/styles.css`

新建：
- `apps/web/src/data/knowledge.ts`
- `apps/web/src/ui/KnowledgeDetail.tsx`
- `apps/web/src/ui/InteriorOverlay.tsx`
- `apps/web/.shots/verify-m2.mjs`
- `apps/web/.shots/m2-report.json`
- 截图 `apps/web/.shots/m2-01-overview.png` ～ `m2-06-reload.png`

未做：不伪造知识学习状态持久化；未接入真实后端/学习进度系统。
