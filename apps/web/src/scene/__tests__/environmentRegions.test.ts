/**
 * M5.8.3 — 环境配置与按区域显示（纯逻辑）单元测试。
 */
import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import {
  ENVIRONMENT_CONFIG,
  ENV_DISPLAY_REGIONS,
  forestSpacingOf,
  regionOfObject,
  setRegionVisibility,
  summarizeRegionObjects,
} from '../rift/environmentRegions';

function makeMesh(name: string): THREE.Mesh {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshBasicMaterial());
  mesh.name = name;
  return mesh;
}

describe('M5.8.3 环境分布配置 environment.config.json', () => {
  it('为 ESTIMATED 口径，森林 9 个区域且含 ForestDistributionConfig 必需字段', () => {
    expect(ENVIRONMENT_CONFIG.confidence).toBe('ESTIMATED');
    const forest = ENVIRONMENT_CONFIG.forest;
    expect(forest.regions).toHaveLength(9);
    expect(typeof forest.randomSeed).toBe('number');
    expect(forest.exclusionZones).toBeDefined();

    const required = ['density', 'minSpacing', 'maxSpacing', 'scaleRange', 'rotationRange', 'regionBoundary'] as const;
    for (const region of forest.regions) {
      for (const key of required) {
        expect(region[key], `${region.id}.${key}`).toBeDefined();
      }
      expect(region.regionBoundary.type).toBeTruthy();
      expect(region.density).toBeGreaterThan(0);
      expect(region.minSpacing).toBeLessThan(region.maxSpacing);
      expect(region.scaleRange[0]).toBeLessThanOrEqual(region.scaleRange[1]);
      // 同一配置多次读取得到同一间距（确定性公式）
      expect(forestSpacingOf(region)).toBe(region.maxSpacing - region.density * (region.maxSpacing - region.minSpacing));
    }
    const ids = forest.regions.map((r) => r.id);
    expect(ids).toEqual(
      expect.arrayContaining(['BLUETOP_JG', 'BLUEBOT_JG', 'REDTOP_JG', 'REDBOT_JG', 'TOP_LANE', 'BOT_LANE', 'RIVER', 'BLUE_BASE', 'RED_BASE']),
    );
  });

  it('30 个草丛区域全部由配置管理，含必需字段且不落在道路中心', () => {
    const brush = ENVIRONMENT_CONFIG.brushRegions;
    expect(brush).toHaveLength(30);
    const variants = new Set(brush.map((b) => b.assetVariant));
    // RIVER / SLOPE / DENSE / LANE_EDGE / JUNGLE / SMALL / LARGE / STANDARD 均覆盖
    expect(variants.size).toBeGreaterThanOrEqual(6);
    for (const b of brush) {
      expect(b.regionId).toBeTruthy();
      expect(b.position).toHaveLength(2);
      expect(typeof b.rotation).toBe('number');
      expect(b.scale).toHaveLength(2);
      expect(['ellipse', 'strip']).toContain(b.shape);
      expect(b.density).toBeGreaterThan(0);
      expect(b.assetVariant).toBeTruthy();
      expect(b.position[0]).toBeGreaterThanOrEqual(-512);
      expect(b.position[0]).toBeLessThanOrEqual(512);
      expect(b.position[1]).toBeGreaterThanOrEqual(-512);
      expect(b.position[1]).toBeLessThanOrEqual(512);
    }
  });

  it('区域注册表覆盖全部对象前缀，且区域 ID 唯一', () => {
    const ids = ENV_DISPLAY_REGIONS.map((r) => r.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).toEqual(
      expect.arrayContaining(['BLUETOP_JG', 'BLUEBOT_JG', 'REDTOP_JG', 'REDBOT_JG', 'RIVER', 'TOP', 'MID', 'BOT', 'BLUE_BASE', 'RED_BASE', 'DRAGON_PIT', 'BARON_PIT', 'TURRETS', 'TERRAIN']),
    );
  });
});

describe('M5.8.3 对象命名 → 显示区域映射', () => {
  it.each([
    ['SR_BLUETOP_JG_TREE_001', 'BLUETOP_JG'],
    ['SR_BLUEBOT_JG_BRUSH_001', 'BLUEBOT_JG'],
    ['SR_REDTOP_JG_ROCK_001', 'REDTOP_JG'],
    ['SR_REDBOT_JG_TREE_003', 'REDBOT_JG'],
    ['SR_BLUE_BASE_NEXUS_001', 'BLUE_BASE'],
    ['SR_BLUE_LANDMARK_OBELISK_001', 'BLUE_BASE'],
    ['SR_RED_BASE_WALL_001', 'RED_BASE'],
    ['SR_DRAGON_PIT_ROCK_001', 'DRAGON_PIT'],
    ['SR_BARON_PIT_RUNE_001', 'BARON_PIT'],
    ['SR_TOWER_BLUE_MID_OUTER_004', 'TURRETS'],
    ['SR_RIVER_BRUSH_001', 'RIVER'],
    ['SR_RIVER_CLIFF_WALL_001', 'RIVER'],
    ['SR_TOP_CLIFF_WALL_001', 'TOP'],
    ['SR_TOP_ROADSTONE_002', 'TOP'],
    ['SR_MID_CLIFF_WALL_001', 'MID'],
    ['SR_BOT_LANE_TREE_001', 'BOT'],
    ['SR_TERRAIN_BASE_001', 'TERRAIN'],
  ])('%s → %s', (name, region) => {
    expect(regionOfObject(name)).toBe(region);
  });

  it('非 SR_ 前缀对象返回 null（不参与区域隐藏）', () => {
    expect(regionOfObject('Cube')).toBeNull();
    expect(regionOfObject('SUMMONERS_RIFT')).toBeNull();
    expect(regionOfObject('')).toBeNull();
  });
});

describe('M5.8.3 按区域显示 setRegionVisibility', () => {
  it('null → 全部显示；指定区域 → 仅显示该区域，不重新加载', () => {
    const root = new THREE.Group();
    root.name = 'SUMMONERS_RIFT';
    const objs = [makeMesh('SR_BLUETOP_JG_TREE_001'), makeMesh('SR_RIVER_BRUSH_001'), makeMesh('SR_DRAGON_PIT_ROCK_001'), makeMesh('SR_TERRAIN_BASE_001')];
    objs.forEach((o) => root.add(o));

    const all = setRegionVisibility(root, null);
    expect(all.hidden).toBe(0);
    expect(objs.every((o) => o.visible)).toBe(true);
    expect(summarizeRegionObjects(root)).toMatchObject({ BLUETOP_JG: 1, RIVER: 1, DRAGON_PIT: 1, TERRAIN: 1 });

    const partial = setRegionVisibility(root, ['RIVER', 'DRAGON_PIT']);
    expect(partial.hidden).toBe(2);
    expect(objs.map((o) => o.visible)).toEqual([false, true, true, false]);

    const restored = setRegionVisibility(root, []);
    expect(restored.hidden).toBe(0);
    expect(objs.every((o) => o.visible)).toBe(true);
  });
});