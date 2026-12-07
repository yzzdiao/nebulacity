/**
 * M5.1 World Blueprint 前端类型契约。
 *
 * 与后端 `backend/app/world/schemas.py` 一一对应，字段名保持 camelCase
 * （后端 `CamelModel` 用 `alias_generator=to_camel` 输出）。
 *
 * 三条边界，写在这里是为了让后来改代码的人先看到：
 *
 * 1. **这里没有 Three.js 类型。** 一个 `Vector3` 都没有。Blueprint 是设计图，
 *    不是场景；坐标是 `{x, z}` 平面数对 + `height` 标量，不是 `[x, y, z]`。
 *    转换发生在 Adapter（`apps/web/src/data/blueprintAdapter.ts`），不在类型层。
 * 2. **这里没有 Mesh 参数。** `asset` 只给 `assetId` + `variantParams`，
 *    具体几何由 `engine/city/buildings/` 的组件决定。改资产不改契约。
 * 3. **所有 ID 都是不透明字符串。** 不要解析 `sd-`/`sb-`/`sr-`/`ma-`/`sc-` 前缀做业务
 *    分支——前缀只是可读性，语义在 `kind` 字段上。唯一例外是 `traceRef`：
 *    它是回指 M4 图谱的锚点，前端**只展示**、不做查询。
 */

/** 蓝图 schema 版本。后端不兼容改动时递增；前端据此拒绝渲染。 */
export const BLUEPRINT_SCHEMA_VERSION = 'm5.1.0' as const;

/** 世界对象的四层粒度。 */
export type WorldObjectKind = 'district' | 'building' | 'room' | 'anchor';

/** 空间单元层级（用于 UI 面包屑与相机焦点层级）。 */
export type SpatialUnit = 'world' | 'district' | 'building' | 'room';

/**
 * 空间连接形态。**不同关系不能画成同一种道路**（M5.1 §4），
 * 所以形态是一等字段而不是渲染期推断。
 */
export type ConnectionKind =
  | 'trunk_road'
  | 'local_road'
  | 'hierarchy_link'
  | 'dependency_link'
  | 'span_bridge'
  | 'impl_conduit'
  | 'contrast_channel'
  | 'orphan_dock';

export type LayoutStrategy = 'slot_ring' | 'grid' | 'voronoi' | 'manual';

export type BlueprintStatus = 'draft' | 'ready' | 'stale' | 'archived';

/** 记忆物五形态（来自 `docs/03-3d-world-spec.md` §4.5）。 */
export type AnchorKind = 'cube' | 'shard' | 'orb' | 'tablet' | 'ring';

/** M4 图谱的六种关系类型，原样透传，不做归一。 */
export type GraphRelationType =
  | 'prerequisite'
  | 'contains'
  | 'depends_on'
  | 'related_to'
  | 'implements'
  | 'contrasts_with';

export interface Point2D {
  x: number;
  /** 注意：是 z，不是 y。Three.js 里地面平面是 XZ，Y 是高度。 */
  z: number;
}

export interface Bounds2D {
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
}

export interface Footprint {
  width: number;
  depth: number;
}

/**
 * 回指 M4 KnowledgeGraph 的追溯锚点。
 *
 * `sourceRef` 是图谱快照内的节点 ref（`GraphDraftContent.nodes[].source_ref`），
 * `graphNodeSlug` 是落库后的 `graph_nodes.slug`（可能为空：图谱尚未绑定）。
 * **前端不用它发请求**；它是给「这栋楼凭什么存在」这个问题留的答案。
 */
export interface TraceRef {
  sourceRef: string;
  graphNodeSlug: string;
  canonicalName: string;
  domainId: string;
  category: string;
  difficulty: string;
}

/**
 * 视觉资产引用。**不含 GLB 内容、不含 URL、不含贴图**。
 * `assetId` 形如 `bld.core` / `artifact.cube`，由前端 REGISTRY 查表。
 */
export interface AssetReference {
  assetId: string;
  manifestVersion: string;
  /** 参数化档位：`floors` / `crown` / `palette` 等，由建筑组件自行解释。 */
  variantParams: Record<string, string | number | boolean>;
  scale: number;
}

export interface MemoryAnchor {
  anchorId: string;
  kind: AnchorKind;
  trace: TraceRef;
  /** 房间内极坐标角度（弧度）。0 指向 +X。 */
  angle: number;
  /** 距房间中心半径。 */
  radius: number;
  height: number;
  label: string;
  /** 该记忆物描述的是哪条关系（`ring` 类才非空）。 */
  relationSlug: string;
  asset: AssetReference;
}

export interface SpatialRoom {
  roomId: string;
  buildingId: string;
  name: string;
  /** 所在楼层序号（0 起）。 */
  level: number;
  trace: TraceRef;
  radius: number;
  height: number;
  anchors: MemoryAnchor[];
  /** 被合并进本房间的其它节点 ref（`maxRoomsPerBuilding` 溢出时）。 */
  mergedNodeRefs: string[];
}

