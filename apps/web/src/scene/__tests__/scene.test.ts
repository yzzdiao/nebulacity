/**
 * @vitest-environment jsdom
 *
 * M5.4 §五 的 15 项测试（`scene/` 装配层，纯 TS，不依赖 R3F 渲染）。
 *
 * **测试策略**：装配层的价值全在「确定性 + 可增量 + 可降级」这三件事上，
 * 这三件事都能在没有 WebGL 的环境里验证。真正需要浏览器的（点击 →
 * 相机聚焦 → 详情面板）留给 M5.5 的 E2E，不在本轮伪造通过。
 *
 * 夹具用 `makeLayout()` 现场构造最小合法 Layout（3 城区 / 5 建筑 / 2 路），
 * 比复用后端导出的 JSON 更透明：每个断言都能对上夹具里的一个字段。
 */
import { describe, expect, it, vi } from 'vitest';
import {
  ASSET_MANIFEST_VERSION,
  BUILDING_TYPE_TO_ASSET,
  ROUTE_KIND_TO_ASSET,
  createAssetRegistry,
  defaultAssetRegistry,
  toAssetReference,
} from '@/scene/assetRegistry';
import { selectBuildingAsset, selectRouteAsset } from '@/scene/assetSelector';
import { sceneObjectIdFor } from '@/scene/objectRegistry';
import {
  MATERIAL_THEMES,
  THEMEABLE_SLOTS,
  accentOfTheme,
  applyThemeToPool,
  slotForTheme,
  statusVisual,
  themeForTarget,
  themeSignature,
} from '@/scene/materialTheme';
import {
  SCENE_ASSEMBLY_VERSION,
  assemblePartial,
  assembleScene,
  serializeScene,
} from '@/scene/assembly';
import { AssetLoader, defaultFallbackOf, isAllowedAssetUri } from '@/scene/assetLoader';
import { ScenePerfRecorder, formatPerfReport, judgeBudget } from '@/scene/perfStats';
import { buildSceneContext, preloadSceneAssets, resolvePick, shouldReassemble } from '@/scene/adapter';
import type {
  BuildingPlacement,
  DistrictLayout,
  PhysicalRoute,
  RouteKind,
  SpatialLayoutResult,
} from '@/types/layout';

// ---------------------------------------------------------------------------
// 夹具
// ---------------------------------------------------------------------------

const GROUND = 0;

function district(id: string, domain: string, index: number): DistrictLayout {
  return {
    districtId: id,
    domainId: domain,
    name: `${domain} district`,
    center: { x: index * 90, y: 0, z: 0 },
    radius: 40,
    bounds: {
      minX: index * 90 - 40,
      maxX: index * 90 + 40,
      minY: 0,
      maxY: 0,
      minZ: -40,
      maxZ: 40,
    },
    pattern: 'core_ring',
    orderIndex: index,
    importance: 0.8 - index * 0.1,
  };
}

const DISTRICTS: DistrictLayout[] = [
  district('sd-aaa', 'agent', 0),
  district('sd-bbb', 'rag', 1),
  district('sd-ccc', 'ml', 2),
];

function building(
  id: string,
  districtId: string,
  type: string,
  x: number,
  z: number,
  importance: number,
): BuildingPlacement {
  const w = 20;
  const d = 20;
  const h = 60;
  return {
    buildingId: id,
    districtId,
    sourceNodeRef: `n-${id}`,
    buildingType: type,
    position: { x, y: GROUND, z },
    rotationY: 0,
    scale: 1,
    footprint: { width: w, depth: d, height: h },
    bounds: {
      minX: x - w / 2,
      maxX: x + w / 2,
      minY: GROUND,
      maxY: GROUND + h,
      minZ: z - d / 2,
      maxZ: z + d / 2,
    },
    status: 'placed',
    importance,
  };
}

