/**
 * M5.8.2 — 召唤师峡谷地图布局配置（独立于 React 组件）。
 *
 * 所有数值均为 ESTIMATED（见 M5.8.2/MAP_PARAMETER_REGISTRY.json），
 * 来源：MAP_SPATIAL_BLUEPRINT.json / MAP_TOPOLOGY_SPEC.md；
 * 不得把此处的估算值宣称为官方精确数据。
 *
 * 坐标约定：世界系 XZ 水平 / Y 向上；蓝图 (bx,bz) = 世界 + 512。
 * 单位：1 BU = 1 世界单位 = 1 m（GLB 不额外缩放）。
 */

export type Confidence = 'VERIFIED' | 'ESTIMATED' | 'UNKNOWN';
export type LaneId = 'top' | 'mid' | 'bot';
export type SideId = 'blue' | 'red';

export interface RiftPoint {
  x: number;
  z: number;
}

export interface RiftLane {
  id: LaneId;
  width: number;
  path: RiftPoint[];
  bridge: { x: number; z: number; deckY: number } | null;
  towersPerSide: number;
  confidence: Confidence;
}

export interface RiftJungle {
  id: string;
  side: SideId;
  half: 'top' | 'bot';
  center: RiftPoint;
  halfExtent: number;
  confidence: Confidence;
}

export interface RiftPit {
  id: 'dragon' | 'baron';
  center: RiftPoint;
  radius: number;
  floorY: number;
  river: 'lower' | 'upper';
  confidence: Confidence;
}

export interface RiftMapLayoutConfig {
  id: 'summoners-rift';
  versionAnchor: { ddragon: string; patch: string; mapVariant: 'BASE_MAP' };
  bounds: { minX: number; maxX: number; minZ: number; maxZ: number };
  /** 蓝图 → 世界换算：world = blueprint - blueprintHalf */
  blueprintHalf: number;
  /** 1 BU 对应的世界单位数（GLB 导出不额外缩放） */
  scale: number;
  bases: Record<SideId, { center: RiftPoint; radius: number; platformY: number }>;
  lanes: Record<LaneId, RiftLane>;
  river: {
    centerline: RiftPoint[];
    width: { upper: [number, number]; lower: [number, number] };
    waterY: number;
    bedY: number;
    confidence: Confidence;
  };
  jungles: RiftJungle[];
  pits: Record<'dragon' | 'baron', RiftPit>;
  heights: {
    roadY: number;
    bridgeDeckY: number;
    basePlatformY: number;
    wallTop: [number, number];
    minY: number;
    maxY: number;
  };
  structures: {
    turretsPerSide: 11;
    turretsPerLane: 3;
    towersAtBase: 2;
    inhibitorsPerSide: 3;
    nexusPerSide: 1;
  };
  assets: {
    /** 同源相对路径（放在 apps/web/public 下） */
    glbUrl: string;
    /** M5.8.2 地形白模（保留，可回退/对比） */
    legacyBlockoutGlbUrl?: string;
    /** M5.8.3 环境分布配置相对仓库路径（供文档/工具引用） */
    environmentConfigPath?: string;
    /** 期望包围盒：1024×1024 平面，高度约 50（-24..26） */
    expectedExtentXZ: number;
    expectedExtentYTolerance: number;
    /** 场景对象命名前缀：SR_{REGION}_{OBJECT}_{INDEX} */
    objectPrefix: 'SR_';
  };
}

const p = (x: number, z: number): RiftPoint => ({ x, z });

export const RIFT_MAP_LAYOUT: RiftMapLayoutConfig = {
  id: 'summoners-rift',
  versionAnchor: { ddragon: '16.24.1', patch: '26.24', mapVariant: 'BASE_MAP' },
  bounds: { minX: -512, maxX: 512, minZ: -512, maxZ: 512 },
  blueprintHalf: 512,
  scale: 1,
  bases: {
    blue: { center: p(-384, -384), radius: 90, platformY: 6 },
    red: { center: p(384, 384), radius: 90, platformY: 6 },
  },
  lanes: {
    top: {
      id: 'top',
      width: 44,
      path: [p(-384, -384), p(-384, 188), p(-292, 368), p(384, 384)],
      bridge: null,
      towersPerSide: 3,
      confidence: 'ESTIMATED',
    },
    mid: {
      id: 'mid',
      width: 48,
      path: [p(-384, -384), p(-192, -192), p(0, 0), p(192, 192), p(384, 384)],
      bridge: { x: 0, z: 0, deckY: 8 },
      towersPerSide: 3,
      confidence: 'ESTIMATED',
    },
    bot: {
      id: 'bot',
      width: 44,
      path: [p(-384, -384), p(188, -384), p(368, -292), p(384, 384)],
      bridge: null,
      towersPerSide: 3,
      confidence: 'ESTIMATED',
    },
  },
  river: {
    centerline: [p(-362, 388), p(-192, 188), p(0, 0), p(188, -192), p(388, -362)],
    width: { upper: [30, 50], lower: [50, 90] },
    waterY: -20,
    bedY: -24,
    confidence: 'ESTIMATED',
  },
  jungles: [
    { id: 'blue-top-jungle', side: 'blue', half: 'top', center: p(-312, 88), halfExtent: 110, confidence: 'ESTIMATED' },
    { id: 'blue-bot-jungle', side: 'blue', half: 'bot', center: p(88, -312), halfExtent: 110, confidence: 'ESTIMATED' },
    { id: 'red-top-jungle', side: 'red', half: 'top', center: p(-112, 338), halfExtent: 110, confidence: 'ESTIMATED' },
    { id: 'red-bot-jungle', side: 'red', half: 'bot', center: p(338, -112), halfExtent: 110, confidence: 'ESTIMATED' },
  ],
  pits: {
    dragon: { id: 'dragon', center: p(128, -132), radius: 48, floorY: -12, river: 'lower', confidence: 'ESTIMATED' },
    baron: { id: 'baron', center: p(-132, 128), radius: 48, floorY: -12, river: 'upper', confidence: 'ESTIMATED' },
  },
  heights: {
    roadY: 0,
    bridgeDeckY: 8,
    basePlatformY: 6,
    wallTop: [6, 12],
    minY: -24,
    maxY: 40,
  },
  structures: {
    turretsPerSide: 11,
    turretsPerLane: 3,
    towersAtBase: 2,
    inhibitorsPerSide: 3,
    nexusPerSide: 1,
  },
  assets: {
    glbUrl: '/assets/summoners-rift/summoners_rift_environment.glb',
    /** M5.8.2 地形白模（保留，可回退/对比；M5.8.3 环境版已取代其默认地位） */
    legacyBlockoutGlbUrl: '/assets/summoners-rift/summoners_rift_blockout.glb',
    /** M5.8.3 环境分布配置（森林/草丛/岩石/岩壁/墙体；由 Blender 构建脚本与前端共同读取） */
    environmentConfigPath: 'src/scene/rift/environment.config.json',
    expectedExtentXZ: 1024,
    expectedExtentYTolerance: 0.2,
    objectPrefix: 'SR_',
  },
};

/** 蓝图坐标 → 世界坐标（x,z）。 */
export function blueprintToWorld(bx: number, bz: number): RiftPoint {
  return p(bx - RIFT_MAP_LAYOUT.blueprintHalf, bz - RIFT_MAP_LAYOUT.blueprintHalf);
}

/** 蓝图坐标 → Blender 坐标（Z-up）。 */
export function blueprintToBlender(bx: number, bz: number, y: number): [number, number, number] {
  const w = blueprintToWorld(bx, bz);
  return [w.x, -w.z, y];
}
