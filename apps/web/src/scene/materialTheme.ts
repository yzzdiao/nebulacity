/**
 * Module E — Material & Lighting Theme System（M5.4 §三E）。
 *
 * **设计的核心问题**：现有 `engine/materials.ts` 已经建了 12 个共享材质，按
 * 选区色（青/紫/蓝/琥珀）取 glow。§三E 要求五套主题（Core Blue / Neon Purple /
 * Holographic Cyan / Memory Gold / Deep Space）且「主题切换」。两套东西如果并行，
 * 就会出现「材质池里的 12 个」与「主题里的 5 套」互相覆盖，谁后设置谁赢。
 *
 * **解法：主题是材质的**参数**,不是另一套材质。** 一个主题只持有颜色/强度这些
 * 数值；渲染时把数值喂给共享材质实例（或按主题缓存少量变体）。这样：
 *  - 材质仍然是「全局只创建一次」（保住 M1 的性能约定）；
 *  - 切主题只改变量，不重新分配材质 → 不触发 shader 重编译；
 *  - `MaterialPool` 一个字段都不用改。
 *
 * **主题切换的落地方式**：`resolveThemeMaterial(basePool, slot, theme)` 返回池中
 * 材质并就地写入主题色。**副作用是「同一材质被多主题共用」时会互相污染** ——
 * 所以只有 `emissive` 系列的槽位参与主题改写，`body/glass/metal/trim/ground`
 * 这些结构性材质保持原色（它们本来就该稳定）。这条规则写进 `THEMEABLE_SLOTS`。
 */
import * as THREE from 'three';
import type { MaterialPool } from '@/engine/materials';
import type { VisualLearningState } from '@/types/evolution';

/** §三E 的五套主题。`deepSpace` 是默认（冷、低饱和、远景用）。 */
export type MaterialThemeId = 'core-blue' | 'neon-purple' | 'holographic-cyan' | 'memory-gold' | 'deep-space';

/** 主题版本：进 Scene Version，主题改色要让旧场景失效。 */
export const MATERIAL_THEME_VERSION = 'm5.4.0';

export interface ThemePalette {
  id: MaterialThemeId;
  label: string;
  /** 主发光色（十六进制）。 */
  emissive: string;
  /** 发光强度倍数（相对池中基准 4.0 左右）。 */
  emissiveIntensity: number;
  /** 材质底色：发光材质需要暗底才显得亮。 */
  baseColor: string;
  /** 分区/道路/光带的强调色，供 UI 与地面环使用。 */
  accent: string;
  /** 该主题适合的建筑类型；选择器用它做「主题适配」加分。 */
  appliesTo: string[];
}

export const MATERIAL_THEMES: Record<MaterialThemeId, ThemePalette> = {
  'core-blue': {
    id: 'core-blue',
    label: 'Core Blue',
    emissive: '#5aa8ff',
    emissiveIntensity: 3.6,
    baseColor: '#0a1e40',
    accent: '#4f9dff',
    appliesTo: ['knowledge-tower', 'trunk_road', 'local_road'],
  },
  'neon-purple': {
    id: 'neon-purple',
    label: 'Neon Purple',
    emissive: '#a583ff',
    emissiveIntensity: 4.0,
    baseColor: '#1b1040',
    accent: '#8f6bff',
    appliesTo: ['data-center', 'dependency_link', 'contrast_channel'],
  },
  'holographic-cyan': {
    id: 'holographic-cyan',
    label: 'Holographic Cyan',
    emissive: '#48f2d8',
    emissiveIntensity: 4.2,
    baseColor: '#062a28',
    accent: '#34e0c8',
    appliesTo: ['research-building', 'hierarchy_link', 'impl_conduit'],
  },
  'memory-gold': {
    id: 'memory-gold',
    label: 'Memory Gold',
    emissive: '#ffc266',
    emissiveIntensity: 3.4,
    baseColor: '#2e1f08',
    accent: '#ffb84d',
    appliesTo: ['energy-core', 'span_bridge', 'orphan_dock'],
  },
  'deep-space': {
    id: 'deep-space',
    label: 'Deep Space',
    emissive: '#2b6fff',
    emissiveIntensity: 2.6,
    baseColor: '#080d18',
    accent: '#7f93b8',
    appliesTo: ['residential-tower', 'platform', 'stars'],
  },
};

/** 建筑类型 → 默认主题。缺省退 `deep-space`。 */
export const BUILDING_TYPE_THEME: Record<string, MaterialThemeId> = {
  'knowledge-tower': 'core-blue',
  'research-building': 'holographic-cyan',
  'data-center': 'neon-purple',
  'residential-tower': 'deep-space',
  'energy-core': 'memory-gold',
};

/** 路形态 → 主题。与 `RouteKind` 八值对齐。 */
export const ROUTE_KIND_THEME: Record<string, MaterialThemeId> = {
  trunk_road: 'core-blue',
  local_road: 'core-blue',
  hierarchy_link: 'holographic-cyan',
  dependency_link: 'neon-purple',
  span_bridge: 'memory-gold',
  impl_conduit: 'holographic-cyan',
  contrast_channel: 'neon-purple',
  orphan_dock: 'deep-space',
};

const THEMES_BY_APPLIES_TO = new Map<string, MaterialThemeId>();
for (const palette of Object.values(MATERIAL_THEMES)) {
  for (const target of palette.appliesTo) {
    if (!THEMES_BY_APPLIES_TO.has(target)) THEMES_BY_APPLIES_TO.set(target, palette.id);
  }
}