export interface SpatialBuilding {
  buildingId: string;
  districtId: string;
  name: string;
  /** 五类之一：`knowledge-tower` / `research-building` / `data-center` /
   *  `residential-tower` / `energy-core`。用 string 而非字面量联合，
   *  是为了让 Blueprint 能引入新形态而不必同步改前端类型。 */
  kind: string;
  trace: TraceRef;
  position: Point2D;
  rotationY: number;
  footprint: Footprint;
  height: number;
  /** 形状变体种子（0-999），与 `position` 一起决定外观细节。 */
  variant: number;
  /** 展示用「单元数」，取自 M4.2 learning phase 或节点计数。 */
  units: number;
  /** 图谱度数，决定体量与是否为 hub。 */
  degree: number;
  isHub: boolean;
  rooms: SpatialRoom[];
  mergedNodeRefs: string[];
  asset: AssetReference;
  description: string;
  anchorCount: number;
}

export interface SpatialDistrict {
  districtId: string;
  /** 显示名（英文 domain 标签）。 */
  name: string;
  cnName: string;
  /** 对应 M4 节点的 `metadata.domain_id`。`unclassified` 表示未归类。 */
  domainId: string;
  description: string;
  center: Point2D;
  radius: number;
  accent: string;
  /** 该区主力建筑形态。 */
  signature: string;
  orderIndex: number;
  bounds: Bounds2D;
  buildings: SpatialBuilding[];
  /** 归属本区但未上升为建筑的节点（度数为 0）。 */
  orphanNodeRefs: string[];
}

export interface SpatialConnectionEndpoint {
  kind: WorldObjectKind;
  objectId: string;
}

export interface SpatialConnection {
  connectionId: string;
  /** M4 `knowledge_relations.slug`，原样保留（M5.1 §4 强制）。 */
  relationSlug: string;
  /** M4 关系类型原样保留。 */
  relationType: string;
  kind: ConnectionKind;
  source: SpatialConnectionEndpoint;
  target: SpatialConnectionEndpoint;
  weight: number;
  /** 来自 M4 evidence binding 的聚合态：`supported` / `partially_supported` /
   *  `conflicting` / `unsupported` / `unspecified`。 */
  evidenceStatus: string;
  /** `false` 表示双向可走（`related_to` / `contrasts_with`）。 */
  directed: boolean;
  /** 路面宽度（u）。由形态决定，不由关系权重决定。 */
  width: number;
  /** 是否绘制流动光带（只有主干道/区内路画，其余不画）。 */
  flow: boolean;
  /** 侧向弯曲偏移量，防止多条平行连接完全重叠。 */
  bend: number;
  crossDistrict: boolean;
  reason: string;
}

export interface WorldGenerationMetadata {
  generator: string;
  generatorVersion: string;
  layoutStrategy: LayoutStrategy;
  /** 生成配置的 sha256 前缀。**同图同配置 → 同 checksum → 可复现**。 */
  configSignature: string;
  seed: number;
  /** 整张蓝图的规范化 checksum；`verify` 用它判「有没有被改过」。 */
  checksum: string;
  semanticPlanRef: string;
  nodeCount: number;
  relationCount: number;
  districtCount: number;
  buildingCount: number;
  roomCount: number;
  anchorCount: number;
  connectionCount: number;
  orphanCount: number;
  mergedNodeCount: number;
  elapsedMs: number;
  /** 布局降级/碰撞未收敛/合并等非致命提示。**必须展示**，不许静默。 */
  warnings: string[];
}

export interface GeometryConfig {
  platformRadius: number;
  districtRingRatio: number;
  districtRadiusRatio: number;
  buildingSlotCount: number;
  buildingRingMin: number;
  buildingRingMax: number;
  coreBuildingHeight: number;
  heroHeightMultiplier: number;
  coordinateQuantum: number;
  minSpacingFactor: number;
}

export interface DistrictGenerationConfig {
  maxDistricts: number;
  minBuildingsPerDistrict: number;
  palette: string[];
}

export interface BuildingGenerationConfig {
  maxBuildingsPerDistrict: number;
  maxRoomsPerBuilding: number;
  groupByDomain: boolean;
  promoteHubs: boolean;
  hubDegreeThreshold: number;
  /** difficulty → building kind 的映射表（后端可配，前端只读）。 */
  difficultyKind: Record<string, string>;
}

export interface WorldGenerationConfig {
  layoutStrategy: LayoutStrategy;
  stylePreset: string;
  seed: number;
  districts: DistrictGenerationConfig;
  buildings: BuildingGenerationConfig;
  geometry: GeometryConfig;
  includeAnchors: boolean;
  propagateEvidenceStatus: boolean;
}

