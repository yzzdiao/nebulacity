/**
 * Module C + I — Scene Assembly Engine（M5.4 §三C / §三I）。
 *
 * **本文件是整个 M5.4 的核心**：把 M5.3 的 Layout（纯几何事实）变成
 * Render Scene Data（可渲染对象 + 装配元数据）。三件事必须同时成立：
 *
 *  1. **确定性**：同一份 Layout + 同一份资产清单 + 同主题 → 输出逐字节相同。
 *     所以没有时间戳、没有 Math.random、没有 Map 迭代顺序依赖（全部排序）。
 *  2. **可增量**：`assembleScene` 接 `previous`，只有变化的对象重建，
 *     未变对象连引用都不换（§三I「保持未变化对象的实例和状态」）。
 *  3. **不阻塞**：缺资产只让单个对象降级，整城继续装配（§七「不因缺少资产阻塞」）。
 *
 * **为什么用「场景对象列表」而不是直接吐 React 树**：React 树无法做 diff、
 * 无法序列化、无法测试。这层输出是纯数据，R3F 组件只负责把它变成 mesh。
 */
import type { AssetRegistry } from './assetRegistry';
import type { AssetSelection } from './assetSelector';
import { criteriaOf, selectBuildingAsset, selectRouteAsset } from './assetSelector';
import type { SceneObject, SceneObjectRegistry } from './objectRegistry';
import {
  buildingToSceneObject,
  createSceneObjectRegistry,
  districtToSceneObject,
  routeToSceneObject,
} from './objectRegistry';
import type { MaterialThemeId, ThemePalette } from './materialTheme';
import {
  accentOfTheme,
  MATERIAL_THEMES,
  MATERIAL_THEME_VERSION,
  themeForTarget,
  themeSignature,
} from './materialTheme';
import {
  hasUsableCoordinateContract,
  isCompatibleLayout,
  type BuildingPlacement,
  type DistrictLayout,
  type SpatialLayoutResult,
} from '@/types/layout';

/** 装配层版本：改装配逻辑要改它（进 Scene Version）。 */
export const SCENE_ASSEMBLY_VERSION = 'm5.4.0';

/** 装配输入的三块外部依赖。全部可注入，便于测试与主题切换。 */
export interface AssemblyInput {
  layout: SpatialLayoutResult;
  registry: AssetRegistry;
  /** 覆盖主题；缺省按建筑/路类型自动推导。 */
  themeOverride?: MaterialThemeId;
}

export interface AssemblyOptions {
  /** 上一版装配结果；给了才做增量。未给 = 全量。 */
  previous?: RenderSceneData;
  /** 是否记录装配耗时（测试里关掉以免影响确定性对比）。 */
  measure?: boolean;
}

/** §三A 报告：哪些资产实际被用到、哪些走了兜底。 */
export interface AssetLoadingReport {
  totalAssets: number;
  usedAssetIds: string[];
  missingAssetIds: string[];
  fallbackCount: number;
  fallbackDetails: Array<{ entityId: string; requestedType: string; assetId: string; reason: string }>;
}

/** §三I 装配差异：只报变化，供 UI 提示与局部更新。 */
export interface AssemblyDiff {
  added: string[];
  removed: string[];
  updated: string[];
  unchanged: number;
  /** 未变对象的复用率，= unchanged / max(1, previous total)。 */
  reuseRate: number;
}

export interface SceneVersion {
  sceneVersion: number;
  layoutId: string;
  layoutVersion: number;
  blueprintFingerprint: string;
  assetManifestVersion: string;
  materialThemeVersion: string;
  assemblyVersion: string;
  themeSignature: string;
  /** 整体指纹：任何输入变化都会变，用于判断「能不能直接复用上次装配」。 */
  fingerprint: string;
}

/** §三C 的三层划分。装配只打标，具体渲染由 R3F 组件按层决定。 */
export type SceneLayer = 'static' | 'dynamic' | 'interactive';

export interface RenderSceneData {
  sceneVersion: SceneVersion;
  objects: SceneObject[];
  registry: SceneObjectRegistry;
  /** 按层分组后的 ID 列表，避免渲染层每帧 filter。 */
  layers: Record<SceneLayer, string[]>;
  assetReport: AssetLoadingReport;
  diff: AssemblyDiff;
  /** 装配期非致命问题（缺资产、坐标契约可疑、Layout 不相容等）。**必须展示**。 */
  warnings: string[];
  /** 统计，供 PerfHud 与验收报告。 */
  stats: {
    districtCount: number;
    buildingCount: number;
    routeCount: number;
    objectCount: number;
    fallbackCount: number;
  };
}

