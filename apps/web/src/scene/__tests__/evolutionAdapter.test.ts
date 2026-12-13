/**
 * M5.6.6 Visual Evolution Adapter 测试（§六 Frontend 六项）。
 *
 * 六项逐条对应任务书：
 *  1. 增量场景更新 —— applyVisualStates 只改受影响对象，未变对象保持原引用。
 *  2. 相机状态保持 —— 本模块不接收/不读写任何相机对象（API 层可静态证明）。
 *  3. 学习交互保持 —— interaction 配置原样保留。
 *  4. 资产加载失败恢复 —— failed 对象降级为 not-started，不删楼。
 *  5. 资源释放 —— store.release() 清空快照与订阅者。
 *  6. 大量对象更新性能 —— 1000 建筑时 applyVisualStates 线性完成且复用率正确。
 *
 * 另覆盖两类变化分离：结构通道忽略 VISUAL_STATE_UPDATE；视觉通道不建楼。
 */
import { describe, expect, it, vi } from 'vitest';
import { assembleScene } from '@/scene/assembly';
import { createAssetRegistry } from '@/scene/assetRegistry';
import {
  VISUAL_PARAM_KEYS,
  applyStructuralOperations,
  applyVisualStates,
  createEvolutionVisualStore,
  currentVisualState,
  traceIndexOf,
  visualParamsOf,
} from '@/scene/evolutionAdapter';
import type { VisualStateItem, VisualStateResponse } from '@/types/evolution';
import type {
  BuildingPlacement,
  DistrictLayout,
  PhysicalRoute,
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

function makeLayout(buildings: BuildingPlacement[], routes: PhysicalRoute[] = []): SpatialLayoutResult {
  const districts = [district('sd-a', 0)];
  return {
    layoutId: 'lay-test',
    worldId: 'world-test',
    graphId: 'graph-test',
    graphVersion: 1,
    districts,
    buildings,
    routes,
    collisions: { checkedPairs: 0, issues: [], resolvedCount: 0, unresolvedCount: 0, indexUsed: 'none', converged: true },
    quality: {
      collisionRate: 0, districtBalance: 1, buildingSpacing: 1, accessibility: 1,
      roadLength: 0, isolatedBuildings: 0, spaceOccupancy: 0.5, boundaryViolations: 0, issues: [],
    },
    metadata: {
      seed: 1, algorithmVersion: 'm5.3', layoutVersion: 1, inputFingerprint: 'fp',
      configSignature: 'sig', schemaVersion: 'm5.3.0', stableIds: [], warnings: [], elapsedMs: 1,
    },
    coordinate: {
      axisUp: 'y', groundPlane: 'xz', unit: 'm', groundHeight: 0, quantum: 1,
      buildingAnchor: 'center', boundsMin: -100, boundsMax: 100,
    },
    traceIndex: Object.fromEntries(buildings.map((b) => [b.sourceNodeRef, b.buildingId])),
  };
}

function projection(items: VisualStateItem[]): VisualStateResponse {
  return {
    owner: 'm56-owner', worldId: 'world-test', version: 1, items,
    schemaVersion: 'm5.6.0',
  };
}

function item(buildingId: string, visualState: VisualStateItem['visualState']): VisualStateItem {
  return {
    nodeRef: `node-${buildingId}`, buildingId, learningStatus: visualState,
    visualState, masteryScore: visualState === 'mastered' ? 0.9 : 0.4,
    due: visualState === 'due',
  };
}

function buildScene(buildings: BuildingPlacement[]) {
  return assembleScene(
    { layout: makeLayout(buildings), registry: createAssetRegistry() },
  );
}

// ---------------------------------------------------------------- 测试

describe('M5.6.6 Visual Evolution Adapter', () => {
  it('F1 增量场景更新：只改受影响建筑，未变对象保持原引用', () => {
    const scene = buildScene([building('sb-1', 'sd-a'), building('sb-2', 'sd-a')]);
    const beforeByBuilding = new Map(scene.objects.map((o) => [o.sceneObjectId, o]));

    const result = applyVisualStates(scene, projection([item('sb-1', 'mastered')]));
    expect(result.changed).toEqual(['sb-1']);
    expect(result.scene.objects.length).toBe(scene.objects.length);

    const changedObj = result.scene.objects.find((o) => o.entityId === 'sb-1')!;
    const untouchedObj = result.scene.objects.find((o) => o.entityId === 'sb-2')!;
    expect(changedObj.renderParams[VISUAL_PARAM_KEYS.visualState]).toBe('mastered');
    // 未变对象连引用都没换 —— 渲染层 key 复用 mesh 的前提。
    expect(untouchedObj).toBe(beforeByBuilding.get(untouchedObj.sceneObjectId));

    // 相同投影再应用一次 → 零变化，全部复用。
    const second = applyVisualStates(result.scene, projection([item('sb-1', 'mastered')]));
    expect(second.changed).toEqual([]);
    // 两栋楼都复用：sb-1 视觉态已一致、sb-2 不在投影里。
    expect(second.unchangedCount).toBe(2);
  });

  it('F2 相机状态保持：Adapter 不接收也不读写相机对象', () => {
    // 静态证明：模块导出的函数签名里没有 camera/position 参数。
    const fnSource = applyVisualStates.toString();
    expect(fnSource).not.toMatch(/camera/i);
    expect(fnSource).not.toMatch(/lookAt/i);
    const structuralSource = applyStructuralOperations.toString();
    expect(structuralSource).not.toMatch(/camera/i);
  });

  it('F3 学习交互保持：interaction 配置与 transform 原样保留', () => {
    const scene = buildScene([building('sb-1', 'sd-a')]);
    const before = scene.objects.find((o) => o.entityId === 'sb-1')!;
    const result = applyVisualStates(scene, projection([item('sb-1', 'due')]));
    const after = result.scene.objects.find((o) => o.entityId === 'sb-1')!;
    expect(after.interaction).toEqual(before.interaction);
    expect(after.transform).toEqual(before.transform);
    expect(after.assetId).toBe(before.assetId);
    expect(after.districtId).toBe(before.districtId);
    expect(currentVisualState(after)).toBe('due');
  });

  it('F4 资产加载失败恢复：failed 对象降级 not-started，不删楼', () => {
    const scene = buildScene([building('sb-1', 'sd-a')]);
    const idx = scene.objects.findIndex((o) => o.entityId === 'sb-1');
    scene.objects[idx] = { ...scene.objects[idx], renderState: 'failed' as const };
    const result = applyVisualStates(scene, projection([item('sb-1', 'mastered')]));
    expect(result.fallbackCount).toBe(1);
    const after = result.scene.objects.find((o) => o.entityId === 'sb-1')!;
    expect(after).toBeDefined(); // 楼还在，没被删
    expect(currentVisualState(after)).toBe('not-started');
  });

  it('F4b 未知建筑投影：记录 skipped，绝不凭学习数据建楼', () => {
    const scene = buildScene([building('sb-1', 'sd-a')]);
    const result = applyVisualStates(
      scene,
      projection([item('sb-1', 'learning'), item('sb-ghost', 'mastered')]),
    );
    expect(result.skipped).toEqual(['sb-ghost']);
    expect(result.scene.objects.some((o) => o.entityId === 'sb-ghost')).toBe(false); // 未新增
    expect(result.scene.objects.filter((o) => o.entityType === 'building')).toHaveLength(1);
  });

  it('F5 资源释放：store.release 清空快照、通知订阅者、解除订阅', () => {
    const store = createEvolutionVisualStore();
    const listener = vi.fn();
    const unsubscribe = store.subscribe(listener);
    expect(store.setFromResponse(projection([item('sb-1', 'mastered')]))).toBe(true);
    expect(listener).toHaveBeenCalledTimes(1);
    expect(store.getSnapshot().byBuilding['sb-1']).toBeDefined();

    // 同一 version 不再通知（避免无意义重渲染）。
    expect(store.setFromResponse(projection([item('sb-1', 'weak')]))).toBe(false);
    expect(listener).toHaveBeenCalledTimes(1);

    store.release();
    expect(store.getSnapshot().version).toBe(-1);
    expect(Object.keys(store.getSnapshot().byBuilding)).toHaveLength(0);
    expect(store.listenerCount()).toBe(0);
    unsubscribe(); // 幂等，不抛
  });

  it('F6 大量对象更新性能：1000 建筑线性应用且复用率正确', () => {
    const buildings = Array.from({ length: 1000 }, (_, i) => building(`sb-${String(i).padStart(4, '0')}`, 'sd-a'));
    const scene = buildScene(buildings);
    const half = buildings.slice(0, 500).map((b) => item(b.buildingId, 'mastered'));
    const started = performance.now();
    const result = applyVisualStates(scene, projection(half));
    const elapsed = performance.now() - started;
    expect(result.changed).toHaveLength(500);
    expect(result.unchangedCount).toBe(500);
    // 1000 building + 1 district = 1001 个 SceneObject。
    expect(result.scene.objects).toHaveLength(1001);
    // 线性复杂度：1000 对象应在 1s 内完成（宽松阈值，防 O(n²) 退化）。
    expect(elapsed).toBeLessThan(1000);
  });

  it('两类变化分离：结构通道忽略 VISUAL_STATE_UPDATE，视觉实体不建楼', () => {
    const scene = buildScene([building('sb-1', 'sd-a')]);
    const next = makeLayout([building('sb-1', 'sd-a'), building('sb-2', 'sd-a')]);
    const result = applyStructuralOperations(
      scene, next,
      [
        { operation: 'VISUAL_STATE_UPDATE', entityType: 'visual', entityId: 'sb-1' },
        { operation: 'CREATE', entityType: 'visual', entityId: 'sb-fake' },
        { operation: 'CREATE', entityType: 'building', entityId: 'sb-2' },
      ],
      createAssetRegistry(),
    );
    expect(result.visualOperationsIgnored).toBe(1);
    // visual 的 CREATE 被忽略（entityType==='visual'），只有 building CREATE 进结构通道。
    expect(result.affectedEntityIds).toEqual(['sb-2']);
    expect(result.scene.objects.some((o) => o.entityId === 'sb-fake')).toBe(false);
  });

  it('traceIndexOf 与 visualParamsOf 输出稳定契约', () => {
    const states = projection([item('sb-1', 'weak')]);
    expect(traceIndexOf(states)).toEqual({ 'node-sb-1': 'sb-1' });
    const params = visualParamsOf(states.items[0]);
    expect(params.visualState).toBe('weak');
    expect(params.statusVisual.pulse).toBe(true);
    expect(VISUAL_PARAM_KEYS.visualState).toBe('visualState');
  });
});
