/**
 * 前端 API 层类型：与后端 backend/app/schemas/*.py 的 camelCase 输出逐字段对齐。
 * M3.1 阶段只提供类型与客户端，不改写 App 现有数据读取逻辑。
 */
export type DistrictId =
  | 'agent-architecture'
  | 'rag-research'
  | 'model-engineering'
  | 'python-backend';

export type DistrictScope = DistrictId | 'core';

export type BuildingKind =
  | 'knowledge-tower'
  | 'research-building'
  | 'data-center'
  | 'residential-tower'
  | 'energy-core';

export type MasteryStatus = 'not-started' | 'learning' | 'mastered';

export type KnowledgeDifficulty = 'foundation' | 'intermediate' | 'advanced';

export interface ApiResponse<T> {
  code: number;
  message: string;
  data: T;
}

export interface FootprintDTO {
  width: number;
  depth: number;
}

export interface KnowledgeNodeDTO {
  id: string;
  title: string;
  category: string;
  districtId: DistrictScope;
  summary: string;
  keyPoints: string[];
  difficulty: KnowledgeDifficulty;
}

export interface BuildingSpecDTO {
  id: string;
  kind: BuildingKind;
  type: string;
  name: string;
  districtId: DistrictScope;
  position: [number, number];
  rotationY: number;
  footprint: FootprintDTO;
  height: number;
  variant: number;
  units: number;
  description: string;
  knowledgeNodeIds: string[];
  masteryStatus: MasteryStatus;
}

export interface DistrictMetaDTO {
  id: DistrictId;
  name: string;
  cnName: string;
  center: [number, number];
  radius: number;
  accent: string;
  signature: BuildingKind;
  description: string;
}

export interface DistrictBundleDTO {
  id: DistrictId;
  meta: DistrictMetaDTO;
  buildings: BuildingSpecDTO[];
}

export interface CityStatsDTO {
  buildingCount: number;
  districtCount: number;
  totalUnits: number;
}

export interface CityDTO {
  id: string;
  name: string;
  description: string;
  stats: CityStatsDTO;
  districts: DistrictBundleDTO[];
}

export interface HealthDTO {
  status: 'ok';
  appName: string;
  version: string;
  environment: string;
}

/* ---------- M3.1B 新增：关系与世界聚合 ---------- */

/**
 * 关系类型与后端 schemas/relation.py 的 RelationType 一致。
 * 'extends' 当前没有任何一条边使用，但类型保留：它对应「专题深入」语义，
 * 将来由 LLM 抽取或人工标注写入，前端不必为此改类型。
 */
export type RelationType = 'prerequisite' | 'related' | 'extends';

export interface KnowledgeRelationDTO {
  id: string;
  sourceId: string;
  targetId: string;
  relationType: RelationType;
  /** 0 < weight <= 1：边成立的置信度，供前端映射线宽 / 透明度。 */
  weight: number;
}

/** GET /cities/{city_id}/world 的返回体：一次拿齐可探索世界。 */
export interface WorldDataDTO {
  cityId: string;
  name: string;
  description: string;
  stats: CityStatsDTO;
  buildings: BuildingSpecDTO[];
  knowledgeNodes: KnowledgeNodeDTO[];
  relations: KnowledgeRelationDTO[];
}

/** 学习记录：本阶段后端只回占位值，前端不得据此显示「已掌握」。 */
export interface LearningRecordDTO {
  id: string;
  knowledgeId: string;
  status: MasteryStatus;
  reviewedCount: number;
  lastReviewedAt: string | null;
}

