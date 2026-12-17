import { describe, expect, it } from 'vitest';
import {
  blueprintToWorld,
  blueprintToBlender,
  RIFT_MAP_LAYOUT,
} from '../rift/map-layout.config';
import { checkRiftScene, extentOf } from '../rift/riftSceneCheck';

describe('M5.8.2 地图布局配置（ESTIMATED 口径）', () => {
  it('蓝图→世界换算：蓝方基地 (128,128) → (-384,-384)', () => {
    expect(blueprintToWorld(128, 128)).toEqual({ x: -384, z: -384 });
  });

  it('蓝图→Blender：蓝方基地 (128,128,0) → (-384,384,0)', () => {
    expect(blueprintToBlender(128, 128, 0)).toEqual([-384, 384, 0]);
  });

  it('全部关键坐标为 ESTIMATED，且落在边界内', () => {
    const { bounds } = RIFT_MAP_LAYOUT;
    for (const base of Object.values(RIFT_MAP_LAYOUT.bases)) {
      expect(base.center.x).toBeGreaterThanOrEqual(bounds.minX);
      expect(base.center.x).toBeLessThanOrEqual(bounds.maxX);
      expect(base.center.z).toBeGreaterThanOrEqual(bounds.minZ);
      expect(base.center.z).toBeLessThanOrEqual(bounds.maxZ);
    }
    expect(RIFT_MAP_LAYOUT.lanes.mid.confidence).toBe('ESTIMATED');
    expect(RIFT_MAP_LAYOUT.river.confidence).toBe('ESTIMATED');
    expect(RIFT_MAP_LAYOUT.pits.dragon.confidence).toBe('ESTIMATED');
  });

  it('双基地对角镜像 + 河道对角 + 两坑分别在上下河道', () => {
    const b = RIFT_MAP_LAYOUT.bases.blue.center;
    const r = RIFT_MAP_LAYOUT.bases.red.center;
    expect(b.x).toBe(-r.x);
    expect(b.z).toBe(-r.z);
    // 龙坑在下半河道（东南侧），男爵坑在上半河道（西北侧）
    expect(RIFT_MAP_LAYOUT.pits.dragon.center.x - RIFT_MAP_LAYOUT.pits.dragon.center.z).toBeGreaterThan(0);
    expect(RIFT_MAP_LAYOUT.pits.baron.center.x - RIFT_MAP_LAYOUT.pits.baron.center.z).toBeLessThan(0);
  });

  it('GLB 为同源相对路径（符合 isAllowedAssetUri 放行规则）', () => {
    expect(RIFT_MAP_LAYOUT.assets.glbUrl.startsWith('/assets/')).toBe(true);
    expect(RIFT_MAP_LAYOUT.assets.glbUrl.endsWith('.glb')).toBe(true);
  });

  it('sceneCheck：正常场景判 ok', () => {
    const res = checkRiftScene({
      meshCount: 98,
      vertexCount: 11397,
      materialCount: 12,
      namedCount: 98,
      unprefixedObjectCount: 0,
      ...extentOf([-512, -512, -24], [512, 512, 26]),
    });
    expect(res.statuses).toEqual(['ok']);
    expect(res.scaleFix).toBeNull();
  });

  it('sceneCheck：空场景 / 比例异常 / 无材质分别可判', () => {
    expect(
      checkRiftScene({ meshCount: 0, vertexCount: 0, materialCount: 0, namedCount: 0, unprefixedObjectCount: 0, extentX: 0, extentY: 0, extentZ: 0 }).statuses,
    ).toContain('empty');
    const scaled = checkRiftScene({ meshCount: 1, vertexCount: 3, materialCount: 1, namedCount: 1, unprefixedObjectCount: 0, extentX: 10, extentY: 1, extentZ: 10 });
    expect(scaled.statuses).toContain('scale_anomaly');
    expect(scaled.scaleFix).toBeGreaterThan(1);
    expect(
      checkRiftScene({ meshCount: 1, vertexCount: 3, materialCount: 0, namedCount: 1, unprefixedObjectCount: 0, extentX: 1024, extentY: 50, extentZ: 1024 }).statuses,
    ).toContain('missing_materials');
  });
});
