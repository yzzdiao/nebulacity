/**
 * M5.3 Spatial Layout 的前端类型契约（M5.4 §二·1「M5.3 实际数据契约」）。
 *
 * **为什么单独一个文件**：后端 `SpatialLayoutResult` 是 12 个嵌套模型；前端只需要
 * 「装配层要吃的那几个字段」。把完整形状抄一遍会让后端一加字段就要改前端，
 * 抄少了又会在装配时才炸。这里只声明**装配真正消费的字段**，其余靠
 * `LayoutDetailDTO` 的 `layout` 原样接住，不声明就当不存在。
 *
 * **不引入 Three.js 类型**（M5.4 §七）：坐标是 `{x, y, z}` 数值对象，
 * `Vector3` 只在 `engine/scene/` 里出现。
 *
 * **权威来源**：`backend/app/layout/schemas.py`。字段名已用后端
 * `model_dump_json(by_alias=True)` 实测导出（2026-12-09），不是凭记忆写的。
 */

/** 后端 `LAYOUT_SCHEMA_VERSION`。主版本不同即拒绝装配（见 `isCompatibleLayout`）。 */
export const LAYOUT_SCHEMA_VERSION = 'm5.3.0';

/** 坐标契约：后端保证 `axis_up=y` / `ground_plane=xz`。前端装配前要核对。 */
export interface CoordinateContract {
  axisUp: string;
  groundPlane: string;
  unit: string;
  groundHeight: number;
  quantum: number;
  buildingAnchor: string;
  boundsMin: number;
  boundsMax: number;
}

export interface Point3D {
  x: number;
  y: number;
  z: number;
}

export interface Bounds3D {
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
  minZ: number;
  maxZ: number;
}

export interface Footprint3D {
  width: number;
  depth: number;
  height: number;
}

export type DistrictPattern =
  | 'core_ring'
  | 'circular'
  | 'ring'
  | 'grid'
  | 'radial'
  | 'organic'
  | 'custom';

export type PlacementStatus = 'placed' | 'clamped' | 'fallback' | 'rejected';

/** 八种物理路形态，与后端 `RouteKind` 逐字对应。 */
export type RouteKind =
  | 'trunk_road'
  | 'local_road'
  | 'hierarchy_link'
  | 'dependency_link'
  | 'span_bridge'
  | 'impl_conduit'
  | 'contrast_channel'
  | 'orphan_dock';

export interface DistrictLayout {
  districtId: string;
  domainId: string;
  name: string;
  center: Point3D;
  radius: number;
  bounds: Bounds3D;
  pattern: DistrictPattern;
  orderIndex: number;
  importance: number;
}

export interface BuildingPlacement {
  buildingId: string;
  districtId: string;
  sourceNodeRef: string;
  buildingType: string;
  position: Point3D;
  rotationY: number;
  scale: number;
  footprint: Footprint3D;
  bounds: Bounds3D;
  status: PlacementStatus;
  importance: number;
}

/**
 * 物理路。
 *
 * `sourceRelationId` 是**语义关系的原始 ID**（M5.4 §三C/E 要求保留）：
 * 一条路的几何可以重算，但它源自哪条 `KnowledgeRelation` 不能丢，
 * 否则「这条路为什么存在」再也答不上来。
 */
export interface PhysicalRoute {
  routeId: string;
  sourceRelationId: string;
  sourceObjectId: string;
  targetObjectId: string;
  relationType: string;
  kind: RouteKind;
  points: Point3D[];
  width: number;
  directed: boolean;
  crossDistrict: boolean;
  detourOf: string[];
  evidenceStatus: string;
}

export interface QualityReport {
  collisionRate: number;
  districtBalance: number;
  buildingSpacing: number;
  accessibility: number;
  roadLength: number;
  isolatedBuildings: number;
  spaceOccupancy: number;
  boundaryViolations: number;
  issues: string[];
}

export interface LayoutMetadata {
  seed: number;
  algorithmVersion: string;
  layoutVersion: number;
  inputFingerprint: string;
  configSignature: string;
  schemaVersion: string;
  stableIds: string[];
  warnings: string[];
  elapsedMs: number;
}

export interface LayoutCollisionIssue {
  kind: string;
  a: string;
  b: string;
  distance: number;
  required: number;
  [key: string]: unknown;
}

export interface CollisionReport {
  checkedPairs: number;
  issues: LayoutCollisionIssue[];
  resolvedCount: number;
  unresolvedCount: number;
  indexUsed: string;
  converged: boolean;
}

/** M5.3 的完整输出，装配层唯一输入。 */
export interface SpatialLayoutResult {
  layoutId: string;
  worldId: string;
  graphId: string;
  graphVersion: number;
  districts: DistrictLayout[];
  buildings: BuildingPlacement[];
  routes: PhysicalRoute[];
  collisions: CollisionReport;
  quality: QualityReport;
  metadata: LayoutMetadata;
  coordinate: CoordinateContract;
  /** nodeRef → buildingId，用于「这个知识点在哪栋楼」。 */
  traceIndex: Record<string, string>;
}

/** `GET /layouts/{id}` 的 `data` 结构（M5.3 API DTO）。 */
export interface LayoutSummary {
  layoutId: string;
  worldId: string;
  graphId: string;
  graphVersion: number;
  layoutVersion: number;
  algorithmVersion: string;
  configSignature: string;
  inputFingerprint: string;
  checksum: string;
  status: string;
  districtCount: number;
  buildingCount: number;
  routeCount: number;
  collisionCount: number;
  createdAt: string;
  updatedAt: string;
}

export interface LayoutDiffDTO {
  added: string[];
  removed: string[];
  kept: number;
  reshaped: string[];
  moved: Array<{ stableId: string; kind: string; from: unknown; to: unknown }>;
  stableIdReuseRate: number;
}

export interface LayoutValidationReport {
  valid: boolean;
  errors: Array<{ code: string; message: string; ref: string; detail: Record<string, unknown> }>;
  warnings: Array<{ code: string; message: string; ref: string; detail: Record<string, unknown> }>;
  coverage: number;
  duplicateAssignments: string[];
  missingNodes: string[];
  invalidRelations: string[];
  checkedAt: string;
}

export interface LayoutDetailDTO {
  summary: LayoutSummary;
  layout: SpatialLayoutResult;
  validation: LayoutValidationReport;
  diff: LayoutDiffDTO;
}

/**
 * 主版本相容检查。
 *
 * 只比主版本号：`m5.3.1` 与 `m5.3.0` 相容（补丁级），`m5.4.0` 不相容。
 * 理由：次版本只允许加可选字段与枚举值，装配层对未知字段是容忍的；
 * 主版本才是「结构变了」的信号。**不相容就明确拒绝，不猜。**
 */
export function isCompatibleLayout(layout: { metadata?: { schemaVersion?: string } }): boolean {
  const version = layout.metadata?.schemaVersion;
  if (!version) return false;
  const [major] = version.split('.');
  const [targetMajor] = LAYOUT_SCHEMA_VERSION.split('.');
  return major === targetMajor;
}

/** 坐标契约是否满足装配前提（`y` 向上、地面是 `xz`）。 */
export function hasUsableCoordinateContract(coordinate: CoordinateContract): boolean {
  return coordinate.axisUp === 'y' && coordinate.groundPlane === 'xz';
}