/** 通用主题解析：先看显式 target（buildingType/routeKind），否则按标签，最后兜底。 */
export function themeForTarget(target: string, fallback: MaterialThemeId = 'deep-space'): MaterialThemeId {
  if (target in BUILDING_TYPE_THEME) return BUILDING_TYPE_THEME[target];
  if (target in ROUTE_KIND_THEME) return ROUTE_KIND_THEME[target];
  return THEMES_BY_APPLIES_TO.get(target) ?? fallback;
}

/**
 * 允许被主题改写的材质槽位。
 *
 * **不含** `body` / `bodyDark` / `bodyLight` / `glass` / `metal` / `trim` /
 * `ground`：它们是结构性材质，被全城所有建筑共用，改一次就全城变色；
 * 而且 §三E 的「主题」是强调色概念，不是「换个世界」。只有 glow 系列参与。
 */
export const THEMEABLE_SLOTS = ['glowCyan', 'glowViolet', 'glowBlue', 'glowAmber'] as const;
export type ThemeableSlot = (typeof THEMEABLE_SLOTS)[number];

/** 主题 → 池中 glow 槽位。选最近色系，不做渐变插值（插值会产生不稳定中间色）。 */
const THEME_TO_SLOT: Record<MaterialThemeId, ThemeableSlot> = {
  'core-blue': 'glowBlue',
  'neon-purple': 'glowViolet',
  'holographic-cyan': 'glowCyan',
  'memory-gold': 'glowAmber',
  'deep-space': 'glowBlue',
};

export function slotForTheme(theme: MaterialThemeId): ThemeableSlot {
  return THEME_TO_SLOT[theme];
}

/**
 * 把主题写进池中材质。
 *
 * **为什么不 new 一个材质**：新建会让每个主题各有一份材质实例，
 * 切主题时旧实例要么泄漏要么被 dispose 后又被引用。就地改 `color` /
 * `emissive` / `emissiveIntensity` 是 three 支持的热更新路径。
 *
 * 返回被改写的材质，方便调用方直接挂到 mesh 上。
 */
export function applyThemeToPool(pool: MaterialPool, theme: MaterialThemeId): THREE.MeshStandardMaterial {
  const palette = MATERIAL_THEMES[theme] ?? MATERIAL_THEMES['deep-space'];
  const material = pool[slotForTheme(palette.id)];
  material.color.set(palette.baseColor);
  material.emissive.set(palette.emissive);
  material.emissiveIntensity = palette.emissiveIntensity;
  material.needsUpdate = true;
  return material;
}

/** 取主题强调色（UI 环、地面分区、扫描环用）。 */
export function accentOfTheme(theme: MaterialThemeId): string {
  return (MATERIAL_THEMES[theme] ?? MATERIAL_THEMES['deep-space']).accent;
}

/**
 * 主题一致性指纹：Scene Version 用。
 *
 * 只哈希「改主题会让场景视觉变化」的字段（emissive/intensity/accent），
 * 不含 `label` 这种纯展示字段 —— 改标签不该让全部场景失效。
 */
export function themeSignature(themes: Record<MaterialThemeId, ThemePalette> = MATERIAL_THEMES): string {
  const parts = Object.keys(themes)
    .sort()
    .map((id) => {
      const t = themes[id as MaterialThemeId];
      return `${t.id}|${t.emissive}|${t.emissiveIntensity.toFixed(2)}|${t.accent}|${t.baseColor}`;
    });
  let hash = 0;
  const joined = parts.join('\u001f');
  // FNV-1a：同步、稳定、无外部依赖（这里不用 crypto，避免 async 污染装配链）。
  for (let i = 0; i < joined.length; i += 1) {
    hash ^= joined.charCodeAt(i);
    hash = Math.imul(hash, 16777619) >>> 0;
  }
  return hash.toString(16).padStart(8, '0');
}

/**
 * 建筑状态 → 视觉编码（§三E「建筑状态动态表现」，M5.6 扩展为五态）。
 *
 * `status` 是后端演化引擎的五态投影（`VisualLearningState`），M5.5 三态是其子集。
 * 这里只做「状态→视觉参数」的纯映射，不改动任何材质实例 ——
 * 具体表现由 M5.6.6 Visual Adapter 消费。
 *
 * 五态语义（与 learning_detector.py 的 due>weak>mastered>learning>not-started 对齐）：
 * - not-started 低饱和无光环 / learning 基础发光+旋转环 / mastered 高亮强环
 * - weak 金色偏弱发光+脉冲光环（薄弱提醒，不删建筑）
 * - due 高亮闪烁+最强光环（时间驱动的临时态）
 */
export interface StatusVisual {
  saturation: number;
  emissiveScale: number;
  haloOpacity: number;
  /** 是否显示旋转环（进阶/已掌握/待复习用）。 */
  showOrbit: boolean;
  /** 是否脉冲闪烁（weak/due 的提醒态）。 */
  pulse: boolean;
}

export function statusVisual(status: VisualLearningState): StatusVisual {
  switch (status) {
    case 'due':
      return { saturation: 1.3, emissiveScale: 1.5, haloOpacity: 1, showOrbit: true, pulse: true };
    case 'weak':
      return { saturation: 0.9, emissiveScale: 0.85, haloOpacity: 0.75, showOrbit: false, pulse: true };
    case 'mastered':
      return { saturation: 1.15, emissiveScale: 1.35, haloOpacity: 0.9, showOrbit: true, pulse: false };
    case 'learning':
      return { saturation: 1, emissiveScale: 1, haloOpacity: 0.55, showOrbit: true, pulse: false };
    case 'not-started':
      return { saturation: 0.65, emissiveScale: 0.6, haloOpacity: 0, showOrbit: false, pulse: false };
  }
}

/** 兼容 M5.5 三态调用点：`MasteryStatus` 是五态的子集，直接透传。 */
export function masteryStatusVisual(
  status: 'not-started' | 'learning' | 'mastered',
): StatusVisual {
  return statusVisual(status);
}
