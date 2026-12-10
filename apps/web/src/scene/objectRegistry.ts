/**
 * Module D — Scene Object Registry（M5.4 §三D）。
 *
 * **核心禁令**：不得用 Three.js UUID 当业务主键。这里的 `sceneObjectId` 由
 * `entityType + entityId` 稳定派生，和 Layout 的 `buildingId` / `routeId` 同源。
 * 这样「点击一个 mesh」→「它是哪栋楼」→「回后端查详情」全程只用一个 ID，
 * 不需要任何 UUID 映射表。
 *
 * **为什么渲染状态必须入注册表**（`renderState`）：装配层要回答「这个对象现在
 * 可见吗、加载完了吗、失败了吗」。这些是装配态，不是业务数据，但它们必须能
 * 被查询——否则局部更新时无法判断「这个对象要不要重新装配」。
 */
import type { AssetDescriptor } from './assetRegistry';
import type { BuildingPlacement, DistrictLayout, PhysicalRoute } from '@/types/layout';

/** 业务实体类型。与 Layout 的三类可渲染对象对应。 */
export type EntityType = 'district' | 'building' | 'route';

/** 渲染生命周期。`pending` = 资产在加载；`failed` = 加载失败已降级。 */
export type RenderState = 'pending' | 'ready' | 'failed';

export interface InteractionConfig {
  selectable: boolean;
  hoverHighlight: boolean;
  /** 点击后前端要做什么（不在这里发请求，只是声明意图）。 */
  clickAction: 'select-building' | 'focus-district' | 'none';
  /** 是否参与射线拾取。装饰物设 false 以降低 raycast 成本。 */
  raycastable: boolean;
}

export interface SceneObject {
  sceneObjectId: string;
  entityType: EntityType;
  /** Layout 里的稳定业务 ID（`sd-`/`sb-`/`sr-` 前缀）。 */
  entityId: string;
  assetId: string;
  transform: {
    position: [number, number, number];
    rotationY: number;
    scale: number;
  };
  interaction: InteractionConfig;
  /** 可见性。局部装配时先置 false 再点亮，避免闪烁。 */
  visible: boolean;
  renderState: RenderState;
  /** 该对象所属城区（building/route）或自身（district）。用于分区开关。 */
  districtId: string;
  /** 装配时的额外渲染参数（主题、颜色、是否 hero）。 */
  renderParams: Record<string, unknown>;
}

/** `entityType:entityId` 是稳定键；冒号不会出现在后端 slug 里（后端用 `-`）。 */
export function sceneObjectIdFor(entityType: EntityType, entityId: string): string {
  return `${entityType}:${entityId}`;
}

export interface SceneObjectRegistry {
  get(sceneObjectId: string): SceneObject | undefined;
  getByEntity(entityType: EntityType, entityId: string): SceneObject | undefined;
  all(): SceneObject[];
  byDistrict(districtId: string): SceneObject[];
  byEntityType(entityType: EntityType): SceneObject[];
  size(): number;
  ids(): string[];
}

export function createSceneObjectRegistry(objects: SceneObject[] = []): SceneObjectRegistry {
  const byId = new Map<string, SceneObject>();
  for (const obj of objects) {
    byId.set(obj.sceneObjectId, obj);
  }

  const entities = new Map<string, SceneObject>();
  for (const obj of objects) {
    entities.set(sceneObjectIdFor(obj.entityType, obj.entityId), obj);
  }

  return {
    get: (id) => byId.get(id),
    getByEntity: (entityType, entityId) => entities.get(sceneObjectIdFor(entityType, entityId)),
    all: () => [...byId.values()],
    byDistrict: (districtId) => [...byId.values()].filter((o) => o.districtId === districtId),
    byEntityType: (entityType) => [...byId.values()].filter((o) => o.entityType === entityType),
    size: () => byId.size,
    ids: () => [...byId.keys()].sort(),
  };
}