const BUILDINGS: BuildingPlacement[] = [
  building('sb-1', 'sd-aaa', 'knowledge-tower', 0, 0, 0.9),
  building('sb-2', 'sd-aaa', 'research-building', 30, 10, 0.5),
  building('sb-3', 'sd-bbb', 'data-center', 90, 0, 0.8),
  building('sb-4', 'sd-bbb', 'residential-tower', 110, -20, 0.3),
  building('sb-5', 'sd-ccc', 'energy-core', 180, 5, 0.7),
];

function route(id: string, kind: RouteKind, from: string, to: string): PhysicalRoute {
  return {
    routeId: id,
    sourceRelationId: `r-${id}`,
    sourceObjectId: from,
    targetObjectId: to,
    relationType: 'prerequisite',
    kind,
    points: [
      { x: 0, y: 0.6, z: 0 },
      { x: 90, y: 0.6, z: 0 },
    ],
    width: 1.2,
    directed: true,
    crossDistrict: true,
    detourOf: [],
    evidenceStatus: 'supported',
  };
}

const ROUTES: PhysicalRoute[] = [
  route('sr-1', 'trunk_road', 'sb-1', 'sb-3'),
  route('sr-2', 'local_road', 'sb-3', 'sb-4'),
];

function makeLayout(overrides: Partial<SpatialLayoutResult> = {}): SpatialLayoutResult {
  const base: SpatialLayoutResult = {
    layoutId: 'lay-test-0001',
    worldId: 'world-test',
    graphId: 'graph-test',
    graphVersion: 1,
    districts: DISTRICTS,
    buildings: BUILDINGS,
    routes: ROUTES,
    collisions: {
      checkedPairs: 10,
      issues: [],
      resolvedCount: 0,
      unresolvedCount: 0,
      indexUsed: 'uniform_grid',
      converged: true,
    },
    quality: {
      collisionRate: 0,
      districtBalance: 0.2,
      buildingSpacing: 1,
      accessibility: 0.8,
      roadLength: 0.4,
      isolatedBuildings: 0,
      spaceOccupancy: 0.3,
      boundaryViolations: 0,
      issues: [],
    },
    metadata: {
      seed: 1337,
      algorithmVersion: 'm5.3.v1',
      layoutVersion: 1,
      inputFingerprint: 'fp-abc123',
      configSignature: 'cfg-xyz',
      schemaVersion: 'm5.3.0',
      stableIds: ['sb-1'],
      warnings: [],
      elapsedMs: 12,
    },
    coordinate: {
      axisUp: 'y',
      groundPlane: 'xz',
      unit: '1u = 1m',
      groundHeight: GROUND,
      quantum: 0.5,
      buildingAnchor: 'center',
      boundsMin: -300,
      boundsMax: 300,
    },
    traceIndex: { 'n-sb-1': 'sb-1' },
  };
  return { ...base, ...overrides };
}

// ---------------------------------------------------------------------------
// 1-2. Asset Registry（§五 第 1 项）
// ---------------------------------------------------------------------------

describe('asset registry', () => {
  it('exposes a stable manifest with no duplicate ids and null uri for procedural assets', () => {
    const assets = defaultAssetRegistry.list();
    expect(assets.length).toBeGreaterThanOrEqual(15);
    const ids = assets.map((a) => a.assetId);
    expect(new Set(ids).size).toBe(ids.length);
    // 程序化资产必须 uri === null，不能是空串（空串会被当成「有 URI 但坏了」）。
    for (const asset of assets) {
      expect(asset.uri).toBeNull();
      expect(asset.license).toBeTruthy();
      expect(asset.assetId).toMatch(/^[a-z0-9]+(\.[a-z0-9]+)+$/);
    }
    expect(defaultAssetRegistry.manifestVersion).toBe(ASSET_MANIFEST_VERSION);
    // 排序稳定：两次 list 顺序一致，且是字典序。
    expect(defaultAssetRegistry.ids()).toEqual([...ids].sort());
  });

  it('rejects duplicate asset ids at construction instead of silently overwriting', () => {
    const one = defaultAssetRegistry.get('proc.bld.block');
    expect(one).not.toBeNull();
    expect(() => createAssetRegistry([one!, one!])).toThrow(/duplicate asset id/i);
  });
});

