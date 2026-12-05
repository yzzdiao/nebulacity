/**
 * AGENT CITY —— 数据类型契约
 *
 * 原则：数据（BuildingSpec / KnowledgeNode）与渲染（engine/**）完全分离。
 * 渲染层不得内嵌建筑常量，所有实例信息由 data 层提供。
 * M2 增补：建筑业务元数据、知识节点、镜头命令、交互状态。
 */

export type DistrictId =
  | 'agent-architecture'
  | 'rag-research'
  | 'model-engineering'
  | 'python-backend';

/** 可复用建筑组件类型 —— 与 engine/city/buildings 下的组件一一对应 */
export type BuildingKind =
  | 'knowledge-tower'
  | 'research-building'
  | 'data-center'
  | 'residential-tower'
  | 'energy-core';

/** 学习状态：仅作数据展示，不代表已接入持久化学习系统 */
export type MasteryStatus = 'not-started' | 'learning' | 'mastered';

export type KnowledgeDifficulty = 'foundation' | 'intermediate' | 'advanced';

/** 知识节点：建筑内可查看的静态内容（演示数据，不含学习进度写入） */
export interface KnowledgeNode {
  id: string;
  title: string;
  category: string;
  districtId: DistrictId | 'core';
  summary: string;
  keyPoints: string[];
  difficulty: KnowledgeDifficulty;
}

/** 建筑实例：唯一 id + 类型 + 空间参数 + 业务元数据 */
export interface BuildingSpec {
  id: string;
  kind: BuildingKind;
  /** M2 交付字段：建筑类型展示名 */
  type: string;
  name: string;
  districtId: DistrictId | 'core';
  /** 平面坐标 (x, z)，单位 u（1u = 1m） */
  position: [number, number];
  rotationY: number;
  footprint: { width: number; depth: number };
  height: number;
  /** 同一组件的程序化变体种子，保证确定性差异 */
  variant: number;
  /** 该建筑的知识节点数（UI 展示用，渲染不依赖） */
  units: number;
  /** M2 交付字段：知识简介 */
  description: string;
  /** M2 交付字段：包含的知识节点 ID 列表 */
  knowledgeNodeIds: string[];
  /** M2 交付字段：学习状态（静态展示值） */
  masteryStatus: MasteryStatus;
}

export interface DistrictMeta {
  id: DistrictId;
  name: string;
  cnName: string;
  /** 分区中心（圆环四角） */
  center: [number, number];
  radius: number;
  accent: string;
  /** 该分区主组件倾向 */
  signature: BuildingKind;
  /** M2：城区介绍 */
  description: string;
}

export interface DistrictBundle {
  id: DistrictId;
  meta: DistrictMeta;
  buildings: BuildingSpec[];
}

export interface CityStats {
  buildingCount: number;
  districtCount: number;
  totalUnits: number;
}

export type ViewMode = 'city' | 'interior';

/** 场景聚焦状态：统一驱动镜头、选中效果、分区高亮与面板 */
export type SceneFocus =
  | { kind: 'city' }
  | { kind: 'district'; id: DistrictId }
  | { kind: 'building'; spec: BuildingSpec };

/** 建筑/城区在当前场景中的强调级别 */
export type Emphasis = 'none' | 'district' | 'selected';

/** 镜头命令：seq 保证连续点击时每次都是新命令，可中断当前动画 */
export interface CameraCommand {
  seq: number;
  position: [number, number, number];
  target: [number, number, number];
}
