/**
 * M5.4 第二批测试：LOD / 资源释放 / 旧版兼容 / 主题切换增量 / 桥接层（§五 补足到 15 类）。
 *
 * 与 `scene.test.ts` 的分工：那边测装配核心（资产选择/装配/增量/加载器/性能报告），
 * 这边测**本轮新加的接线层**——LOD 判定、`buildingSpec` 桥接、`focusPoint`、
 * 以及「旧静态城市数据源不被装配层影响」这条回归。
 */
import { describe, expect, it } from 'vitest';
import * as THREE from 'three';

import { resolveLod, lodHistogram, visibleWithin, lodOf } from '@/scene/lod';
import { defaultAssetRegistry } from '@/scene/assetRegistry';
import { sceneObjectToBuildingSpec, accentOfSceneObject } from '@/engine/scene/buildingSpec';
import { focusPoint, CITY_OVERVIEW_POSITION } from '@/engine/camera/focus';
import { MATERIAL_THEMES, themeSignature } from '@/scene/materialTheme';
import type { MaterialThemeId, ThemePalette } from '@/scene/materialTheme';
import { assembleScene, diffScene } from '@/scene/assembly';
import { createSceneObjectRegistry } from '@/scene/objectRegistry';
import type { SceneObject } from '@/scene/objectRegistry';
import type {
  BuildingPlacement,
  DistrictLayout,
  SpatialLayoutResult,
} from '@/types/layout';

// ---------------------------------------------------------------- 夹具

function district(id: string, index: number): DistrictLayout {
  return {
    districtId: id,
    domainId: `dom-${index}`,
    name: `District ${index}`,
    center: { x: index * 60, y: 0, z: 0 },
    radius: 50,
    bounds: { minX: index * 60 - 50, maxX: index * 60 + 50, minY: 0, maxY: 80, minZ: -50, maxZ: 50 },
    pattern: 'ring',
    orderIndex: index,
    importance: 1 - index * 0.1,
  };
}

function building(id: string, districtId: string, type = 'knowledge-tower'): BuildingPlacement {
  return {
    buildingId: id,
    districtId,
    sourceNodeRef: `node-${id}`,
    buildingType: type,
    position: { x: 0, y: 0, z: 0 },
    rotationY: 0,
    scale: 1,
    footprint: { width: 20, depth: 20, height: 60 },
    bounds: { minX: -10, maxX: 10, minY: 0, maxY: 60, minZ: -10, maxZ: 10 },
    status: 'placed',
    importance: 0.8,
  };
}

function makeLayout(): SpatialLayoutResult {
  const districts = [district('sd-a', 0), district('sd-b', 1)];
  const buildings = [building('sb-1', 'sd-a'), building('sb-2', 'sd-b', 'data-center')];
  return {
    layoutId: 'lay-aaaaaaaaaaaa',
    worldId: 'w-1',
    graphId: 'g-1',
    graphVersion: 1,
    districts,
    buildings,
    routes: [],
    collisions: {
      checkedPairs: 1,
      issues: [],
      resolvedCount: 0,
      unresolvedCount: 0,
      indexUsed: 'uniform_grid',
      converged: true,
    },
    quality: {
      collisionRate: 0,
      districtBalance: 0.5,
      buildingSpacing: 1,
      accessibility: 1,
      roadLength: 0,
      isolatedBuildings: 0,
      spaceOccupancy: 0.1,
      boundaryViolations: 0,
      issues: [],
    },
    metadata: {
      seed: 42,
      algorithmVersion: 'm5.3.v1',
      layoutVersion: 1,
      inputFingerprint: 'fp-1',
      configSignature: 'cfg-1',
      schemaVersion: 'm5.3.0',
      stableIds: ['sb-1', 'sb-2'],
      warnings: [],
      elapsedMs: 12,
    },
    coordinate: {
      axisUp: 'y',
      groundPlane: 'xz',
      unit: '1u = 1m',
      groundHeight: 0,
      quantum: 0.5,
      buildingAnchor: 'center',
      boundsMin: -300,
      boundsMax: 300,
    },
    traceIndex: { 'node-sb-1': 'sb-1', 'node-sb-2': 'sb-2' },
  };
}

