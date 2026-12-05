import type {
  BuildingKind,
  BuildingSpec,
  CityStats,
  DistrictBundle,
  DistrictId,
  DistrictMeta,
  MasteryStatus,
} from '@/types/city';
import { hashString, mulberry32, range } from './rng';
import { nodePoolFor } from './knowledge';

/**
 * 分区元数据
 * 尺度约定（u = 1m）：中央塔 ≈ 260u，分区制高 ≈ 150u，配楼 40–100u。
 * 平台半径 300u，四区中心距原点 ≈ 150u，保证建筑群填满画面且不互相穿插。
 */
export const DISTRICTS: Record<DistrictId, DistrictMeta> = {
  'agent-architecture': {
    id: 'agent-architecture',
    name: 'Agent Architecture District',
    cnName: '智能体架构区',
    center: [-152, -138],
    radius: 78,
    accent: '#34e0c8',
    signature: 'knowledge-tower',
    description: '研究 Agent 的循环、工具协议、上下文与记忆分层：把模型从一次性问答变成可持续工作的系统。',
  },
  'rag-research': {
    id: 'rag-research',
    name: 'RAG Research District',
    cnName: '检索增强研究区',
    center: [152, -138],
    radius: 78,
    accent: '#8f6bff',
    signature: 'research-building',
    description: '围绕切分、向量化、混合检索与重排，构造可溯源的企业知识问答链路。',
  },
  'model-engineering': {
    id: 'model-engineering',
    name: 'Model Engineering District',
    cnName: '模型工程区',
    center: [152, 138],
    radius: 78,
    accent: '#4f9dff',
    signature: 'data-center',
    description: '从注意力机制到推理优化，理解模型内部原理并把它稳定接入产品。',
  },
  'python-backend': {
    id: 'python-backend',
    name: 'Python & Backend District',
    cnName: 'Python 与后端区',
    center: [-152, 138],
    radius: 78,
    accent: '#ffb84d',
    signature: 'residential-tower',
    description: '以 FastAPI 与 PostgreSQL 为骨架，支撑异步任务、流式输出与可靠的数据访问。',
  },
};

export const DISTRICT_ORDER: DistrictId[] = [
  'agent-architecture',
  'rag-research',
  'model-engineering',
  'python-backend',
];

const DISTRICT_MIX: Record<DistrictId, BuildingKind[]> = {
  'agent-architecture': [
    'knowledge-tower',
    'knowledge-tower',
    'knowledge-tower',
    'residential-tower',
    'data-center',
    'energy-core',
  ],
  'rag-research': [
    'research-building',
    'research-building',
    'research-building',
    'knowledge-tower',
    'data-center',
    'energy-core',
  ],
  'model-engineering': [
    'data-center',
    'data-center',
    'data-center',
    'research-building',
    'residential-tower',
    'energy-core',
  ],
  'python-backend': [
    'residential-tower',
    'residential-tower',
    'residential-tower',
    'knowledge-tower',
    'data-center',
    'energy-core',
  ],
};

const KIND_LABEL: Record<BuildingKind, string> = {
  'knowledge-tower': 'KnowledgeTower',
  'research-building': 'ResearchBuilding',
  'data-center': 'DataCenter',
  'residential-tower': 'ResidentialTower',
  'energy-core': 'EnergyCore',
};

/** M2：建筑类型展示名（中文） */
const KIND_TYPE: Record<BuildingKind, string> = {
  'knowledge-tower': '知识塔',
  'research-building': '研究设施',
  'data-center': '数据中心',
  'residential-tower': '居住塔',
  'energy-core': '能源核心',
};

/** M2：按类型生成的知识简介模板 */
function descriptionFor(kind: BuildingKind, cnName: string): string {
  switch (kind) {
    case 'knowledge-tower':
      return `${cnName}的主塔，把抽象知识锚定在城市坐标上。塔身每一层对应一个知识层级，进入后可查看该建筑收录的知识点。`;
    case 'research-building':
      return `${cnName}的研究设施，用于承载检索、评测与实验类知识。内部装置按主题组织知识交互点。`;
    case 'data-center':
      return `${cnName}的数据枢纽，存放结构化 facts 与可检索文档。进入后可逐点查看该领域的核心概念。`;
    case 'residential-tower':
      return `${cnName}的常驻单元，象征需要持续巩固的基础能力。内部空间展示该建筑的知识点清单。`;
    case 'energy-core':
      return `${cnName}的能源节点，为整个城区提供能量。 condense 了本区最关键的一组概念。`;
  }
}