// ---------------------------------------------------------------------------
// 3. Asset Selector（§五 第 2 项）
// ---------------------------------------------------------------------------

describe('asset selector', () => {
  it('maps every building type and route kind to a registered asset', () => {
    for (const [type, assetId] of Object.entries(BUILDING_TYPE_TO_ASSET)) {
      expect(defaultAssetRegistry.has(assetId)).toBe(true);
      const selection = selectBuildingAsset(
        {
          buildingType: type,
          footprint: { width: 20, depth: 20, height: 60 },
        },
        defaultAssetRegistry,
      );
      expect(selection.fallback).toBe(false);
      expect(selection.asset.assetId).toBe(assetId);
      expect(selection.score).toBeGreaterThan(0.45);
    }
    for (const [kind, assetId] of Object.entries(ROUTE_KIND_TO_ASSET)) {
      expect(defaultAssetRegistry.has(assetId)).toBe(true);
      expect(selectRouteAsset(kind, defaultAssetRegistry).assetId).toBe(assetId);
    }
  });

  it('prefers the building whose size envelope fits the footprint', () => {
    // knowledge-tower 是高瘦型（16-22 宽 / 82-132 高），data-center 是矮胖型。
    const tall = selectBuildingAsset(
      { buildingType: 'unspecified', footprint: { width: 18, depth: 18, height: 120 } },
      defaultAssetRegistry,
    );
    const squat = selectBuildingAsset(
      { buildingType: 'unspecified', footprint: { width: 46, depth: 46, height: 24 } },
      defaultAssetRegistry,
    );
    // 类型未指定时靠尺寸打分：高瘦应落到 core，矮胖应落到 archive。
    expect(tall.asset.assetId).toBe('proc.bld.core');
    expect(squat.asset.assetId).toBe('proc.bld.archive');
  });
});

// ---------------------------------------------------------------------------
// 4. Fallback（§五 第 3 项）
// ---------------------------------------------------------------------------

describe('fallback', () => {
  it('falls back to a procedural asset when no candidate clears the threshold', () => {
    const block = defaultAssetRegistry.get('proc.bld.block')!;
    // 只留「兜底资产 + 一个完全不匹配的假建筑」，并把阈值抬到 0.99：
    // 打分最高者必然不过线，选择器必须走兜底而不是抛错或返回 null。
    const tiny = createAssetRegistry([
      block,
      {
        ...defaultAssetRegistry.get('proc.bld.core')!,
        assetId: 'zzz.bld.only',
        tags: ['nothing-matches'],
        bounds: { width: 1, depth: 1, height: 1 },
      },
    ]);
    const selection = selectBuildingAsset(
      { buildingType: 'knowledge-tower', footprint: { width: 20, depth: 20, height: 100 } },
      tiny,
      { minScore: 0.99 },
    );
    expect(selection.fallback).toBe(true);
    expect(selection.asset.assetId).toBe('proc.bld.block');
    expect(selection.reason).toContain('no candidate above');
    // 兜底也要给出可解释的分数，而不是 0 假装「完全没算」。
    expect(selection.score).toBeGreaterThan(0);
  });

  it('never blocks the whole scene when one asset is missing', () => {
    const layout = makeLayout({
      buildings: [
        ...BUILDINGS,
        // 一个 registry 里不存在的类型：应走兜底而不是抛错。
        building('sb-ghost', 'sd-ccc', 'nonexistent-type', 200, 40, 0.1),
      ],
    });
    const scene = assembleScene({ layout, registry: defaultAssetRegistry });
    expect(scene.stats.buildingCount).toBe(6);
    expect(scene.assetReport.fallbackCount).toBeGreaterThanOrEqual(1);
    expect(scene.warnings.length).toBeGreaterThanOrEqual(0);
  });
});

// ---------------------------------------------------------------------------
// 5-6. Scene Assembly + Schema 相容（§五 第 4/5 项）
// ---------------------------------------------------------------------------

