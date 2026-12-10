/**
 * Module F — R3F Scene Adapter（M5.4 §三F）。
 *
 * `API DTO → Adapter → Render Scene Data → Scene Components → Mesh`
 *
 * **三条硬边界（§三F）**：
 *  1. Mesh 组件不发请求。数据在装配层一次性算完，组件只读 props。
 *  2. `useFrame` 不发请求。逐帧回调里只允许读渲染状态与本地缓存。
 *  3. 业务 ID 贯穿点击：`userData.businessId` 是 `sb-xxx`，不是 Three.js 的 UUID。
 *
 * **本文件只提供数据侧能力**，不含 JSX —— 组件在 `engine/scene/` 下。
 * 这样 `scene/` 整个目录是纯 TS，可以在没有 DOM 的环境里测。
 */
import type { AssetRegistry } from './assetRegistry';
import { defaultAssetRegistry } from './assetRegistry';
import { assembleScene, assemblePartial, type AssemblyInput, type RenderSceneData } from './assembly';
import { AssetLoader, defaultFallbackOf, type AssetLoadProgress } from './assetLoader';
import type { MaterialThemeId } from './materialTheme';
import type { SpatialLayoutResult } from '@/types/layout';

/** 场景数据源：决定 Canvas 渲染旧静态城市还是装配层产物。 */
export type SceneDataSource = 'static-city' | 'assembled-layout';

/** 前端拿到 layout 后的完整装配上下文。组件树只消费这一个对象。 */
export interface SceneAssemblyContext {
  data: RenderSceneData;
  loader: AssetLoader;
  /** 主题切换入口：改它 → 重新装配 → 组件树按新 sceneVersion 更新。 */
  themeOverride?: MaterialThemeId;
}

export interface BuildSceneContextOptions {
  layout: SpatialLayoutResult;
  registry?: AssetRegistry;
  themeOverride?: MaterialThemeId;
  previous?: RenderSceneData;
  loader?: AssetLoader;
}

/**
 * 把 layout 装配成可渲染上下文。
 *
 * **为什么在这里而不是在组件里**：装配是纯计算，放 Hook 里会导致
 * 「每次 render 都重算」+「无法在测试里直接调用」。这个函数是同步的、
 * 可在组件外调用的；组件只负责 `useMemo` 包一层。
 */
export function buildSceneContext(options: BuildSceneContextOptions): SceneAssemblyContext {
  const registry = options.registry ?? defaultAssetRegistry;
  const input: AssemblyInput = {
    layout: options.layout,
    registry,
    themeOverride: options.themeOverride,
  };
  const data = assembleScene(input, { previous: options.previous });
  const loader =
    options.loader ??
    new AssetLoader({
      // 默认不装 fetcher：`DEFAULT_ASSETS` 的 uri 全是 null（程序化），
      // 真 GLB 到位后再注入。
      fallbackOf: defaultFallbackOf,
    });
  return { data, loader, themeOverride: options.themeOverride };
}

/**
 * 增量刷新：layout 或主题变了才重装配。
 *
 * 判定依据是 `layoutId + layoutVersion + inputFingerprint + theme`，
 * **不含 `sceneVersion`** —— 那是本层产物，用它做判据会自我引用。
 */
export function shouldReassemble(
  previous: SceneAssemblyContext | null,
  next: { layout: SpatialLayoutResult; themeOverride?: MaterialThemeId },
): boolean {
  if (!previous) return true;
  const v = previous.data.sceneVersion;
  return (
    v.layoutId !== next.layout.layoutId ||
    v.layoutVersion !== next.layout.metadata.layoutVersion ||
    v.blueprintFingerprint !== next.layout.metadata.inputFingerprint ||
    previous.themeOverride !== next.themeOverride
  );
}

/** 只重装配指定实体（§三I「替换资产不重建整个城市」）。 */
export function refreshEntities(
  context: SceneAssemblyContext,
  layout: SpatialLayoutResult,
  entityIds: string[],
  registry?: AssetRegistry,
): SceneAssemblyContext {
  const data = assemblePartial(
    context.data,
    { layout, registry: registry ?? defaultAssetRegistry, themeOverride: context.themeOverride },
    entityIds,
  );
  return { ...context, data };
}

/**
 * 启动资产预热。
 *
 * 只预热「装配结果实际用到的资产」—— 全量预热会把没进场景的 15 个资产
 * 也下载一遍。用 `assetReport.usedAssetIds` 做范围。
 *
 * 返回进度回调所需的读取器；调用方用 `loader.progress()` 手动取。
 */
export async function preloadSceneAssets(
  context: SceneAssemblyContext,
  registry: AssetRegistry = defaultAssetRegistry,
  onProgress?: (progress: AssetLoadProgress) => void,
): Promise<{ loaded: string[]; failed: string[] }> {
  const used = context.data.assetReport.usedAssetIds
    .map((assetId) => registry.get(assetId))
    .filter((asset): asset is NonNullable<typeof asset> => asset !== null);

  onProgress?.(context.loader.progress(used.length));
  const result = await context.loader.loadAll(used);
  onProgress?.(context.loader.progress(used.length));
  return result;
}

/**
 * 点击解析：从 R3F 的 `intersections` 里取出业务 ID。
 *
 * **只认 `userData.businessId`**，不认 `object.name` / `object.uuid` ——
 * 后者是 three 内部身份，重新挂载就变，不能当业务主键（§三D）。
 */
export interface ScenePick {
  entityType: 'district' | 'building' | 'route';
  businessId: string;
  districtId: string | null;
}

export function resolvePick(objects: Array<{ userData?: Record<string, unknown> }>): ScenePick | null {
  for (const obj of objects) {
    const data = obj.userData;
    if (!data) continue;
    const businessId = data.businessId;
    const entityType = data.entityType;
    if (typeof businessId !== 'string' || businessId.length === 0) continue;
    if (entityType !== 'district' && entityType !== 'building' && entityType !== 'route') continue;
    const districtId = typeof data.districtId === 'string' ? data.districtId : null;
    return { entityType, businessId, districtId };
  }
  return null;
}

/** 把 `ScenePick` 转成 M2 的 `SceneFocus`（复用既有相机与详情面板，§三F）。 */
export function pickToFocus(
  pick: ScenePick,
  buildings: Array<{ id: string; kind: string; districtId: string; position: [number, number]; rotationY: number; footprint: { width: number; depth: number }; height: number; variant: number; units: number; name: string; description: string; knowledgeNodeIds: string[]; masteryStatus: 'not-started' | 'learning' | 'mastered' }>,
): { kind: 'building'; spec: (typeof buildings)[number] } | { kind: 'district'; id: string } | null {
  if (pick.entityType === 'building') {
    const spec = buildings.find((b) => b.id === pick.businessId);
    return spec ? { kind: 'building', spec } : null;
  }
  if (pick.entityType === 'district' && pick.districtId) {
    return { kind: 'district', id: pick.districtId };
  }
  return null;
}