/** 各组件基础体量：明显的高差与占地差 */
const KIND_SIZE: Record<BuildingKind, { w: [number, number]; d: [number, number]; h: [number, number] }> = {
  'knowledge-tower': { w: [16, 22], d: [16, 22], h: [82, 132] },
  'research-building': { w: [30, 44], d: [22, 32], h: [28, 46] },
  'data-center': { w: [34, 48], d: [34, 48], h: [18, 30] },
  'residential-tower': { w: [14, 20], d: [14, 20], h: [44, 76] },
  'energy-core': { w: [20, 27], d: [20, 27], h: [22, 34] },
};

const MASTERY_CYCLE: MasteryStatus[] = ['mastered', 'learning', 'not-started'];

/** 单区 8 栋：1 主楼居中 + 7 环绕（确定性排布，两次黄金角步进） */
function buildDistrict(districtId: DistrictId, seedBase: number): DistrictBundle {
  const meta = DISTRICTS[districtId];
  const rng = mulberry32(seedBase + hashString(districtId));
  const mix = DISTRICT_MIX[districtId];
  const pool = nodePoolFor(districtId);
  const buildings: BuildingSpec[] = [];

  const slots = 8;
  for (let i = 0; i < slots; i += 1) {
    const isHero = i === 0;
    const kind: BuildingKind = isHero ? meta.signature : mix[(i + 1) % mix.length];
    const size = KIND_SIZE[kind];

    const angle = isHero ? 0 : ((i - 1) / (slots - 1)) * Math.PI * 2 + 0.36;
    const dist = isHero ? 0 : range(rng, meta.radius * 0.56, meta.radius * 1.02);

    const width = Math.round(range(rng, size.w[0], size.w[1]));
    const depth = Math.round(range(rng, size.d[0], size.d[1]));
    const height = Math.round(range(rng, size.h[0], size.h[1]) * (isHero ? 1.34 : 1));
    const unitCount = Math.round(range(rng, 3, 6));
    const offset = Math.floor(rng() * pool.length);
    const knowledgeNodeIds = Array.from({ length: unitCount }, (_, k) => pool[(offset + k) % pool.length].id);
    const variant = Math.floor(rng() * 1000);

    buildings.push({
      id: `${districtId}-${String(i).padStart(2, '0')}`,
      kind,
      type: KIND_TYPE[kind],
      name: `${KIND_LABEL[kind]} ${String(i + 1).padStart(2, '0')}`,
      districtId,
      position: [
        Math.round((meta.center[0] + Math.cos(angle) * dist) * 2) / 2,
        Math.round((meta.center[1] + Math.sin(angle) * dist) * 2) / 2,
      ],
      rotationY: Math.round(((isHero ? 0 : angle) + Math.PI / 2) * 1000) / 1000,
      footprint: { width, depth },
      height,
      variant,
      units: unitCount,
      description: descriptionFor(kind, meta.cnName),
      knowledgeNodeIds,
      masteryStatus: MASTERY_CYCLE[(i + variant) % MASTERY_CYCLE.length],
    });
  }

  return { id: districtId, meta, buildings };
}

export const CITY_DISTRICTS: DistrictBundle[] = DISTRICT_ORDER.map((id, index) =>
  buildDistrict(id, 1337 + index * 977),
);

const corePool = nodePoolFor('core');
export const CORE_TOWER: BuildingSpec = {
  id: 'core-ai-tower',
  kind: 'knowledge-tower',
  type: '中央核心塔',
  name: 'AI Core Tower',
  districtId: 'core',
  position: [0, 0],
  rotationY: 0,
  footprint: { width: 46, depth: 46 },
  height: 236,
  variant: 7,
  units: 8,
  description: '城市唯一制高点，汇总 AI 工程全景、知识宫殿、评估驱动开发与系统可观测性等顶层概念。',
  knowledgeNodeIds: corePool.map((n) => n.id),
  masteryStatus: 'learning',
};

export const ALL_BUILDINGS: BuildingSpec[] = [
  CORE_TOWER,
  ...CITY_DISTRICTS.flatMap((d) => d.buildings),
];

export const CITY_STATS: CityStats = {
  buildingCount: ALL_BUILDINGS.length,
  districtCount: CITY_DISTRICTS.length,
  totalUnits: ALL_BUILDINGS.reduce((sum, b) => sum + b.units, 0),
};

export function findBuilding(id: string): BuildingSpec | undefined {
  return ALL_BUILDINGS.find((b) => b.id === id);
}

export function districtLabelFor(spec: BuildingSpec): string {
  if (spec.districtId === 'core') return 'AI Core · 中央核心';
  return `${DISTRICTS[spec.districtId].cnName} · ${DISTRICTS[spec.districtId].name}`;
}

/** UI 用：建筑所属分区的强调色 */
export function accentOfDistrict(id: DistrictId | 'core'): string {
  if (id === 'core') return '#34e0c8';
  return DISTRICTS[id].accent;
}
