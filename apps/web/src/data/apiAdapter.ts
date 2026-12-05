/**
 * DTO → 渲染类型适配器（M3.3 §3）。
 *
 * 单一职责：把 API 返回的 DTO 转成现有 3D 渲染层已经消费的 BuildingSpec /
 * KnowledgeNode / DistrictMeta，字段值不做任何「美化」——id、position、
 * rotationY、footprint、height、variant 全部原样透传，保证镜头与视觉不变。
 *
 * 开发 mock 走同一个 SceneData 形状：切 API / mock 只换 Provider 的数据来源，
 * 下游组件不需要知道数据来自 PG 还是静态 TS。
 */
import type {
  BuildingSpecDTO,
  CityDTO,
  CityStatsDTO,
  DistrictMetaDTO,
  KnowledgeNodeDTO,
  WorldDataDTO,
} from '@/api/types';
import type {
  BuildingSpec,
  CityStats,
  DistrictBundle,
  DistrictId,
  DistrictMeta,
  KnowledgeNode,
} from '@/types/city';
import {
  ALL_BUILDINGS,
  CITY_DISTRICTS,
  CITY_STATS,
  DISTRICTS,
} from '@/data/cityData';
import { KNOWLEDGE_NODES } from '@/data/knowledge';

export interface SceneData {
  buildings: BuildingSpec[];
  districts: Record<DistrictId, DistrictMeta>;
  districtList: DistrictBundle[];
  knowledgeMap: Map<string, KnowledgeNode>;
  stats: CityStats;
}

/** BuildingSpecDTO 与 BuildingSpec 逐字段一致：显式逐字段构造，避免结构漂移。 */
export function toBuildingSpec(dto: BuildingSpecDTO): BuildingSpec {
  return {
    id: dto.id,
    kind: dto.kind,
    type: dto.type,
    name: dto.name,
    districtId: dto.districtId,
    position: dto.position,
    rotationY: dto.rotationY,
    footprint: dto.footprint,
    height: dto.height,
    variant: dto.variant,
    units: dto.units,
    description: dto.description,
    knowledgeNodeIds: dto.knowledgeNodeIds,
    masteryStatus: dto.masteryStatus,
  };
}

export function toKnowledgeNode(dto: KnowledgeNodeDTO): KnowledgeNode {
  return {
    id: dto.id,
    title: dto.title,
    category: dto.category,
    districtId: dto.districtId,
    summary: dto.summary,
    keyPoints: dto.keyPoints,
    difficulty: dto.difficulty,
  };
}

function toDistrictMeta(dto: DistrictMetaDTO): DistrictMeta {
  return {
    id: dto.id,
    name: dto.name,
    cnName: dto.cnName,
    center: dto.center,
    radius: dto.radius,
    accent: dto.accent,
    signature: dto.signature,
    description: dto.description,
  };
}

function toStats(dto: CityStatsDTO): CityStats {
  return {
    buildingCount: dto.buildingCount,
    districtCount: dto.districtCount,
    totalUnits: dto.totalUnits,
  };
}

/** 首屏两份响应合成一份场景数据：city 提供城区/统计，world 提供建筑/知识/关系。 */
export function buildSceneData(city: CityDTO, world: WorldDataDTO): SceneData {
  const districts = {} as Record<DistrictId, DistrictMeta>;
  const districtList: DistrictBundle[] = [];

  for (const bundle of city.districts) {
    const meta = toDistrictMeta(bundle.meta);
    districts[meta.id] = meta;
    districtList.push({
      id: bundle.id,
      meta,
      buildings: bundle.buildings.map(toBuildingSpec),
    });
  }

  const knowledgeMap = new Map<string, KnowledgeNode>();
  for (const node of world.knowledgeNodes) {
    knowledgeMap.set(node.id, toKnowledgeNode(node));
  }

  return {
    buildings: world.buildings.map(toBuildingSpec),
    districts,
    districtList,
    knowledgeMap,
    // 以 city 的 stats 为准（与 world.stats 同源）；world 仅作兜底。
    stats: toStats(city.stats ?? world.stats),
  };
}

/** 显式 mock（仅开发、需 VITE_USE_MOCK_DATA=true）：复用静态数据，形状与 API 一致。 */
export function buildMockSceneData(): SceneData {
  const knowledgeMap = new Map<string, KnowledgeNode>();
  for (const node of KNOWLEDGE_NODES) knowledgeMap.set(node.id, node);

  return {
    buildings: ALL_BUILDINGS,
    districts: DISTRICTS,
    districtList: CITY_DISTRICTS,
    knowledgeMap,
    stats: CITY_STATS,
  };
}
