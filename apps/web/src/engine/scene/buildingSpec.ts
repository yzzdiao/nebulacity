/**
 * SceneObject → `BuildingSpec` 的桥接（M5.4 §三F + §五 第 14 项）。
 *
 * **为什么需要这一层**：M5.4 的产物是 `SceneObject`（业务形状），而现有的
 * 五个建筑组件（`KnowledgeTower` / `ResearchBuilding` / …）吃的是 M2 的
 * `BuildingSpec`（渲染形状）。§七 明确「不重写场景、不删旧 33 建筑」，
 * 所以这里做**单向适配**：装配层不感知组件，组件也不感知 Layout。
 *
 * **诚实边界**：M5.3 的 Layout 不含建筑名字与知识点列表（那是 M5.1/M5.2 的
 * 语义层）。这里用 `sourceNodeRef` 反查调用方给的 `knowledgeMap`，查不到就
 * 退回类型展示名 —— 不编造知识点，宁可少显示。
 */
import type { BuildingSpec, BuildingKind, DistrictId, MasteryStatus } from '@/types/city';
import type { SceneObject } from '@/scene/objectRegistry';

/** M5.3 的 `buildingType` → M2 的 `BuildingKind`。未知类型归到 `residential-tower`。 */
const KIND_BY_TYPE: Record<string, BuildingKind> = {
  'knowledge-tower': 'knowledge-tower',
  'research-building': 'research-building',
  'data-center': 'data-center',
  'residential-tower': 'residential-tower',
  'energy-core': 'energy-core',
};

/** 类型展示名：装配层没有名字字段时用它做兜底 label。 */
const LABEL_BY_KIND: Record<BuildingKind, string> = {
  'knowledge-tower': 'Knowledge Tower',
  'research-building': 'Research Building',
  'data-center': 'Data Center',
  'residential-tower': 'Residential Tower',
  'energy-core': 'Energy Core',
};

/**
 * 业务城区 ID（`sd-xxxxxxxx`）不是 M2 的 `DistrictId` 联合类型。
 *
 * 方案：装配模式下的城区着色由 `renderParams.accent` 决定，
 * `spec.districtId` 只是给旧组件读的占位。这里统一填 `'core'`，
 * 并在 `accentOf` 之外让装配层显式传 accent —— 不假装两套 ID 能互通。
 */
const PLACEHOLDER_DISTRICT: DistrictId | 'core' = 'core';

/** 由 `sourceNodeRef` 派生一个稳定 variant：同一个节点每次装配都是同一变体。 */
function variantOf(sourceNodeRef: string): number {
  let hash = 0x811c9dc5;
  for (let i = 0; i < sourceNodeRef.length; i += 1) {
    hash ^= sourceNodeRef.charCodeAt(i);
    hash = Math.imul(hash, 16777619) >>> 0;
  }
  return hash % 9973;
}

export interface BuildingSpecBridgeOptions {
  /** 知识点 id 集合，用于把 `sourceNodeRef` 映射成 `knowledgeNodeIds`。 */
  knownNodeRefs?: Set<string>;
  /** 显示名覆盖（来自 M5.1/M5.2 的语义层，可选）。 */
  nameOf?: (sourceNodeRef: string) => string | undefined;
  /** 学习状态覆盖。装配层不产出学习状态，缺省 `not-started`。 */
  masteryStatus?: MasteryStatus;
}

/**
 * 把装配出的建筑对象转成旧组件能吃的 `BuildingSpec`。
 *
 * **不拷贝 renderParams 里没有的东西**：`description` 留空串而不是编一句话，
 * 因为详情面板读的是 API 的 building detail，不是这里。
 */
export function sceneObjectToBuildingSpec(
  obj: SceneObject,
  options: BuildingSpecBridgeOptions = {},
): BuildingSpec {
  const p = obj.renderParams;
  const buildingType = typeof p.buildingType === 'string' ? p.buildingType : 'residential-tower';
  const kind = KIND_BY_TYPE[buildingType] ?? 'residential-tower';
  const rawRef = typeof p.sourceNodeRef === 'string' ? p.sourceNodeRef : obj.entityId;
  const height = typeof p.height === 'number' ? p.height : 60;
  const width = typeof p.width === 'number' ? p.width : 18;
  const depth = typeof p.depth === 'number' ? p.depth : 18;

  const known = options.knownNodeRefs?.has(rawRef) ?? false;
  const name = options.nameOf?.(rawRef) ?? LABEL_BY_KIND[kind];

  return {
    id: obj.entityId,
    kind,
    type: buildingType,
    name,
    districtId: PLACEHOLDER_DISTRICT,
    // M2 是 (x, z) 二元组；装配层的 transform.position 是 [x, y, z]。
    position: [obj.transform.position[0], obj.transform.position[2]],
    rotationY: obj.transform.rotationY,
    footprint: { width, depth },
    height,
    variant: variantOf(rawRef),
    units: typeof p.units === 'number' ? p.units : 1,
    description: '',
    knowledgeNodeIds: known ? [rawRef] : [],
    masteryStatus: options.masteryStatus ?? 'not-started',
  };
}

/** 装配对象里的强调色（装配层已按主题算好，不要在这里重新推导）。 */
export function accentOfSceneObject(obj: SceneObject, fallback = '#34e0c8'): string {
  const accent = obj.renderParams.accent;
  return typeof accent === 'string' && accent.length > 0 ? accent : fallback;
}
