/**
 * Blueprint → 渲染数据适配器（M5.1 §6 的「Adapter 边界」）。
 *
 * **为什么单独一层，而不是直接让 SceneCanvas 吃 Blueprint：**
 * Blueprint 是设计图（可版本化、可校验、可复现），渲染层吃的是 BuildingSpec /
 * DistrictMeta（带 Three.js 友好形状：`position: [x, z]`、整型 footprint）。
 * 两者字段名相同不代表语义相同——`SpatialBuilding.position` 是 `{x, z}` 对象，
 * `BuildingSpec.position` 是二元组；`SpatialRoom` 在 Blueprint 里是语义单元，
 * 在渲染层要折算成 `units` 计数。把这些换算钉在一个文件里，改一侧不会静默
 * 污染另一侧。
 *
 * **M5.1 的交付边界**：本文件只提供纯函数转换，不改 `SceneCanvas`。
 * 接线（把 `buildBlueprintSceneData` 的输出喂给 `<SceneCanvas>`）属于 M5.2。
 * 这样 M5.1 可以独立验收：给定同一份 Blueprint，输出必须逐字节相同。
 *
 * **不引入 Three.js 类型**：这里只产出普通对象，`Vector3` 之类留在 engine/。
 */
import type {
  MemoryAnchor,
  SpatialBuilding,
  SpatialConnection,
  SpatialDistrict,
  SpatialRoom,
  WorldBlueprint,
} from '@/types/blueprint';
import type {
  BuildingSpec,
  CityStats,
  DistrictMeta,
  KnowledgeNode,
} from '@/types/city';

/**
 * 渲染层用的建筑：唯一差别是 `districtId` 放开成任意字符串。
 *
 * 现有 `BuildingSpec.districtId` 是四值字面量联合，因为静态城市只认四区；
 * 生成世界的城区由 `metadata.domain_id` 决定，数量与名字都不固定。这里放宽
 * 而不是去改 `types/city.ts`——改那个联合会让 `DISTRICTS[...]` 的所有下标访问
 * 立刻失去类型保障。
 */
export interface RenderBuildingSpec extends Omit<BuildingSpec, 'districtId'> {
  districtId: string;
  /** 该建筑在 Blueprint 里的真实 ID（`sb-...`），与渲染用 `id` 相同。 */
  stableId: string;
  /** 房间数，UI 用；渲染层不需要。 */
  roomCount: number;
}

/** 渲染层用的城区：同样放开 id 联合。 */
export interface RenderDistrictMeta extends Omit<DistrictMeta, 'id'> {
  id: string;
  /** 未归类节点数（`orphanNodeRefs.length`），提示面板用。 */
  orphanCount: number;
}

export interface BlueprintSceneData {
  /** 直接喂 `<SceneCanvas buildings>` 用。 */
  buildings: RenderBuildingSpec[];
  /** 按 districtId 索引，与现有 `districts` 同形状。 */
  districts: Record<string, RenderDistrictMeta>;
  districtList: RenderDistrictMeta[];
  /** 以 `trace.sourceRef` 为键：Blueprint 的节点 ID 就是图谱快照的 ref。 */
  knowledgeMap: Map<string, RenderKnowledgeNode>;
  /** 供 `RoadNetwork` 替换用的连接数据（M5.2 接线，M5.1 只产出）。 */
  connections: SpatialConnection[];
  stats: CityStats;
  /** 生成期非致命提示。**必须展示**，不许静默（§5）。 */
  warnings: string[];
  /** 蓝图 checksum，用于「当前场景对应哪一版」。 */
  checksum: string;
  schemaVersion: string;
}

const DIFFICULTY_TO_MASTERY = 'not-started' as const;

/** `{x, z}` → `[x, z]`。现有渲染层用二元组，第一个是 x，第二个是 z（地面平面）。 */
function toPosition(point: { x: number; z: number }): [number, number] {
  return [point.x, point.z];
}

/** footprint 在 Blueprint 里是浮点，渲染层按整型消费（与静态城市一致）。 */
function toFootprint(footprint: { width: number; depth: number }): {
  width: number;
  depth: number;
} {
  return {
    width: Math.round(footprint.width),
    depth: Math.round(footprint.depth),
  };
}

/**
 * `units` 在 Blueprint 里没有独立字段（它是 M4.2 的 learning phase 概念）。
 * 渲染层用它做窗户密度与电梯间距的除数，取房间数即可；为 0 时兜底 1，
 * 避免下游除零。
 */
function unitsOf(building: SpatialBuilding): number {
  return Math.max(1, building.rooms.length);
}

function toRenderBuilding(
  building: SpatialBuilding,
  districtCnName: string,
): RenderBuildingSpec {
  return {
    id: building.buildingId,
    stableId: building.buildingId,
    kind: building.kind as BuildingSpec['kind'],
    type: building.kind,
    name: building.name,
    districtId: building.districtId,
    position: toPosition(building.position),
    rotationY: building.rotationY,
    footprint: toFootprint(building.footprint),
    height: Math.round(building.height),
    variant: building.variant,
    units: unitsOf(building),
    description: building.description || `${districtCnName} · ${building.name}`,
    // 房间的 sourceRef 就是图谱节点 ref；渲染层用它反查 knowledgeMap。
    knowledgeNodeIds: building.rooms.map((room) => room.trace.sourceRef).filter(Boolean),
    masteryStatus: DIFFICULTY_TO_MASTERY,
    roomCount: building.rooms.length,
  };
}

