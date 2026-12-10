/**
 * Module A — Asset Registry（M5.4 §三A）。
 *
 * **职责**：登记「城里能出现什么」，不登记「它在哪里」。位置由 Layout 决定，
 * 装配层读 Layout 再向本注册表要资产。这个切分让「换模型」与「改布局」互不牵连。
 *
 * **为什么不放后端**：资产是渲染概念（GLB 路径、LOD、材质槽），后端一旦持有
 * 就得跟着前端换 bundle 格式。但资产**元数据**要可版本化（`assetVersion`），
 * 所以 `manifestVersion` 与 `ASSET_MANIFEST_VERSION` 一起进 Scene Version。
 *
 * **程序化资产也有稳定 ID**（§三A 末段）：`proc.bld.core` 这类 ID 现在指向
 * 程序化几何，将来换成 Blender GLB 时只改 `uri`，`assetId` 不动，
 * 场景版本与缓存键都不用变。
 */
import type { AssetReference } from '@/types/blueprint';

/** 与后端 `ASSET_MANIFEST_VERSION` 对齐；改资产清单就改它。 */
export const ASSET_MANIFEST_VERSION = 'm5.4.0';

/** §三A 的八类资产。`prop` 与 `vegetation` 本轮只登记不用。 */
export type AssetType =
  | 'building'
  | 'road'
  | 'bridge'
  | 'vegetation'
  | 'prop'
  | 'landmark'
  | 'environment'
  | 'skybox';

export type LODLevel = 'high' | 'medium' | 'low';

export interface AssetLODConfig {
  /** 各档位对应的网格精度；程序化资产用细分倍数表示。 */
  levels: Record<LODLevel, number>;
  /** 切档距离（相机距离，单位 u）。超出最后一档后视为不可见。 */
  distances: number[];
}

export interface AssetMaterialConfig {
  /** 主题槽位名：Core Blue / Neon Purple / Holographic Cyan / Memory Gold / Deep Space。 */
  theme?: string;
  /** 是否需要发光（知识节点强调用）。 */
  emissive?: boolean;
  /** 透明（玻璃/全息）。 */
  transparent?: boolean;
  /** 是否可被选中高亮改写。 */
  highlightable?: boolean;
}

/**
 * 资产元数据（§三A 十三项，逐项落地）。
 *
 * 缺项一律显式 `undefined` 而不是编默认值 —— 默认值会让「我没配」与
 * 「我配成了默认值」不可区分，出问题时无法定位。
 */
export interface AssetDescriptor {
  assetId: string;
  assetType: AssetType;
  version: string;
  /** GLB/纹理 URI。程序化资产为 `null`（**不是空串**：空串会被误当成可加载路径）。 */
  uri: string | null;
  bounds: { width: number; depth: number; height: number };
  /** 原点约定：底部中心（landmark/building）或几何中心。 */
  anchor: 'bottom-center' | 'center';
  /** 资产自身坐标系朝向，装配时与 `rotation_y` 复合。 */
  origin: { forward: 'z' | '-z' | 'x' | '-x'; up: 'y' };
  /** 相对资产原点的偏移，用于把 GLB 的 pivot 对齐到 build_layout 的锚点。 */
  transform: { offsetX: number; offsetY: number; offsetZ: number; rotationY: number; scale: number };
  material: AssetMaterialConfig;
  lod: AssetLODConfig | null;
  tags: string[];
  license: string;
  metadata: Record<string, unknown>;
}

export interface AssetRegistry {
  get(assetId: string): AssetDescriptor | undefined;
  has(assetId: string): boolean;
  list(filter?: { assetType?: AssetType; tag?: string }): AssetDescriptor[];
  /** 稳定排序的资产 ID 列表，用于 Scene Version 的资产版块指纹。 */
  ids(): string[];
  readonly manifestVersion: string;
}

/** 程序化资产的统一 LOD：不切档（单一精度），但要占位让装配层不必特判。 */
const FLAT_LOD: AssetLODConfig = { levels: { high: 1, medium: 1, low: 1 }, distances: [] };

/** 建造程序化资产的最小工厂，避免 5 份几乎相同的字面量。 */
function procedural(
  assetId: string,
  assetType: AssetType,
  bounds: AssetDescriptor['bounds'],
  material: AssetMaterialConfig,
  tags: string[],
): AssetDescriptor {
  return {
    assetId,
    assetType,
    version: ASSET_MANIFEST_VERSION,
    uri: null,
    bounds,
    anchor: 'bottom-center',
    origin: { forward: 'z', up: 'y' },
    transform: { offsetX: 0, offsetY: 0, offsetZ: 0, rotationY: 0, scale: 1 },
    material,
    lod: FLAT_LOD,
    tags,
    license: 'project-internal (procedural)',
    metadata: { procedural: true },
  };
}

/**
 * 默认资产清单。
 *
 * 五类建筑与 `world/layout.py` 的 `KIND_ASSET` 对齐
 * （knowledge-tower→bld.core、research-building→bld.lab、
 * data-center→bld.archive、residential-tower→bld.block、energy-core→bld.bridge）。
 * 尺寸取 `KIND_ENVELOPE` 的中值作为名义 bounds —— 实际尺寸由 Layout 的
 * `footprint` 覆盖，这里只用于「没有 Layout 尺寸时的兜底体积」与选择器的适配度计算。
 */