function sceneObject(overrides: Partial<SceneObject> = {}): SceneObject {
  return {
    sceneObjectId: 'building:sb-1',
    entityType: 'building',
    entityId: 'sb-1',
    assetId: 'proc.bld.core',
    transform: { position: [12, 0, -7], rotationY: 0.4, scale: 1 },
    interaction: {
      selectable: true,
      hoverHighlight: true,
      clickAction: 'select-building',
      raycastable: true,
    },
    visible: true,
    renderState: 'ready',
    districtId: 'sd-a',
    renderParams: {
      buildingType: 'knowledge-tower',
      sourceNodeRef: 'node-sb-1',
      height: 74,
      width: 22,
      depth: 18,
      accent: '#48f2d8',
      units: 3,
    },
    ...overrides,
  };
}

// ---------------------------------------------------------------- 测试

describe('lod', () => {
  it('returns the highest level for flat assets and never culls on bad distance', () => {
    const flat = resolveLod(null, 500);
    expect(flat.level).toBe('high');
    expect(flat.bucket).toBe(-1);
    expect(flat.culled).toBe(false);

    // NaN / 负数按 0 处理：异常距离不等于对象该消失。
    expect(resolveLod(null, Number.NaN).level).toBe('high');
    expect(resolveLod(null, -12).level).toBe('high');
  });

  it('steps down through buckets and keeps the lowest level past the last threshold', () => {
    const cfg = { levels: { high: 4, medium: 2, low: 1 }, distances: [100, 300, 800] };

    expect(resolveLod(cfg, 50)).toMatchObject({ level: 'high', detail: 4, bucket: 0 });
    expect(resolveLod(cfg, 150)).toMatchObject({ level: 'medium', detail: 2, bucket: 1 });
    expect(resolveLod(cfg, 500)).toMatchObject({ level: 'low', detail: 1, bucket: 2 });
    // 超远：仍是 low，不返回 culled（剔除交给 frustum culling）。
    expect(resolveLod(cfg, 5000)).toMatchObject({ level: 'low', culled: false, bucket: 3 });

    expect(lodHistogram([resolveLod(cfg, 50), resolveLod(cfg, 150), resolveLod(cfg, 500)])).toEqual({
      high: 1,
      medium: 1,
      low: 1,
    });
  });

  it('filters invisible and out-of-range candidates without touching visible ones', () => {
    const kept = visibleWithin(
      [
        { position: [0, 0, 0], radius: 5, visible: true },
        { position: [2000, 0, 0], radius: 5, visible: true },
        { position: [0, 0, 0], radius: 5, visible: false },
      ],
      [0, 0, 0],
      400,
    );
    expect(kept).toHaveLength(1);
    expect(kept[0].visible).toBe(true);
  });

  it('exposes flat lod on every procedural asset (no second geometry pipeline)', () => {
    for (const assetId of defaultAssetRegistry.ids()) {
      const asset = defaultAssetRegistry.get(assetId);
      expect(asset).toBeDefined();
      const lod = lodOf(asset!);
      // 程序化资产声明了 LOD 但 distances 为空 → resolveLod 永远返回 high。
      expect(lod?.distances ?? []).toHaveLength(0);
      expect(resolveLod(lod, 9999).detail).toBe(1);
    }
  });
});

describe('building spec bridge', () => {
  it('converts a scene object into a legacy BuildingSpec without inventing knowledge nodes', () => {
    const spec = sceneObjectToBuildingSpec(sceneObject());

    expect(spec.id).toBe('sb-1');
    expect(spec.kind).toBe('knowledge-tower');
    // XZ → M2 的 (x, z) 二元组；y 轴不丢给组件（组件自己从地面起）。
    expect(spec.position).toEqual([12, -7]);
    expect(spec.footprint).toEqual({ width: 22, depth: 18 });
    expect(spec.height).toBe(74);
    // 没传 knownNodeRefs → 不声称关联任何知识点。
    expect(spec.knowledgeNodeIds).toEqual([]);
    expect(spec.description).toBe('');
  });

  it('only lists a knowledge node when the caller vouches for it', () => {
    const spec = sceneObjectToBuildingSpec(sceneObject(), {
      knownNodeRefs: new Set(['node-sb-1']),
      nameOf: (ref) => `NODE ${ref}`,
      masteryStatus: 'learning',
    });
    expect(spec.knowledgeNodeIds).toEqual(['node-sb-1']);
    expect(spec.name).toBe('NODE node-sb-1');
    expect(spec.masteryStatus).toBe('learning');
  });

  it('derives a stable variant so the same node always looks the same', () => {
    const a = sceneObjectToBuildingSpec(sceneObject());
    const b = sceneObjectToBuildingSpec(sceneObject());
    const c = sceneObjectToBuildingSpec(
      sceneObject({
        entityId: 'sb-2',
        renderParams: { ...sceneObject().renderParams, sourceNodeRef: 'node-sb-2' },
      }),
    );
    expect(a.variant).toBe(b.variant);
    expect(a.variant).not.toBe(c.variant);
    expect(Number.isInteger(a.variant)).toBe(true);
  });

  it('reads the accent from render params and falls back for empty values', () => {
    expect(accentOfSceneObject(sceneObject())).toBe('#48f2d8');
    expect(accentOfSceneObject(sceneObject({ renderParams: { accent: '' } }))).toBe('#34e0c8');
  });
});

