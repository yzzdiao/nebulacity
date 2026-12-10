/**
 * Module H — LOD 判定（M5.4 §三H）。
 *
 * **纯函数、零副作用、无 three 依赖**：给相机距离与资产的 LOD 配置，返回该用哪一档。
 * 这样 LOD 策略可以在没有 WebGL 的环境里测，也不会因为「调 LOD」而意外改动渲染器状态
 * （DPR / 阴影 / 后处理仍只归 `PerfGovernor`，§三H）。
 *
 * **为什么不用 drei 的 `<Detailed>`**：那个组件按距离挂载/卸载子树，
 * 每次切档会重建 material —— 我们的材质来自全城共享的 `MaterialPool`，
 * 重建会打断实例复用并触发 shader 重编译。这里只**返回档位**，
 * 由渲染层决定怎么用（当前程序化资产是全档同精度，切换成本为零）。
 */
import type { AssetDescriptor, LODLevel } from './assetRegistry';

export interface LodConfig {
  levels: Record<LODLevel, number>;
  /** 升序距离门槛。`[]` 表示不切档（程序化资产）。 */
  distances: number[];
}

export interface LodDecision {
  level: LODLevel;
  /** 该档位的细分倍数（程序化资产据此决定几何细分）。 */
  detail: number;
  /** 是否超出最远门槛（可跳过的对象）。 */
  culled: boolean;
  /** 命中的门槛索引；-1 = 未命中任何门槛（不切档）。 */
  bucket: number;
}

/** 档位顺序：距离越远档越低。 */
const ORDER: LODLevel[] = ['high', 'medium', 'low'];

/**
 * 按距离选档。
 *
 * 规则：`distances` 升序，长度 N，则档位索引 = 第一个 `distance < distances[i]` 的 i，
 * 都没命中 → 最后一档（`low`）。`distance` 为非有限值或负数时按 0 处理（保守取最高档），
 * 不返回 `culled` —— 距离异常不等于对象该消失。
 */
export function resolveLod(config: LodConfig | null, distance: number): LodDecision {
  const safeDistance = Number.isFinite(distance) && distance > 0 ? distance : 0;

  if (!config || config.distances.length === 0) {
    return { level: 'high', detail: config?.levels.high ?? 1, culled: false, bucket: -1 };
  }

  let bucket = -1;
  for (let i = 0; i < config.distances.length; i += 1) {
    if (safeDistance < config.distances[i]) {
      bucket = i;
      break;
    }
  }

  // 超过最后一道门槛：仍取最低档（不删对象）。真正的剔除交给 frustum culling。
  if (bucket === -1) bucket = config.distances.length;
  const level = ORDER[Math.min(bucket, ORDER.length - 1)];
  return { level, detail: config.levels[level] ?? 1, culled: false, bucket };
}

/** 从资产描述符取 LOD 配置。程序化资产是 `FLAT_LOD`（`distances: []`）。 */
export function lodOf(asset: AssetDescriptor): LodConfig | null {
  return asset.lod;
}

/**
 * 一批对象的可见性裁剪（§三H Frustum Culling 的装配侧判断）。
 *
 * **只按半径做粗筛**：真正的视锥剔除交给 three 的 `frustumCulled`（GPU 前的 CPU 剪裁）。
 * 这里剔除的是「装配层已知不该出现」的对象 —— 比如城区开关关掉、实体被显式隐藏。
 * 用一个球判据而不是完整视锥，是因为装配层没有相机矩阵，也不该有（§三F DTO 与渲染分离）。
 */
export interface CullCandidate {
  position: [number, number, number];
  radius: number;
  visible: boolean;
}

export function visibleWithin(
  candidates: CullCandidate[],
  camera: [number, number, number],
  maxDistance: number,
): CullCandidate[] {
  const limitSq = maxDistance * maxDistance;
  return candidates.filter((c) => {
    if (!c.visible) return false;
    const dx = c.position[0] - camera[0];
    const dy = c.position[1] - camera[1];
    const dz = c.position[2] - camera[2];
    const reach = maxDistance + c.radius;
    return dx * dx + dy * dy + dz * dz <= limitSq + reach * reach;
  });
}

/**
 * LOD 统计：一眼看出「现在几个对象在最高档」。
 *
 * 验收要的是能贴进报告的分布，不是一个均值 —— 均值会把「全低档」和
 * 「一半高档一半低档」混成同一个数。
 */
export function lodHistogram(decisions: LodDecision[]): Record<LODLevel, number> {
  const out: Record<LODLevel, number> = { high: 0, medium: 0, low: 0 };
  for (const d of decisions) out[d.level] += 1;
  return out;
}
