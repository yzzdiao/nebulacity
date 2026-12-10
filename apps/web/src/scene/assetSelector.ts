/**
 * Module B — Building Asset Selector（M5.4 §三B）。
 *
 * **核心约束**：选择器是**纯函数 + 打分**，不是「查表命中就用、没命中就失败」。
 * §三B 要求按 type / theme / district theme / footprint / height / style /
 * bounds / version 八个维度选，同时又要求「没有匹配资产时用程序化 fallback，
 * 不能因为缺少模型导致整个城市装配失败」。这两条合起来只能是一个**总是返回
 * 某个资产**的评分函数：候选全部不达标时退到程序化资产，而不是返回 null。
 *
 * **为什么不让 LLM 选资产**（§七「不让 LLM 直接生成整个场景代码」的延伸）：
 * 资产选择必须可复现 —— 同一份 Layout 装配两次要得到同一份 Scene Data。
 * 打分函数是确定性的；让模型参与就做不到。
 */
import type { AssetDescriptor, AssetRegistry } from './assetRegistry';
import { BUILDING_TYPE_TO_ASSET, ROUTE_KIND_TO_ASSET } from './assetRegistry';
import type { BuildingPlacement } from '@/types/layout';

/** 选择结果：`fallback` 为 true 表示「没有合适资产，用了程序化兜底」。 */
export interface AssetSelection {
  asset: AssetDescriptor;
  score: number;
  fallback: boolean;
  /** 为什么选它/为什么降级。写进 `AssetLoadingReport`，供人排查。 */
  reason: string;
}

export interface SelectionCriteria {
  buildingType: string;
  /** 语义主题（来自 M5.2 的 `buildingTheme`，若上游提供）。 */
  semanticTheme?: string;
  /** 城区主题（`district.name` 或 `domainId`）。 */
  districtTheme?: string;
  footprint: { width: number; depth: number; height: number };
  visualStyle?: string;
}

/** 尺寸适配度：资产名义尺寸与目标尺寸的比值，越接近 1 越好，按对数距离给分。 */
function sizeFit(
  asset: AssetDescriptor,
  target: { width: number; depth: number; height: number },
): number {
  const ratios = [
    asset.bounds.width / Math.max(0.001, target.width),
    asset.bounds.depth / Math.max(0.001, target.depth),
    asset.bounds.height / Math.max(0.001, target.height),
  ];
  // 三个维度都要看：只看高度会让「又扁又宽的数据中心」被选成一栋瘦塔。
  let penalty = 0;
  for (const r of ratios) {
    penalty += Math.abs(Math.log(Math.max(0.05, Math.min(20, r))));
  }
  return Math.max(0, 1 - penalty / 9);
}

/** 标签命中：type 与主题都靠 tags 匹配，避免维护第二套分类字段。 */
function tagFit(asset: AssetDescriptor, criteria: SelectionCriteria): number {
  let score = 0;
  if (asset.tags.includes(criteria.buildingType)) score += 0.5;
  if (criteria.semanticTheme && asset.tags.some((t) => t.toLowerCase() === criteria.semanticTheme!.toLowerCase())) {
    score += 0.2;
  }
  if (criteria.districtTheme && asset.material.theme === criteria.districtTheme) score += 0.15;
  if (criteria.visualStyle && asset.tags.includes(criteria.visualStyle)) score += 0.15;
  return score;
}

/** 版本新鲜度：同分时偏向 manifest 版本更高的资产（改资产后自然生效）。 */
function versionFit(asset: AssetDescriptor, registry: AssetRegistry): number {
  return asset.version === registry.manifestVersion ? 0.05 : 0;
}

const FALLBACK_BY_TYPE: Record<string, string> = {
  'knowledge-tower': 'proc.bld.core',
  'research-building': 'proc.bld.lab',
  'data-center': 'proc.bld.archive',
  'residential-tower': 'proc.bld.block',
  'energy-core': 'proc.bld.bridge',
};

const ULTIMATE_FALLBACK = 'proc.bld.block';