/** 城区对象：只做地面分区与标签，不可点选（点选交给区内建筑）。 */
export function districtToSceneObject(district: DistrictLayout, districtCount: number): SceneObject {
  return {
    sceneObjectId: sceneObjectIdFor('district', district.districtId),
    entityType: 'district',
    entityId: district.districtId,
    assetId: 'proc.env.platform',
    transform: {
      position: [district.center.x, district.center.y, district.center.z],
      rotationY: 0,
      scale: 1,
    },
    interaction: {
      selectable: false,
      hoverHighlight: false,
      clickAction: 'focus-district',
      // 地面圆盘大且平，参与 raycast 会把建筑点击全挡住。
      raycastable: false,
    },
    visible: true,
    renderState: 'ready',
    districtId: district.districtId,
    renderParams: {
      radius: district.radius,
      orderIndex: district.orderIndex,
      importance: district.importance,
      pattern: district.pattern,
      districtCount,
    },
  };
}

/**
 * 建筑对象。
 *
 * `position[1]` 取 `coordinate.groundHeight`（后端默认 0）而不是 `placement.position.y`：
 * M5.3 的 `position.y` 是「建筑底部相对地面的高度」，装配时建筑自己会按 footprint
 * 高度向上生长，若再叠加 y 会浮空。**这条约定写在 `M5.3-DELIVERY.md` §10 的
 * 「坐标是 XZ 平面」里，这里落实。**
 */
export function buildingToSceneObject(
  placement: BuildingPlacement,
  asset: AssetDescriptor,
  options: { groundHeight: number; isHero: boolean; accent: string; fallback: boolean },
): SceneObject {
  const { groundHeight, isHero, accent, fallback } = options;
  return {
    sceneObjectId: sceneObjectIdFor('building', placement.buildingId),
    entityType: 'building',
    entityId: placement.buildingId,
    assetId: asset.assetId,
    transform: {
      position: [placement.position.x, groundHeight, placement.position.z],
      rotationY: placement.rotationY,
      scale: placement.scale * asset.transform.scale,
    },
    interaction: {
      selectable: true,
      hoverHighlight: true,
      clickAction: 'select-building',
      raycastable: true,
    },
    visible: true,
    renderState: 'ready',
    districtId: placement.districtId,
    renderParams: {
      buildingType: placement.buildingType,
      height: placement.footprint.height,
      width: placement.footprint.width,
      depth: placement.footprint.depth,
      sourceNodeRef: placement.sourceNodeRef,
      placementStatus: placement.status,
      importance: placement.importance,
      isHero,
      accent,
      assetFallback: fallback,
    },
  };
}

/** 路/桥对象：`points` 原样带过去，渲染层自己转成曲线。 */
export function routeToSceneObject(route: PhysicalRoute, asset: AssetDescriptor): SceneObject {
  return {
    sceneObjectId: sceneObjectIdFor('route', route.routeId),
    entityType: 'route',
    entityId: route.routeId,
    assetId: asset.assetId,
    transform: {
      position: route.points.length > 0 ? [route.points[0].x, route.points[0].y, route.points[0].z] : [0, 0, 0],
      rotationY: 0,
      scale: 1,
    },
    interaction: {
      selectable: false,
      hoverHighlight: false,
      clickAction: 'none',
      // 道路贴地、面积大，开 raycast 会抢走建筑点击。
      raycastable: false,
    },
    visible: true,
    renderState: 'ready',
    districtId: '',
    renderParams: {
      kind: route.kind,
      relationType: route.relationType,
      sourceRelationId: route.sourceRelationId,
      sourceObjectId: route.sourceObjectId,
      targetObjectId: route.targetObjectId,
      width: route.width,
      directed: route.directed,
      crossDistrict: route.crossDistrict,
      evidenceStatus: route.evidenceStatus,
      points: route.points.map((p) => [p.x, p.y, p.z] as [number, number, number]),
    },
  };
}
