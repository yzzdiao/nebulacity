/**
 * M5.8.2 — 召唤师峡谷 GLB 场景体检（纯函数，可在测试与浏览器内共用）。
 *
 * 任务书 §9.2 要求处理：加载失败、资源路径错误、模型缺失、材质异常、
 * 模型比例异常、组件卸载后的资源释放。本文件只做判定，不做副作用。
 */
import { RIFT_MAP_LAYOUT, type Confidence } from './map-layout.config';

export type RiftSceneStatus = 'ok' | 'empty' | 'scale_anomaly' | 'material_anomaly' | 'missing_materials';

export interface RiftSceneStats {
  meshCount: number;
  vertexCount: number;
  materialCount: number;
  namedCount: number;
  /** 包围盒尺寸：世界 XZ 平面跨度与 Y 跨度 */
  extentX: number;
  extentY: number;
  extentZ: number;
  unprefixedObjectCount: number;
}

export interface RiftSceneCheckResult {
  stats: RiftSceneStats;
  statuses: RiftSceneStatus[];
  /** 若为 scale_anomaly，给出建议的修正缩放系数（maxDim → expectedExtentXZ） */
  scaleFix: number | null;
  messages: string[];
}

/** 计算三轴 aabb（传入每点坐标的 min/max）。 */
export function extentOf(min: [number, number, number], max: [number, number, number]) {
  return {
    extentX: max[0] - min[0],
    extentY: max[1] - min[1],
    extentZ: max[2] - min[2],
  };
}

/**
 * 体检规则（与 MAP_PARAMETER_REGISTRY 的 ESTIMATED 口径一致）：
 * - meshCount === 0 → empty（模型缺失/空场景）
 * - XZ 最大跨度与 expectedExtentXZ(1024) 偏差 > 10% → scale_anomaly，给出 scaleFix
 * - materialCount === 0 → missing_materials
 * - vertexCount === 0 → material_anomaly（几何无顶点，无法渲染）
 * - 有对象未用 SR_ 前缀 → 记录（不改名、不判失败，仅提示）
 */
export function checkRiftScene(stats: RiftSceneStats): RiftSceneCheckResult {
  const statuses: RiftSceneStatus[] = [];
  const messages: string[] = [];
  let scaleFix: number | null = null;
  const expected = RIFT_MAP_LAYOUT.assets.expectedExtentXZ;
  const maxDim = Math.max(stats.extentX, stats.extentZ);

  if (stats.meshCount === 0) {
    statuses.push('empty');
    messages.push('GLB 中没有任何 Mesh（模型缺失或文件为空场景）');
  }
  if (Math.abs(maxDim - expected) / expected > 0.1) {
    statuses.push('scale_anomaly');
    scaleFix = maxDim > 0 ? expected / maxDim : null;
    messages.push(
      `XZ 跨度 ${maxDim.toFixed(1)} 与期望 ${expected} 偏差超过 10%（比例异常）`,
    );
  }
  if (stats.materialCount === 0) {
    statuses.push('missing_materials');
    messages.push('GLB 无任何材质槽（材质缺失）');
  }
  if (stats.vertexCount === 0) {
    statuses.push('material_anomaly');
    messages.push('几何顶点数为 0（无法渲染）');
  }
  if (stats.unprefixedObjectCount > 0) {
    messages.push(`${stats.unprefixedObjectCount} 个对象未采用 SR_ 命名前缀`);
  }
  if (statuses.length === 0) {
    statuses.push('ok');
    messages.push(
      `场景可渲染：${stats.meshCount} meshes / ${stats.vertexCount} verts / ${stats.materialCount} materials`,
    );
  }
  return { stats, statuses, scaleFix, messages };
}

/** 置信度合法值校验（供配置单测使用）。 */
export const CONFIDENCE_VALUES: Confidence[] = ['VERIFIED', 'ESTIMATED', 'UNKNOWN'];