/** 稳定字符串哈希（FNV-1a）。同步、无依赖、跨环境一致。 */
function fnv1a(input: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < input.length; i += 1) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 16777619) >>> 0;
  }
  return hash.toString(16).padStart(8, '0');
}

/**
 * 对象指纹：只含「会让渲染结果不同」的字段。
 *
 * 刻意不含 `renderState` / `visible` —— 那是加载态，不是几何态；
 * 把它们算进去会让「资源加载完成」被误判成「对象变了」并触发重建。
 */
function objectFingerprint(obj: SceneObject): string {
  const t = obj.transform;
  return fnv1a(
    [
      obj.assetId,
      t.position[0].toFixed(3),
      t.position[1].toFixed(3),
      t.position[2].toFixed(3),
      t.rotationY.toFixed(4),
      t.scale.toFixed(3),
      JSON.stringify(obj.renderParams, Object.keys(obj.renderParams).sort()),
    ].join('\u001f'),
  );
}

/** 层划分规则：可点选 → interactive；路/桥 → dynamic；其余 → static。 */
function layerOf(obj: SceneObject): SceneLayer {
  if (obj.interaction.selectable) return 'interactive';
  if (obj.entityType === 'route') return 'dynamic';
  return 'static';
}

function emptyDiff(): AssemblyDiff {
  return { added: [], removed: [], updated: [], unchanged: 0, reuseRate: 1 };
}

/**
 * 装配主函数。
 *
 * 步骤（与 §三C 的六项支持一一对应）：
 *  1. 相容性检查（schema 主版本、坐标契约）—— 不相容就拒绝，不猜。
 *  2. 城区 → 3. 建筑（含资产选择与兜底）→ 4. 道路 → 5. 建注册表 → 6. 差分 → 7. 版本指纹。
 */