export interface WorldBlueprint {
  worldId: string;
  /** 唯一输入：M4.4 `graph_versions.graph_id`。 */
  graphId: string;
  /** 唯一输入版本号。**只读已提交版本，绝不读草稿**。 */
  graphVersion: number;
  schemaVersion: string;
  generationConfig: WorldGenerationConfig;
  districts: SpatialDistrict[];
  connections: SpatialConnection[];
  generationMetadata: WorldGenerationMetadata;
  blueprintVersion: number;
  configVersion: string;
  assetVersion: string;
  status: BlueprintStatus;
  /** objectId → 父 objectId，用于「从节点反查到区/楼/房」与面包屑。 */
  traceIndex: Record<string, string>;
  bounds: Bounds2D;
}

// ------------------------------------------------------------------ API DTO

export interface WorldSummary {
  worldId: string;
  graphId: string;
  name: string;
  description: string;
  status: string;
  generationConfig: Record<string, unknown>;
  currentBlueprintVersion: number;
  latestGraphVersionNo: number;
  createdAt: string;
  updatedAt: string;
}

export interface BlueprintSummary {
  worldId: string;
  blueprintVersion: number;
  graphId: string;
  graphVersion: number;
  schemaVersion: string;
  status: BlueprintStatus;
  checksum: string;
  districtCount: number;
  buildingCount: number;
  roomCount: number;
  anchorCount: number;
  connectionCount: number;
  staleReason: string;
  createdAt: string;
}

export interface ObjectDiffEntry {
  stableId: string;
  kind: WorldObjectKind;
  from?: Point2D | Record<string, number>;
  to?: Point2D | Record<string, number>;
}

/** 与上一版蓝图的差异。首次生成时全部为空、`kept` 为 0。 */
export interface BlueprintDiff {
  added: string[];
  removed: string[];
  kept: number;
  moved: ObjectDiffEntry[];
  reshaped: ObjectDiffEntry[];
  /** 0–1。1 表示所有旧 ID 都复用（没有新节点时应当恒为 1）。 */
  stableIdReuseRate: number;
}

export interface BlueprintDetail {
  worldId: string;
  blueprintVersion: number;
  graphId: string;
  graphVersion: number;
  schemaVersion: string;
  status: BlueprintStatus;
  checksum: string;
  staleReason: string;
  createdAt: string;
  blueprint: WorldBlueprint;
  generationMetadata: WorldGenerationMetadata;
  diff: BlueprintDiff | Record<string, never>;
}

export interface GenerateBlueprintResponse {
  world: WorldSummary;
  blueprint: BlueprintSummary;
  detail: BlueprintDetail;
  diff: BlueprintDiff | Record<string, never>;
  reusedWorld: boolean;
}

/** 对象索引的一行。`removedInVersion` 非空 = 该对象已在某次重建中消失。 */
export interface WorldObjectSummary {
  stableId: string;
  kind: WorldObjectKind;
  parentStableId: string;
  graphNodeRef: string;
  graphNodeId: string | null;
  firstVersion: number;
  lastVersion: number;
  removedInVersion: number | null;
  position: Record<string, number>;
  payload: Record<string, unknown>;
}

export interface GenerateBlueprintRequest {
  graphId: string;
  /** 0 = 用最新已提交版本。 */
  graphVersion?: number;
  worldId?: string;
  config?: Partial<WorldGenerationConfig>;
  rebuildDistricts?: string[];
  reuseStableIds?: boolean;
}

export interface WorldVerifyReport {
  worldId: string;
  blueprintVersion: number;
  graphVersion: number;
  valid: boolean;
  checksumMatch: boolean;
  issues: string[];
  counts: Record<string, number>;
}

export interface WorldSyncResult {
  stale: boolean;
  worldVersion: number;
  latestGraphVersion: number;
  marked: number;
}

// ---------------------------------------------------------------- 运行时守卫

/**
 * 版本守卫。前端拿到蓝图先验 `schemaVersion`：
 * 主版本不同 → 拒绝渲染（宁可白屏报错，也不把旧蓝图按新语义画错）。
 */
export function isCompatibleBlueprint(blueprint: WorldBlueprint): boolean {
  const [bpMajor] = blueprint.schemaVersion.split('.');
  const [localMajor] = BLUEPRINT_SCHEMA_VERSION.split('.');
  return bpMajor === localMajor;
}

/** 扁平遍历：区 → 楼 → 房 → 锚。Adapter 与搜索共用一个顺序。 */
export function* walkBlueprint(
  blueprint: WorldBlueprint,
): Generator<
  | { kind: 'district'; value: SpatialDistrict }
  | { kind: 'building'; value: SpatialBuilding }
  | { kind: 'room'; value: SpatialRoom }
  | { kind: 'anchor'; value: MemoryAnchor }
> {
  for (const district of blueprint.districts) {
    yield { kind: 'district', value: district };
    for (const building of district.buildings) {
      yield { kind: 'building', value: building };
      for (const room of building.rooms) {
        yield { kind: 'room', value: room };
        for (const anchor of room.anchors) {
          yield { kind: 'anchor', value: anchor };
        }
      }
    }
  }
}