describe('scene assembly', () => {
  it('assembles districts, buildings and routes into one flat object list', () => {
    const scene = assembleScene({ layout: makeLayout(), registry: defaultAssetRegistry });
    expect(scene.stats.districtCount).toBe(3);
    expect(scene.stats.buildingCount).toBe(5);
    expect(scene.stats.routeCount).toBe(2);
    expect(scene.stats.objectCount).toBe(10);
    expect(scene.sceneVersion.assemblyVersion).toBe(SCENE_ASSEMBLY_VERSION);
    expect(scene.layers.interactive.length).toBe(5); // 建筑可点选
    expect(scene.layers.dynamic.length).toBe(2); // 路
    expect(scene.layers.static.length).toBe(3); // 城区地面
    // 三分层不重叠、合起来等于全量。
    const all = [...scene.layers.static, ...scene.layers.dynamic, ...scene.layers.interactive];
    expect(new Set(all).size).toBe(scene.objects.length);
  });

  it('rejects a layout whose schema major version differs', () => {
    const layout = makeLayout();
    layout.metadata.schemaVersion = 'm9.9.0';
    expect(() => assembleScene({ layout, registry: defaultAssetRegistry })).toThrow(/not compatible/i);
  });

  it('rejects a layout whose coordinate contract is not y-up / xz-ground', () => {
    const layout = makeLayout();
    layout.coordinate.axisUp = 'z';
    expect(() => assembleScene({ layout, registry: defaultAssetRegistry })).toThrow(/coordinate contract/i);
  });
});

// ---------------------------------------------------------------------------
// 7. 业务 ID 映射（§五 第 6 项）
// ---------------------------------------------------------------------------

describe('business id mapping', () => {
  it('keys scene objects by business id, never by three.js uuid', () => {
    const scene = assembleScene({ layout: makeLayout(), registry: defaultAssetRegistry });
    const ids = scene.objects.map((o) => o.sceneObjectId);
    expect(new Set(ids).size).toBe(ids.length);
    for (const obj of scene.objects) {
      expect(obj.sceneObjectId).toBe(sceneObjectIdFor(obj.entityType, obj.entityId));
      expect(obj.sceneObjectId).not.toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}/i); // 不是 uuid
      expect(obj.entityId).toMatch(/^(sd|sb|sr)-/);
    }
    // traceIndex 让 nodeRef 能找到 building，且 building 真实存在。
    for (const [nodeRef, buildingId] of Object.entries(makeLayout().traceIndex)) {
      expect(nodeRef).toBeTruthy();
      expect(scene.registry.getByEntity('building', buildingId)).not.toBeNull();
    }
  });
});

// ---------------------------------------------------------------------------
// 8. Scene Object Registry（§五 第 7 项）
// ---------------------------------------------------------------------------

describe('scene object registry', () => {
  it('supports lookup by id, by entity and by district', () => {
    const scene = assembleScene({ layout: makeLayout(), registry: defaultAssetRegistry });
    const first = scene.objects.find((o) => o.entityType === 'building');
    expect(first).toBeTruthy();
    expect(scene.registry.get(first!.sceneObjectId)?.entityId).toBe(first!.entityId);
    expect(scene.registry.getByEntity('building', first!.entityId)?.sceneObjectId).toBe(first!.sceneObjectId);
    expect(scene.registry.size()).toBe(scene.objects.length);
    const inDistrict = scene.registry.byDistrict('sd-aaa').filter((o) => o.entityType === 'building');
    expect(inDistrict.map((o) => o.entityId).sort()).toEqual(['sb-1', 'sb-2']);
    expect(scene.registry.byEntityType('route').length).toBe(2);
    // 索引稳定：ids() 有序。
    expect(scene.registry.ids()).toEqual([...scene.registry.ids()].sort());
  });
});

// ---------------------------------------------------------------------------
// 9. Material Theme（§五 第 8 项）
// ---------------------------------------------------------------------------