/**
 * 「类型未知」的哨兵值。
 *
 * 区分两种情况，它们的期望行为不同：
 *  - **类型未指定**（`''`/`unspecified`）→ 尺寸与标签打分是唯一线索，判定为
 *    `fallback=false` 的正常匹配；
 *  - **类型明确但没登记**（如上游新增了 `quantum-forge` 而我们还没做资产）→
 *    这属于「缺模型」，必须记进 `AssetLoadingReport.fallbackCount` 让人看见，
 *    否则「城里多了一栋用错模型的楼」会静默通过。
 */
const UNSPECIFIED_TYPES = new Set(['', 'unspecified', 'unknown', 'any', '*']);

/**
 * 选资产。
 *
 * 顺序（每一步都有明确退路，全程不抛异常）：
 *  1. 精确 type 映射命中且资产存在 → 采用，`fallback=false`。
 *  2. 否则在整个 `building` 类里打分（尺寸 0.65 + 标签 0.30 + 版本 0.05），
 *     最高分 > `MIN_SCORE` 才采用。
 *  3. 都达不到 → 该 type 的程序化兜底；再不行 → `proc.bld.block`。
 */
export function selectBuildingAsset(
  criteria: SelectionCriteria,
  registry: AssetRegistry,
  options: { minScore?: number } = {},
): AssetSelection {
  const minScore = options.minScore ?? 0.45;

  const exactId = BUILDING_TYPE_TO_ASSET[criteria.buildingType];
  if (exactId) {
    const exact = registry.get(exactId);
    if (exact) {
      return { asset: exact, score: 1, fallback: false, reason: `exact type map: ${criteria.buildingType}` };
    }
  }

  const candidates = registry.list({ assetType: 'building' });
  let best: AssetDescriptor | null = null;
  let bestScore = -1;
  for (const asset of candidates) {
    const score =
      sizeFit(asset, criteria.footprint) * 0.65 + tagFit(asset, criteria) * 0.3 + versionFit(asset, registry);
    // 平手时按 assetId 字典序，保证确定性（Map 迭代顺序依赖插入顺序，不可依赖）。
    if (score > bestScore || (score === bestScore && best && asset.assetId < best.assetId)) {
      best = asset;
      bestScore = score;
    }
  }

  if (best && bestScore >= minScore) {
    // 类型明确但没登记 → 分够了也算「降级」：这是缺资产，不是正常匹配。
    const typeUnknown = UNSPECIFIED_TYPES.has(criteria.buildingType.trim().toLowerCase());
    if (typeUnknown) {
      return { asset: best, score: bestScore, fallback: false, reason: `scored ${bestScore.toFixed(3)}` };
    }
    return {
      asset: best,
      score: bestScore,
      fallback: true,
      reason: `no asset registered for type ${criteria.buildingType}; scored ${bestScore.toFixed(3)} on ${best.assetId}`,
    };
  }

  const fallbackId = FALLBACK_BY_TYPE[criteria.buildingType] ?? ULTIMATE_FALLBACK;
  const fallbackAsset = registry.get(fallbackId) ?? registry.get(ULTIMATE_FALLBACK);
  if (!fallbackAsset) {
    // 连兜底都没有说明资产清单本身坏了 —— 这是配置错误，必须显式失败。
    throw new Error(`asset registry has no fallback asset (${fallbackId} / ${ULTIMATE_FALLBACK})`);
  }
  return {
    asset: fallbackAsset,
    score: Math.max(0, bestScore),
    fallback: true,
    reason: `no candidate above ${minScore} for ${criteria.buildingType}; using ${fallbackAsset.assetId}`,
  };
}

/** 从 Layout 的 `BuildingPlacement` 构造选择条件。 */
export function criteriaOf(placement: BuildingPlacement, districtTheme?: string): SelectionCriteria {
  return {
    buildingType: placement.buildingType,
    districtTheme,
    footprint: {
      width: placement.footprint.width,
      depth: placement.footprint.depth,
      height: placement.footprint.height,
    },
  };
}

/** 路/桥也走选择器：按 `RouteKind` 精确映射，缺失则退到 `local_road`。 */
export function selectRouteAsset(kind: string, registry: AssetRegistry): AssetDescriptor {
  const id = ROUTE_KIND_TO_ASSET[kind] ?? 'proc.road.local';
  const asset = registry.get(id) ?? registry.get('proc.road.local');
  if (!asset) {
    throw new Error('asset registry is missing proc.road.local');
  }
  return asset;
}