export const DEFAULT_ASSETS: AssetDescriptor[] = [
  procedural('proc.bld.core', 'building', { width: 19, depth: 19, height: 107 }, { theme: 'Core Blue', emissive: true, highlightable: true }, ['knowledge-tower', 'tower', 'hero']),
  procedural('proc.bld.lab', 'building', { width: 37, depth: 27, height: 37 }, { theme: 'Holographic Cyan', highlightable: true }, ['research-building', 'lab', 'wide']),
  procedural('proc.bld.archive', 'building', { width: 41, depth: 41, height: 24 }, { theme: 'Neon Purple', highlightable: true }, ['data-center', 'archive', 'flat']),
  procedural('proc.bld.block', 'building', { width: 17, depth: 17, height: 60 }, { theme: 'Deep Space', highlightable: true }, ['residential-tower', 'block', 'slim']),
  procedural('proc.bld.bridge', 'building', { width: 23, depth: 23, height: 28 }, { theme: 'Memory Gold', emissive: true, highlightable: true }, ['energy-core', 'bridge']),

  // 道路与桥：装配层按 RouteKind 取，宽度由 Layout 覆盖
  procedural('proc.road.trunk', 'road', { width: 1.6, depth: 1, height: 0.06 }, { theme: 'Core Blue', emissive: true }, ['trunk_road']),
  procedural('proc.road.local', 'road', { width: 1.2, depth: 1, height: 0.06 }, { theme: 'Core Blue', emissive: true }, ['local_road']),
  procedural('proc.link.hierarchy', 'bridge', { width: 0.8, depth: 1, height: 0.04 }, { theme: 'Holographic Cyan' }, ['hierarchy_link']),
  procedural('proc.link.dependency', 'bridge', { width: 0.6, depth: 1, height: 0.04 }, { theme: 'Neon Purple' }, ['dependency_link']),
  procedural('proc.bridge.span', 'bridge', { width: 0.9, depth: 1, height: 0.05 }, { theme: 'Memory Gold' }, ['span_bridge']),
  procedural('proc.conduit.impl', 'bridge', { width: 0.5, depth: 1, height: 0.04 }, { theme: 'Holographic Cyan' }, ['impl_conduit']),
  procedural('proc.channel.contrast', 'bridge', { width: 0.7, depth: 1, height: 0.04 }, { theme: 'Neon Purple' }, ['contrast_channel']),
  procedural('proc.dock.orphan', 'prop', { width: 0.5, depth: 1, height: 0.04 }, { theme: 'Deep Space' }, ['orphan_dock']),

  procedural('proc.env.platform', 'environment', { width: 600, depth: 600, height: 1 }, { theme: 'Deep Space' }, ['platform', 'ground']),
  procedural('proc.sky.deepspace', 'skybox', { width: 9000, depth: 9000, height: 9000 }, { theme: 'Deep Space', emissive: true }, ['stars', 'nebula']),
];

/** 建筑类型 → 资产 ID。与后端 `layout.KIND_ASSET` 同义（`bld.core` ↔ `proc.bld.core`）。 */
export const BUILDING_TYPE_TO_ASSET: Record<string, string> = {
  'knowledge-tower': 'proc.bld.core',
  'research-building': 'proc.bld.lab',
  'data-center': 'proc.bld.archive',
  'residential-tower': 'proc.bld.block',
  'energy-core': 'proc.bld.bridge',
};

/** RouteKind → 资产 ID。八种形态各有对应，不做「一种路画全部」。 */
export const ROUTE_KIND_TO_ASSET: Record<string, string> = {
  trunk_road: 'proc.road.trunk',
  local_road: 'proc.road.local',
  hierarchy_link: 'proc.link.hierarchy',
  dependency_link: 'proc.link.dependency',
  span_bridge: 'proc.bridge.span',
  impl_conduit: 'proc.conduit.impl',
  contrast_channel: 'proc.channel.contrast',
  orphan_dock: 'proc.dock.orphan',
};

/**
 * 只读注册表。
 *
 * 不提供 `register()`：本轮资产清单是编译期常量，运行期可变注册会让
 * 「同一个 Layout 两次装配得到不同结果」成为可能，破坏 §三G 的确定性。
 * 真要动态资产，做法是换一份 `AssetRegistry` 实例（配置驱动），不是让它可变。
 */
export function createAssetRegistry(assets: AssetDescriptor[] = DEFAULT_ASSETS): AssetRegistry {
  const byId = new Map<string, AssetDescriptor>();
  for (const asset of assets) {
    if (byId.has(asset.assetId)) {
      throw new Error(`duplicate asset id in registry: ${asset.assetId}`);
    }
    byId.set(asset.assetId, asset);
  }

  const sortedIds = [...byId.keys()].sort();

  return {
    manifestVersion: ASSET_MANIFEST_VERSION,
    get: (assetId) => byId.get(assetId),
    has: (assetId) => byId.has(assetId),
    list(filter) {
      let out = [...byId.values()];
      if (filter?.assetType) out = out.filter((a) => a.assetType === filter.assetType);
      if (filter?.tag) out = out.filter((a) => a.tags.includes(filter.tag as string));
      return out.sort((a, b) => (a.assetId < b.assetId ? -1 : a.assetId > b.assetId ? 1 : 0));
    },
    ids: () => [...sortedIds],
  };
}

/** 默认单例。装配层默认用它；测试可注入自定义清单。 */
export const defaultAssetRegistry = createAssetRegistry();

/** 资产 → Blueprint 的 `AssetReference`（M5.1 契约），供 Scene Version 与渲染层共用。 */
export function toAssetReference(
  asset: AssetDescriptor,
  variantParams: Record<string, string | number | boolean> = {},
): AssetReference {
  return {
    assetId: asset.assetId,
    manifestVersion: asset.version,
    variantParams,
    scale: asset.transform.scale,
  };
}
