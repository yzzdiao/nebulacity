/**
 * M5.8.3 — 召唤师峡谷环境区域配置与「按区域组织 / 按需显示」工具（纯数据 + 纯函数）。
 *
 * - 唯一配置源：./environment.config.json（Blender 构建脚本 m5_8_3_environment.py 读取同一文件）。
 * - 本文件不依赖 React，也不触碰任何知识节点 / 业务 ID；地图仍是可替换视觉层。
 * - 环境 GLB 内对象命名：SR_{REGION}_{CATEGORY}_{OBJECT}_{INDEX}，据此归组到显示区域。
 */
import * as THREE from 'three';
import rawConfig from './environment.config.json';

export interface ForestRegionBoundary {
  type: 'circle' | 'ring' | 'polyline_band';
  center?: [number, number];
  radius?: number;
  radiusRange?: [number, number];
  path?: [number, number][];
  offsetRange?: [number, number];
  tRange?: [number, number];
}

export interface ForestRegionConfig {
  id: string;
  label: string;
  regionBoundary: ForestRegionBoundary;
  density: number;
  minSpacing: number;
  maxSpacing: number;
  scaleRange: [number, number];
  rotationRange: [number, number];
  maxCount: number;
  seed: number;
  treeTypes: Record<string, number>;
  clearance: Record<string, number>;
}

export interface ForestDistributionConfig {
  randomSeed: number;
  maxPlacementAttempts: number;
  exclusionZones: Record<string, Record<string, number>>;
  regions: ForestRegionConfig[];
}

export interface BrushRegionConfig {
  regionId: string;
  position: [number, number];
  rotation: number;
  scale: [number, number];
  shape: 'ellipse' | 'strip';
  radius: [number, number];
  density: number;
  assetVariant: string;
  maxBlades: number;
  seed: number;
}

export interface EnvironmentConfig {
  version: string;
  description: string;
  confidence: 'VERIFIED' | 'ESTIMATED' | 'UNKNOWN';
  seed: number;
  forest: ForestDistributionConfig;
  brushRegions: BrushRegionConfig[];
  rocks: {
    randomSeed: number;
    maxPlacementAttempts: number;
    exclusionZones: Record<string, number>;
    regions: Array<Record<string, unknown>>;
  };
  cliffs: Array<Record<string, unknown>>;
  walls: Array<Record<string, unknown>>;
  baseWalls: Record<string, unknown>;
  pits: Record<string, Record<string, unknown>>;
}

export const ENVIRONMENT_CONFIG = rawConfig as unknown as EnvironmentConfig;

/** 区域注册表：按先后顺序用前缀匹配对象所属显示区域。 */
export const ENV_DISPLAY_REGIONS: ReadonlyArray<{ id: string; label: string; prefixes: string[] }> = [
  { id: 'BLUETOP_JG', label: '蓝色方上半野区', prefixes: ['SR_BLUETOP_JG_'] },
  { id: 'BLUEBOT_JG', label: '蓝色方下半野区', prefixes: ['SR_BLUEBOT_JG_'] },
  { id: 'REDTOP_JG', label: '红色方上半野区', prefixes: ['SR_REDTOP_JG_'] },
  { id: 'REDBOT_JG', label: '红色方下半野区', prefixes: ['SR_REDBOT_JG_'] },
  { id: 'BLUE_BASE', label: '蓝色方基地与地标', prefixes: ['SR_BLUE_BASE_', 'SR_BLUE_LANDMARK_'] },
  { id: 'RED_BASE', label: '红色方基地与地标', prefixes: ['SR_RED_BASE_', 'SR_RED_LANDMARK_'] },
  { id: 'DRAGON_PIT', label: '龙坑', prefixes: ['SR_DRAGON_PIT_'] },
  { id: 'BARON_PIT', label: '男爵坑', prefixes: ['SR_BARON_PIT_'] },
  { id: 'TURRETS', label: '防御塔（22 座）', prefixes: ['SR_TOWER_'] },
  { id: 'RIVER', label: '河道、河岸与河道环境', prefixes: ['SR_RIVER_'] },
  { id: 'TOP', label: '上路及周边', prefixes: ['SR_TOP_'] },
  { id: 'MID', label: '中路及周边', prefixes: ['SR_MID_'] },
  { id: 'BOT', label: '下路及周边', prefixes: ['SR_BOT_'] },
  { id: 'TERRAIN', label: '地形基底', prefixes: ['SR_TERRAIN_'] },
];

export type EnvRegionId = (typeof ENV_DISPLAY_REGIONS)[number]['id'];

const GLOBAL_PREFIX = 'SR_';

/** 根据对象名判断所属显示区域；非 SR_ 对象返回 null（保持可见）。 */
export function regionOfObject(name: string): EnvRegionId | null {
  if (!name || !name.startsWith(GLOBAL_PREFIX)) return null;
  for (const r of ENV_DISPLAY_REGIONS) {
    for (const p of r.prefixes) {
      if (name.startsWith(p)) return r.id;
    }
  }
  return null;
}

export interface RegionVisibilitySummary {
  /** 每个区域匹配到的对象数（含当前被隐藏的） */
  counts: Record<string, number>;
  visible: Record<string, number>;
  hidden: number;
}

/**
 * 按区域设置可见性（按需显示）：
 * - visibleRegions 为 null / undefined → 全部显示；
 * - 传入区域 ID 数组 → 仅显示这些区域的环境对象（未匹配区域的对象保持原可见性）。
 */
export function setRegionVisibility(
  root: THREE.Object3D,
  visibleRegions: readonly string[] | null | undefined,
): RegionVisibilitySummary {
  const allowAll = !visibleRegions || visibleRegions.length === 0;
  const allow = allowAll ? null : new Set(visibleRegions);
  const summary: RegionVisibilitySummary = { counts: {}, visible: {}, hidden: 0 };
  root.traverse((obj) => {
    const region = regionOfObject(obj.name);
    if (!region) return;
    summary.counts[region] = (summary.counts[region] ?? 0) + 1;
    const shouldShow = allowAll || (allow !== null && allow.has(region));
    obj.visible = shouldShow;
    if (shouldShow) summary.visible[region] = (summary.visible[region] ?? 0) + 1;
    else summary.hidden += 1;
  });
  return summary;
}

/** 统计场景内各显示区域的对象数（只读）。 */
export function summarizeRegionObjects(root: THREE.Object3D): Record<string, number> {
  const counts: Record<string, number> = {};
  root.traverse((obj) => {
    const region = regionOfObject(obj.name);
    if (region) counts[region] = (counts[region] ?? 0) + 1;
  });
  return counts;
}

/** 森林间距公式（与 Blender 构建脚本一致）：density 越高，间距越小。 */
export function forestSpacingOf(region: ForestRegionConfig): number {
  return region.maxSpacing - region.density * (region.maxSpacing - region.minSpacing);
}