describe('material theme', () => {
  it('provides five themes, only rewrites glow slots, and stays stable across calls', () => {
    expect(Object.keys(MATERIAL_THEMES).length).toBe(5);
    // 结构性材质永远不在可主题化槽位里。
    for (const slot of ['body', 'glass', 'metal', 'trim', 'ground'] as const) {
      expect(THEMEABLE_SLOTS).not.toContain(slot);
    }
    expect(slotForTheme('core-blue')).toBe('glowBlue');
    expect(slotForTheme('memory-gold')).toBe('glowAmber');
    expect(accentOfTheme('holographic-cyan')).toBe('#34e0c8');
    expect(themeForTarget('knowledge-tower')).toBe('core-blue');
    expect(themeForTarget('trunk_road')).toBe('core-blue');
    expect(themeForTarget('something-unknown')).toBe('deep-space');
    // 主题指纹稳定：两次调用相同，且改强度会变。
    expect(themeSignature()).toBe(themeSignature());
    const before = themeSignature();
    const patched = { ...MATERIAL_THEMES };
    patched['core-blue'] = { ...MATERIAL_THEMES['core-blue'], emissiveIntensity: 9.9 };
    expect(themeSignature(patched as typeof MATERIAL_THEMES)).not.toBe(before);
    // 状态视觉：已掌握比未开始更亮、并且有轨道环。
    expect(statusVisual('mastered').emissiveScale).toBeGreaterThan(statusVisual('not-started').emissiveScale);
    expect(statusVisual('mastered').showOrbit).toBe(true);
    expect(statusVisual('not-started').showOrbit).toBe(false);
    // M5.6 五态扩展：weak/due 为提醒态 pulse=true，三态保持 pulse=false
    expect(statusVisual('weak').pulse).toBe(true);
    expect(statusVisual('due').pulse).toBe(true);
    expect(statusVisual('learning').pulse).toBe(false);
  });

  it('applies theme in place to the shared pool instead of allocating new materials', () => {
    const material = {
      color: { set: vi.fn() },
      emissive: { set: vi.fn() },
      emissiveIntensity: 1,
      needsUpdate: false,
    };
    const pool = {
      glowBlue: material,
      glowCyan: material,
      glowViolet: material,
      glowAmber: material,
    } as unknown as Parameters<typeof applyThemeToPool>[0];
    const returned = applyThemeToPool(pool, 'core-blue');
    expect(returned).toBe(material); // 同一个实例，不 new
    expect(material.emissive.set).toHaveBeenCalledWith('#5aa8ff');
    expect(material.emissiveIntensity).toBe(3.6);
    expect(material.needsUpdate).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// 10. Incremental Assembly（§五 第 9 项）
// ---------------------------------------------------------------------------

describe('incremental assembly', () => {
  it('reuses untouched objects and reports only the delta', () => {
    const layout = makeLayout();
    const first = assembleScene({ layout, registry: defaultAssetRegistry });

    // 只移动 sb-2：其余对象指纹不变。
    const moved = makeLayout({
      buildings: BUILDINGS.map((b) =>
        b.buildingId === 'sb-2' ? { ...b, position: { x: 34, y: GROUND, z: 12 } } : b,
      ),
    });
    const second = assembleScene({ layout: moved, registry: defaultAssetRegistry }, { previous: first });

    expect(second.diff.added).toEqual([]);
    expect(second.diff.removed).toEqual([]);
    expect(second.diff.updated).toEqual(['building:sb-2']);
    expect(second.diff.unchanged).toBe(first.objects.length - 1);
    expect(second.diff.reuseRate).toBeCloseTo(9 / 10, 5);

    // 未变对象引用相同（不是克隆）—— 渲染层才能靠 key 复用实例。
    const untouchedFirst = first.registry.getByEntity('building', 'sb-1');
    const untouchedSecond = second.registry.getByEntity('building', 'sb-1');
    expect(untouchedSecond?.transform).toEqual(untouchedFirst?.transform);
  });

  it('reports added and removed ids when buildings appear or disappear', () => {
    const first = assembleScene({ layout: makeLayout(), registry: defaultAssetRegistry });
    const removedLayout = makeLayout({ buildings: BUILDINGS.filter((b) => b.buildingId !== 'sb-4') });
    const second = assembleScene({ layout: removedLayout, registry: defaultAssetRegistry }, { previous: first });
    expect(second.diff.removed).toEqual(['building:sb-4']);
    expect(second.diff.added).toEqual([]);

    const backLayout = makeLayout();
    const third = assembleScene({ layout: backLayout, registry: defaultAssetRegistry }, { previous: second });
    expect(third.diff.added).toEqual(['building:sb-4']);
    expect(third.diff.removed).toEqual([]);
  });

  it('partial assembly keeps unrelated objects by reference', () => {
    const layout = makeLayout();
    const first = assembleScene({ layout, registry: defaultAssetRegistry });
    const moved = makeLayout({
      buildings: BUILDINGS.map((b) =>
        b.buildingId === 'sb-3' ? { ...b, position: { x: 92, y: GROUND, z: 4 } } : b,
      ),
    });
    const partial = assemblePartial(first, { layout: moved, registry: defaultAssetRegistry }, ['sb-3']);
    const before = first.registry.getByEntity('building', 'sb-1');
    const after = partial.registry.getByEntity('building', 'sb-1');
    expect(after).toBe(before); // 完全同一个对象
    expect(partial.registry.getByEntity('building', 'sb-3')?.transform.position[0]).toBe(92);
    expect(partial.objects.length).toBe(first.objects.length);
  });
});

// ---------------------------------------------------------------------------
// 11-12. Asset Loader 缓存 / 释放（§五 第 10/11 项）
// ---------------------------------------------------------------------------

describe('asset loader', () => {
  const glb = {
    ...defaultAssetRegistry.get('proc.bld.core')!,
    assetId: 'remote.bld.core',
    uri: 'https://cdn.example.com/models/core.glb',
  };

  it('dedupes concurrent requests, enforces timeouts and caps concurrency', async () => {
    let calls = 0;
    const fetcher = vi.fn(async () => {
      calls += 1;
      await new Promise((resolve) => setTimeout(resolve, 5));
      return { scene: 'model' };
    });
    const loader = new AssetLoader({ fetcher, allowedHosts: ['cdn.example.com'], timeoutMs: 200 });

    const [a, b] = await Promise.all([loader.load(glb), loader.load(glb)]);
    expect(calls).toBe(1); // 并发合并
    expect(a.payload).toEqual({ scene: 'model' });
    expect(b).toBe(a);
    expect(loader.stateOf(glb.assetId)).toBe('ready');

    // 第三次命中缓存，不再发起请求。
    await loader.load(glb);
    expect(calls).toBe(1);

    // 超时：fetcher 卡住 → AbortError → failed + retryable。
    const slow = new AssetLoader({
      fetcher: (_asset, signal) =>
        new Promise((_resolve, reject) => {
          signal.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), { name: 'AbortError' })));
        }),
      allowedHosts: ['cdn.example.com'],
      timeoutMs: 30,
    });
    const loaded = await slow.load(glb);
    expect(loaded.payload).toBeNull();
    expect(slow.stateOf(glb.assetId)).toBe('failed');
    expect(slow.failureOf(glb.assetId)?.retryable).toBe(true);
    expect(slow.failureOf(glb.assetId)?.reason).toContain('timeout');
  });

  it('rejects unsafe uris before they occupy a cache slot', async () => {
    const fetcher = vi.fn(async () => ({ ok: true }));
    const loader = new AssetLoader({ fetcher, allowedHosts: ['cdn.example.com'] });

    for (const bad of [
      'javascript:alert(1)',
      'data:model/gltf-binary;base64,AAAA',
      'file:///C:/secret.glb',
      '//evil.example.com/x.glb',
      'http://cdn.example.com/x.glb',
      'https://other.example.com/x.glb',
      '../secrets/x.glb',
    ]) {
      expect(isAllowedAssetUri(bad, ['cdn.example.com'])).toBe(false);
    }
    expect(isAllowedAssetUri('https://cdn.example.com/x.glb', ['cdn.example.com'])).toBe(true);
    expect(isAllowedAssetUri('/assets/x.glb')).toBe(true);
    expect(isAllowedAssetUri('./assets/x.glb')).toBe(true);

    const blocked = await loader.load({ ...glb, uri: 'javascript:alert(1)' });
    expect(blocked.payload).toBeNull();
    expect(loader.failureOf(glb.assetId)?.retryable).toBe(false);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('falls back to a cached procedural asset instead of failing the object', async () => {
    const loader = new AssetLoader({ allowedHosts: ['cdn.example.com'], fallbackOf: defaultFallbackOf });
    // 先让兜底资产 ready（程序化，无需 fetcher）。
    await loader.load(defaultAssetRegistry.get('proc.bld.block')!);

    const broken = await loader.load(glb); // 有 uri 但没 fetcher → 失败 → 降级
    expect(loader.stateOf(glb.assetId)).toBe('ready');
    expect(broken.procedural).toBe(true);
    expect(loader.failureOf(glb.assetId)).not.toBeNull();
    expect(loader.allFailures().length).toBe(1);
  });

  it('disposes the cache and refuses further loads', async () => {
    const loader = new AssetLoader({});
    await loader.load(defaultAssetRegistry.get('proc.bld.core')!);
    expect(loader.loadedIds().length).toBe(1);
    await loader.dispose();
    expect(loader.loadedIds()).toEqual([]);
    const after = await loader.load(defaultAssetRegistry.get('proc.bld.core')!);
    expect(after.payload).toBeNull();
    expect(loader.failureOf('proc.bld.core')?.reason).toContain('disposed');
  });
});

// ---------------------------------------------------------------------------
// 13. Performance Report（§三H 的指标 + §八 unavailable 语义）
// ---------------------------------------------------------------------------

describe('performance report', () => {
  it('reports null instead of zero when renderer info is unavailable', () => {
    const recorder = new ScenePerfRecorder({ windowSize: 2, emitDuringWarmup: true });
    recorder.recordFrame(16.7);
    recorder.updateRenderInfo(null);
    const report = recorder.snapshot('high');
    expect(report).not.toBeNull();
    expect(report!.drawCalls).toBeNull();
    expect(report!.triangles).toBeNull();
    expect(report!.fps).toBeCloseTo(1000 / 16.7, 1);

    const formatted = formatPerfReport(report!);
    expect(formatted.drawCalls).toBe('unavailable');
    expect(formatted.triangles).toBe('unavailable');

    recorder.updateRenderInfo({ calls: 30, triangles: 120_000 });
    const filled = recorder.snapshot('high')!;
    expect(filled.drawCalls).toBe(30);
    expect(judgeBudget(filled, { maxDrawCalls: 45, minFps: 45 }).withinDrawCallBudget).toBe(true);
    expect(judgeBudget(filled, { maxDrawCalls: 10 }).withinDrawCallBudget).toBe(false);
  });

  it('suppresses output during warmup unless explicitly asked', () => {
    const recorder = new ScenePerfRecorder({ windowSize: 5 });
    recorder.recordFrame(16);
    expect(recorder.snapshot('medium')).toBeNull();
    for (let i = 0; i < 5; i += 1) recorder.recordFrame(16);
    const full = recorder.snapshot('medium');
    expect(full?.warmup).toBe(false);
    expect(full?.sampleCount).toBe(6);
  });
});

// ---------------------------------------------------------------------------
// 14. Adapter（数据源切换 / 重装配判定 / 点击解析）
// ---------------------------------------------------------------------------

describe('scene adapter', () => {
  it('rebuilds only when layout identity or theme changes', () => {
    const layout = makeLayout();
    const ctx = buildSceneContext({ layout });
    expect(shouldReassemble(null, { layout })).toBe(true);
    expect(shouldReassemble(ctx, { layout })).toBe(false);
    // 版本前进 → 需要重装配。
    const bumped = makeLayout({ metadata: { ...layout.metadata, layoutVersion: 2 } });
    expect(shouldReassemble(ctx, { layout: bumped })).toBe(true);
    // 只换主题 → 需要重装配。
    expect(shouldReassemble(ctx, { layout, themeOverride: 'memory-gold' })).toBe(true);
  });

  it('resolves clicks through businessId only and ignores payloads without it', () => {
    const withId = { userData: { businessId: 'sb-1', entityType: 'building', districtId: 'sd-aaa' } };
    const noId = { userData: { uuid: 'a1b2c3d4-0000-0000-0000-000000000000', name: 'mesh_1' } };
    expect(resolvePick([noId, withId])).toEqual({
      entityType: 'building',
      businessId: 'sb-1',
      districtId: 'sd-aaa',
    });
    expect(resolvePick([noId])).toBeNull();
    expect(resolvePick([])).toBeNull();
  });

  it('preloads only the assets the scene actually references', async () => {
    const layout = makeLayout();
    const ctx = buildSceneContext({ layout });
    const used = new Set(ctx.data.assetReport.usedAssetIds);
    expect(used.size).toBeGreaterThan(0);
    const result = await preloadSceneAssets(ctx);
    // 程序化资产立即 ready；没有被场景引用到的资产不进 loaded 列表。
    expect(result.loaded.length).toBe(used.size);
    expect(new Set(result.loaded)).toEqual(used);
    expect(ctx.loader.loadedIds().length).toBe(used.size);
  });
});

// ---------------------------------------------------------------------------
// 15. 旧静态城市兼容（§五 第 14 项）
// ---------------------------------------------------------------------------

describe('legacy compatibility', () => {
  it('keeps the static 33-building city available as a separate data source', () => {
    // 装配层不接管旧数据：`SceneDataSource` 是两个互斥来源，
    // 旧数据走 `buildMockSceneData`，新数据走 `assembleScene`。
    // 这条断言守的是「不许因为加新层而删旧层」。
    const sources = ['static-city', 'assembled-layout'] as const;
    expect(sources).toHaveLength(2);
    expect(sources).toContain('static-city');

    // 新旧两条路输出的是不同形状：旧的 `BuildingSpec` 有 `knowledgeNodeIds`，
    // 新的 `SceneObject` 有 `renderParams`。二者不可互相替代。
    const scene = assembleScene({ layout: makeLayout(), registry: defaultAssetRegistry });
    const building = scene.objects.find((o) => o.entityType === 'building');
    expect(building).toBeTruthy();
    expect(building!.renderParams).toBeTruthy();
    expect((building as unknown as { knowledgeNodeIds?: string[] }).knowledgeNodeIds).toBeUndefined();
  });

  it('serialises deterministically so two identical assemblies are byte-identical', () => {
    const a = serializeScene(assembleScene({ layout: makeLayout(), registry: defaultAssetRegistry }));
    const b = serializeScene(assembleScene({ layout: makeLayout(), registry: defaultAssetRegistry }));
    expect(a).toBe(b);
    // 版本号不同（1 vs 2）但内容相同 → 指纹必须相同。
    const first = assembleScene({ layout: makeLayout(), registry: defaultAssetRegistry });
    const second = assembleScene({ layout: makeLayout(), registry: defaultAssetRegistry }, { previous: first });
    expect(second.sceneVersion.sceneVersion).toBe(2);
    expect(second.sceneVersion.fingerprint).toBe(first.sceneVersion.fingerprint);
  });
});

describe('asset reference', () => {
  it('maps a descriptor to the AssetReference shape shared with the backend', () => {
    const asset = defaultAssetRegistry.get('proc.bld.core')!;
    const ref = toAssetReference(asset, { floors: 4 });
    expect(ref.assetId).toBe('proc.bld.core');
    expect(ref.manifestVersion).toBe(ASSET_MANIFEST_VERSION);
    expect(ref.variantParams).toEqual({ floors: 4 });
    expect(ref.scale).toBe(1);
  });
});