export function assembleScene(input: AssemblyInput, options: AssemblyOptions = {}): RenderSceneData {
  const { layout, registry } = input;
  const warnings: string[] = [];
  const fallbacks: AssetLoadingReport['fallbackDetails'] = [];

  // ---- 1. 相容性 ----
  if (!isCompatibleLayout(layout)) {
    throw new Error(
      `layout schema ${layout.metadata?.schemaVersion ?? 'unknown'} is not compatible with ${SCENE_ASSEMBLY_VERSION}`,
    );
  }
  if (!hasUsableCoordinateContract(layout.coordinate)) {
    throw new Error(
      `layout coordinate contract is not usable: axisUp=${layout.coordinate.axisUp} groundPlane=${layout.coordinate.groundPlane}`,
    );
  }
  const groundHeight = layout.coordinate.groundHeight;

  // ---- 2. 城区 ----
  const districtThemeName = new Map<string, string>();
  const objects: SceneObject[] = [];
  for (const district of [...layout.districts].sort((a, b) => a.orderIndex - b.orderIndex)) {
    districtThemeName.set(district.districtId, district.domainId);
    objects.push(districtToSceneObject(district, layout.districts.length));
  }

  // ---- 3. 建筑 ----
  // hero 判定：每个城区里 importance 最高且位置最靠近区中心的建筑。
  const heroByDistrict = pickHeroes(layout.buildings, layout.districts);
  const sortedBuildings = [...layout.buildings].sort((a, b) => (a.buildingId < b.buildingId ? -1 : 1));
  for (const placement of sortedBuildings) {
    let selection: AssetSelection;
    try {
      selection = selectBuildingAsset(
        criteriaOf(placement, districtThemeName.get(placement.districtId)),
        registry,
      );
    } catch (error) {
      // 选择器自身抛异常 = 资产清单坏了。用最保守的方式降级，并明确记录。
      warnings.push(
        `asset selection failed for ${placement.buildingId}: ${(error as Error).message}`,
      );
      const fallbackAsset = registry.get('proc.bld.block');
      if (!fallbackAsset) throw error;
      selection = { asset: fallbackAsset, score: 0, fallback: true, reason: 'selector threw' };
    }

    if (selection.fallback) {
      fallbacks.push({
        entityId: placement.buildingId,
        requestedType: placement.buildingType,
        assetId: selection.asset.assetId,
        reason: selection.reason,
      });
    }

    const theme =
      input.themeOverride ??
      (selection.asset.material.theme
        ? (themeForAssetLabel(selection.asset.material.theme) ?? themeForTarget(placement.buildingType))
        : themeForTarget(placement.buildingType));

    objects.push(
      buildingToSceneObject(placement, selection.asset, {
        groundHeight,
        isHero: heroByDistrict.get(placement.districtId) === placement.buildingId,
        accent: accentOfTheme(theme),
        fallback: selection.fallback,
      }),
    );
  }

  // ---- 4. 道路 ----
  const sortedRoutes = [...layout.routes].sort((a, b) => (a.routeId < b.routeId ? -1 : 1));
  for (const route of sortedRoutes) {
    let asset;
    try {
      asset = selectRouteAsset(route.kind, registry);
    } catch (error) {
      warnings.push(`route asset missing for ${route.routeId}: ${(error as Error).message}`);
      continue;
    }
    const theme = input.themeOverride ?? themeForTarget(route.kind);
    const obj = routeToSceneObject(route, asset);
    obj.renderParams.accent = accentOfTheme(theme);
    objects.push(obj);
  }

  // ---- 4.5 布局自身警告（M5.3 的 warnings 必须透传，不许吞） ----
  for (const warning of layout.metadata.warnings ?? []) {
    warnings.push(`layout: ${warning}`);
  }
  if (layout.collisions.unresolvedCount > 0) {
    warnings.push(`layout has ${layout.collisions.unresolvedCount} unresolved collisions`);
  }

  // ---- 5. 注册表 ----
  const registryOfObjects = createSceneObjectRegistry(objects);

  // ---- 6. 差分 ----
  const diff = options.previous ? diffScene(options.previous, objects) : emptyDiff();

  // ---- 7. 版本 ----
  const assetReport: AssetLoadingReport = {
    totalAssets: registry.list().length,
    usedAssetIds: [...new Set(objects.map((o) => o.assetId))].sort(),
    missingAssetIds: registry
      .list({ assetType: 'building' })
      .filter((a) => !objects.some((o) => o.assetId === a.assetId))
      .map((a) => a.assetId)
      .sort(),
    fallbackCount: fallbacks.length,
    fallbackDetails: fallbacks,
  };

  const layers: Record<SceneLayer, string[]> = { static: [], dynamic: [], interactive: [] };
  for (const obj of objects) {
    layers[layerOf(obj)].push(obj.sceneObjectId);
  }
  layers.static.sort();
  layers.dynamic.sort();
  layers.interactive.sort();

  /**
   * 主题指纹只哈希**本次实际生效**的主题。
   *
   * 早先直接调 `themeSignature()`（全局五套表），导致「换主题」时签名不变 ——
   * Scene Version 认不出视觉变化，增量层会把换色当成「什么都没发生」。
   * 现在：无覆盖时哈希全表（默认态），有覆盖时只哈希被选中的那套。
   */
  const activeThemes = input.themeOverride
    ? ({ [input.themeOverride]: MATERIAL_THEMES[input.themeOverride] } as Record<
        MaterialThemeId,
        ThemePalette
      >)
    : MATERIAL_THEMES;
  const themeSig = themeSignature(activeThemes);
  const sceneVersion: SceneVersion = {
    sceneVersion: (options.previous?.sceneVersion.sceneVersion ?? 0) + 1,
    layoutId: layout.layoutId,
    layoutVersion: layout.metadata.layoutVersion,
    blueprintFingerprint: layout.metadata.inputFingerprint,
    assetManifestVersion: registry.manifestVersion,
    materialThemeVersion: MATERIAL_THEME_VERSION,
    assemblyVersion: SCENE_ASSEMBLY_VERSION,
    themeSignature: themeSig,
    fingerprint: fnv1a(
      [
        layout.layoutId,
        String(layout.metadata.layoutVersion),
        layout.metadata.inputFingerprint,
        registry.manifestVersion,
        MATERIAL_THEME_VERSION,
        SCENE_ASSEMBLY_VERSION,
        themeSig,
        // 对象指纹排序后参与：任何几何变化都会改这个值。
        objects.map(objectFingerprint).sort().join(','),
      ].join('\u001f'),
    ),
  };

  return {
    sceneVersion,
    objects,
    registry: registryOfObjects,
    layers,
    assetReport,
    diff,
    warnings,
    stats: {
      districtCount: layout.districts.length,
      buildingCount: layout.buildings.length,
      routeCount: layout.routes.length,
      objectCount: objects.length,
      fallbackCount: fallbacks.length,
    },
  };
}