function toRenderDistrict(district: SpatialDistrict): RenderDistrictMeta {
  return {
    id: district.districtId,
    name: district.name,
    cnName: district.cnName,
    center: toPosition(district.center),
    radius: district.radius,
    accent: district.accent,
    signature: district.signature as DistrictMeta['signature'],
    description: district.description,
    orphanCount: district.orphanNodeRefs.length,
  };
}

/**
 * 渲染层用的知识点：同样把 `districtId` 放开成任意字符串。
 * 其余字段与 `KnowledgeNode` 一致，下游 `knowledgeMap` 的消费方（标签、颜色）
 * 只读 title / difficulty / keyPoints，不受影响。
 */
export interface RenderKnowledgeNode extends Omit<KnowledgeNode, 'districtId'> {
  districtId: string;
}

/**
 * 房间 → KnowledgeNode。
 *
 * Blueprint 的 `SpatialRoom.trace` 只带 `canonicalName` / `category` /
 * `difficulty` / `domainId`，没有 `definition` 与 `keyPoints`——那两个字段
 * 在图谱快照里，M5.1 的蓝图刻意不复制正文（避免正文两处漂移）。所以这里
 * `summary` 留空、`keyPoints` 取记忆物 label。要展示完整正文，前端应带
 * `trace.sourceRef` 回 M4.4 查详情，而不是期望蓝图里有全文。
 */
function toKnowledgeNode(
  room: SpatialRoom,
  districtId: string,
): RenderKnowledgeNode {
  return {
    id: room.trace.sourceRef,
    title: room.trace.canonicalName,
    category: room.trace.category,
    districtId,
    summary: '',
    keyPoints: room.anchors.map((anchor: MemoryAnchor) => anchor.label).filter(Boolean),
    difficulty: normalizeDifficulty(room.trace.difficulty),
  };
}

function normalizeDifficulty(value: string): KnowledgeNode['difficulty'] {
  if (value === 'foundation' || value === 'intermediate' || value === 'advanced') {
    return value;
  }
  return 'intermediate';
}

/** 统计与后端 `generationMetadata` 保持一致，不从数组长度重算（重算会掩盖后端 bug）。 */
function toStats(blueprint: WorldBlueprint): CityStats {
  const meta = blueprint.generationMetadata;
  return {
    buildingCount: meta.buildingCount,
    districtCount: meta.districtCount,
    totalUnits: blueprint.districts.reduce(
      (sum, district) =>
        sum + district.buildings.reduce((inner, building) => inner + unitsOf(building), 0),
      0,
    ),
  };
}

/**
 * 主转换。纯函数：同一份 Blueprint 必须得到同一份输出（不含时间戳、不含随机）。
 */
export function buildBlueprintSceneData(blueprint: WorldBlueprint): BlueprintSceneData {
  const districts: Record<string, RenderDistrictMeta> = {};
  const districtList: RenderDistrictMeta[] = [];
  const buildings: RenderBuildingSpec[] = [];
  const knowledgeMap = new Map<string, RenderKnowledgeNode>();

  for (const district of blueprint.districts) {
    const meta = toRenderDistrict(district);
    districts[meta.id] = meta;
    districtList.push(meta);

    for (const building of district.buildings) {
      buildings.push(toRenderBuilding(building, district.cnName));
      for (const room of building.rooms) {
        const node = toKnowledgeNode(room, district.districtId);
        if (node.id && !knowledgeMap.has(node.id)) knowledgeMap.set(node.id, node);
      }
    }
  }

  return {
    buildings,
    districts,
    districtList,
    knowledgeMap,
    connections: blueprint.connections,
    stats: toStats(blueprint),
    warnings: blueprint.generationMetadata.warnings,
    checksum: blueprint.generationMetadata.checksum,
    schemaVersion: blueprint.schemaVersion,
  };
}

/**
 * 反查：渲染层只拿到 `sourceRef`，要回答「这个知识点属于哪栋楼/哪个区」时用。
 * O(n) 一次建表，比每次遍历快，也比在组件里做 find 稳定。
 */
export function buildTraceIndexMap(
  blueprint: WorldBlueprint,
): Map<string, { districtId: string; buildingId: string; roomId: string }> {
  const index = new Map<string, { districtId: string; buildingId: string; roomId: string }>();
  for (const district of blueprint.districts) {
    for (const building of district.buildings) {
      for (const room of building.rooms) {
        if (room.trace.sourceRef) {
          index.set(room.trace.sourceRef, {
            districtId: district.districtId,
            buildingId: building.buildingId,
            roomId: room.roomId,
          });
        }
      }
    }
  }
  return index;
}

/**
 * 差异摘要 → 人话。前端只需要三种动作：新增要淡入、移除要淡出、移动要补间。
 * 返回的字符串供 UI 提示，不做逻辑判断。
 */
export function summarizeDiff(diff: {
  added?: string[];
  removed?: string[];
  kept?: number;
  moved?: unknown[];
  reshaped?: unknown[];
  stableIdReuseRate?: number;
}): string {
  const added = diff.added?.length ?? 0;
  const removed = diff.removed?.length ?? 0;
  const kept = diff.kept ?? 0;
  const moved = diff.moved?.length ?? 0;
  const reuse = diff.stableIdReuseRate;
  const parts = [`新增 ${added}`, `移除 ${removed}`, `保留 ${kept}`];
  if (moved) parts.push(`移动 ${moved}`);
  if (typeof reuse === 'number') parts.push(`ID 复用 ${(reuse * 100).toFixed(0)}%`);
  return parts.join(' · ');
}