describe('focus point', () => {
  it('aims at the given world center with the same distance rules as focusDistrict', () => {
    const from = new THREE.Vector3(...CITY_OVERVIEW_POSITION);
    const cmd = focusPoint(7, [120, -80], from);

    expect(cmd.seq).toBe(7);
    expect(cmd.target).toEqual([120, 70, -80]);
    // 相机在目标同侧、等高 240，且水平距离等于 240（沿 from 的方向退开）。
    expect(cmd.position[1]).toBe(240);
    const dx = cmd.position[0] - 120;
    const dz = cmd.position[2] - (-80);
    expect(Math.hypot(dx, dz)).toBeCloseTo(240, 4);
  });
});

describe('theme switching', () => {
  it('changes the theme signature when the palette changes but stays stable otherwise', () => {
    // `themeSignature` 接受整体主题表；单套主题用只含它的表做签名。
    const sigOf = (id: MaterialThemeId) =>
      themeSignature({ [id]: MATERIAL_THEMES[id] } as unknown as Record<MaterialThemeId, ThemePalette>);

    const a = sigOf('core-blue');
    const b = sigOf('core-blue');
    const c = sigOf('neon-purple');
    expect(a).toBe(b);
    expect(a).not.toBe(c);
    // 每套主题单独做签名时两两不同 —— 主题版块才能当版本指纹的一部分。
    const all = new Set((Object.keys(MATERIAL_THEMES) as MaterialThemeId[]).map(sigOf));
    expect(all.size).toBe(5);
  });

  it('reassembles with a new theme signature but keeps the same layout identity', () => {
    const layout = makeLayout();
    const base = assembleScene({ layout, registry: defaultAssetRegistry });
    const themed = assembleScene({
      layout,
      registry: defaultAssetRegistry,
      themeOverride: 'memory-gold',
    });

    expect(themed.sceneVersion.themeSignature).not.toBe(base.sceneVersion.themeSignature);
    // 布局身份不变：主题只改渲染参数，不该动 layoutId / fingerprint。
    expect(themed.sceneVersion.layoutId).toBe(base.sceneVersion.layoutId);
    expect(themed.sceneVersion.blueprintFingerprint).toBe(base.sceneVersion.blueprintFingerprint);
    // 对象数不变，且被 diff 认成「更新」而不是「删了重建」。
    expect(themed.objects).toHaveLength(base.objects.length);
    const diff = diffScene(base, themed.objects);
    expect(diff.removed).toHaveLength(0);
    expect(diff.added).toHaveLength(0);
    expect(diff.updated.length).toBeGreaterThan(0);
  });
});

describe('legacy city compatibility', () => {
  it('leaves the static city data model untouched when assembly runs', () => {
    const layout = makeLayout();
    const scene = assembleScene({ layout, registry: defaultAssetRegistry });
    const registry = createSceneObjectRegistry(scene.objects);

    // 装配层只产出自己的 ID 空间；M2 的 BuildingSpec.id（`b-xxx`）不受影响。
    for (const id of registry.ids()) {
      // 三类实体各有前缀，且都不使用 three.js 的 uuid。
      expect(/^(building|district|route):/.test(id)).toBe(true);
      expect(id).not.toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-/);
    }
    expect(registry.byEntityType('building').map((o) => o.entityId).sort()).toEqual(['sb-1', 'sb-2']);
    // 每个建筑对象都能反向桥接回 M2 结构，且不抛错。
    for (const obj of scene.objects.filter((o) => o.entityType === 'building')) {
      const spec = sceneObjectToBuildingSpec(obj);
      expect(spec.id).toBe(obj.entityId);
      expect(spec.position).toHaveLength(2);
    }
  });
});