/** 资产里的 `material.theme` 是展示名，映射回 ID。识别不了就按目标类型推导。 */
function themeForAssetLabel(label: string): MaterialThemeId | null {
  const normalized = label.trim().toLowerCase().replace(/\s+/g, '-');
  if (normalized === 'core-blue') return 'core-blue';
  if (normalized === 'neon-purple') return 'neon-purple';
  if (normalized === 'holographic-cyan') return 'holographic-cyan';
  if (normalized === 'memory-gold') return 'memory-gold';
  if (normalized === 'deep-space') return 'deep-space';
  return null;
}

/**
 * 每区 hero：`importance` 最高者，平手取「离区中心最近」的建筑。
 *
 * 与 M5.3 `layout.py` 的 `is_hero`（index 0）不同 —— 那是布局期槽位概念，
 * 这里要的是「语义上最该被看见的那栋」。两者都保留，因为它们回答不同问题。
 */
function pickHeroes(buildings: BuildingPlacement[], districts: DistrictLayout[]): Map<string, string> {
  const centerOf = new Map(districts.map((d) => [d.districtId, d.center]));
  const best = new Map<string, { id: string; importance: number; distance: number }>();

  for (const b of buildings) {
    const center = centerOf.get(b.districtId);
    const dx = b.position.x - (center?.x ?? 0);
    const dz = b.position.z - (center?.z ?? 0);
    const distance = Math.hypot(dx, dz);
    const current = best.get(b.districtId);
    const better =
      !current ||
      b.importance > current.importance ||
      (b.importance === current.importance && distance < current.distance);
    if (better) {
      best.set(b.districtId, { id: b.buildingId, importance: b.importance, distance });
    }
  }
  return new Map([...best.entries()].map(([districtId, v]) => [districtId, v.id]));
}

/**
 * 增量差分（§三I）。
 *
 * 只比对象指纹，不比整个对象：位置/旋转/资产/参数任一变化 → `updated`；
 * 完全一致 → 计入 `unchanged`（**渲染层要保留它的实例与 Three.js 对象**）；
 * `renderState` 变化不算更新（那是加载态）。
 */
export function diffScene(previous: RenderSceneData, next: SceneObject[]): AssemblyDiff {
  const previousFingerprints = new Map<string, string>();
  for (const obj of previous.objects) {
    previousFingerprints.set(obj.sceneObjectId, objectFingerprint(obj));
  }

  const nextIds = new Set<string>();
  const added: string[] = [];
  const updated: string[] = [];
  let unchanged = 0;

  for (const obj of next) {
    nextIds.add(obj.sceneObjectId);
    const prev = previousFingerprints.get(obj.sceneObjectId);
    if (prev === undefined) {
      added.push(obj.sceneObjectId);
    } else if (prev !== objectFingerprint(obj)) {
      updated.push(obj.sceneObjectId);
    } else {
      unchanged += 1;
    }
  }

  const removed: string[] = [];
  for (const obj of previous.objects) {
    if (!nextIds.has(obj.sceneObjectId)) removed.push(obj.sceneObjectId);
  }

  added.sort();
  updated.sort();
  removed.sort();

  return {
    added,
    removed,
    updated,
    unchanged,
    reuseRate: previous.objects.length === 0 ? 1 : unchanged / previous.objects.length,
  };
}

/**
 * 局部重装配（§三I「替换资产不重建整个城市」）。
 *
 * 只重算指定实体，其余对象**原样引用**（不是克隆 —— 引用不变，
 * Three.js 侧才能靠 key 复用同一个实例）。
 */
export function assemblePartial(
  previous: RenderSceneData,
  input: AssemblyInput,
  entityIds: string[],
): RenderSceneData {
  const target = new Set(entityIds);
  const rebuilt = assembleScene(input, { previous });

  const kept = previous.objects.filter((obj) => !target.has(obj.entityId));
  const replaced = rebuilt.objects.filter((obj) => target.has(obj.entityId));
  const merged = [...kept, ...replaced].sort((a, b) => (a.sceneObjectId < b.sceneObjectId ? -1 : 1));

  return {
    ...rebuilt,
    objects: merged,
    registry: createSceneObjectRegistry(merged),
    diff: diffScene(previous, merged),
    stats: {
      ...rebuilt.stats,
      objectCount: merged.length,
    },
  };
}

/** 序列化：只输出稳定字段，供缓存键与验收对比。 */
export function serializeScene(scene: RenderSceneData): string {
  return JSON.stringify({
    version: scene.sceneVersion,
    objects: [...scene.objects]
      .sort((a, b) => (a.sceneObjectId < b.sceneObjectId ? -1 : 1))
      .map((o) => ({
        id: o.sceneObjectId,
        assetId: o.assetId,
        transform: o.transform,
        districtId: o.districtId,
        params: o.renderParams,
      })),
  });
}
