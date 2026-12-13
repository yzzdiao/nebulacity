/**
 * M5.6.6 Visual Evolution Adapter —— 后端演化结果 → 前端增量场景更新。
 *
 * **五条硬边界（M5.6 §三 G / §四 / §六 Frontend）**：
 *  1. 只用业务 ID（`sb-`/`sd-`/`sr-`）定位对象，**绝不用 Three.js UUID**；
 *     未变化对象保持原引用，渲染层靠 key 复用 mesh。
 *  2. **不重建整个 Canvas**：`applyVisualStates` 只替换受影响对象的 `renderParams`，
 *     返回一个新 `RenderSceneData`，但 unchanged 对象原样引用。
 *  3. **不碰相机**：本模块完全不读写相机状态（没有任何 camera 参数），
 *     相机由 `engine/camera/` 独立管理。
 *  4. **不影响学习交互**：保留每个对象的 `interaction` 配置原样；学习态只改
 *     `renderParams.visualState`，点击/选中/聚焦逻辑不变。
 *  5. **失败恢复与资源释放**：视觉投影引用未知建筑 → 跳过并记录 warning
 *     （绝不凭学习数据建楼）；资产加载失败的对象保留为 not-started 降级态；
 *     `releaseEvolutionState` 清空订阅者持有的快照引用，避免旧场景被闭包持有。
 *
 * **两类变化严格分离**：
 * - `applyVisualStates` —— 学习状态投影，只改表现，绝不改结构。
 * - `applyStructuralOperations` —— 知识驱动的结构操作（CREATE/UPDATE/DELETE/
 *   RELINK/REPOSITION），走 M5.4 `assemblePartial` 增量重装配。
 * VISUAL_STATE_UPDATE 永远不进结构通道。
 */
import type { AssemblyDiff, RenderSceneData } from './assembly';
import { assemblePartial, diffScene } from './assembly';
import type { AssetRegistry } from './assetRegistry';
import { defaultAssetRegistry } from './assetRegistry';
import type { SceneObject } from './objectRegistry';
import { createSceneObjectRegistry } from './objectRegistry';
import { statusVisual, type StatusVisual } from './materialTheme';
import type { VisualLearningState, VisualStateItem, VisualStateResponse } from '@/types/evolution';
import type { SpatialLayoutResult } from '@/types/layout';

/** renderParams 里由本模块写入的键。渲染组件读它决定发光/光环/脉冲。 */
export const VISUAL_PARAM_KEYS = {
  visualState: 'visualState',
  statusVisual: 'statusVisual',
  masteryScore: 'masteryScore',
  due: 'due',
  nodeRef: 'nodeRef',
} as const;

export interface EvolutionVisualParams {
  visualState: VisualLearningState;
  statusVisual: StatusVisual;
  masteryScore: number;
  due: boolean;
  nodeRef: string;
}

/** 视觉态变化应用结果：明确区分改变/跳过/保持，便于验收与 UI 提示。 */
export interface VisualApplyResult {
  scene: RenderSceneData;
  /** 视觉态真的变了、已更新 renderParams 的 buildingId 列表。 */
  changed: string[];
  /** 投影里引用了但场景里不存在的 buildingId（跳过，绝不建楼）。 */
  skipped: string[];
  /** 建筑中视觉态未变、原样复用的对象数（不含 district/route）。 */
  unchangedCount: number;
  /** 资产加载失败（`renderState==='failed'`）而被降级为 not-started 的对象。 */
  fallbackCount: number;
  diff: AssemblyDiff;
}

/** 把后端投影项转成可写进 renderParams 的视觉参数。 */
export function visualParamsOf(item: VisualStateItem): EvolutionVisualParams {
  const state = item.visualState as VisualLearningState;
  return {
    visualState: state,
    statusVisual: statusVisual(state),
    masteryScore: item.masteryScore,
    due: item.due,
    nodeRef: item.nodeRef,
  };
}

/** 从对象当前 renderParams 读出视觉态；没有就是 not-started。 */
export function currentVisualState(obj: SceneObject): VisualLearningState {
  const value = obj.renderParams[VISUAL_PARAM_KEYS.visualState];
  return isVisualState(value) ? value : 'not-started';
}

function isVisualState(value: unknown): value is VisualLearningState {
  return (
    value === 'not-started' || value === 'learning' || value === 'mastered' ||
    value === 'weak' || value === 'due'
  );
}

/**
 * 增量应用视觉态投影：只改表现，不改结构、不碰相机、不动交互配置。
 *
 * - 未变化对象**保持原引用**（`objects` 里放的是同一个对象），渲染层的
 *   React key = sceneObjectId 直接复用 mesh，不会重建 Canvas。
 * - 变化对象生成**新对象 + 新 renderParams**（不改原对象，避免共享引用污染）。
 * - `interaction` / `transform` / `assetId` / `districtId` 原样保留。
 * - 投影里的未知 buildingId 记入 `skipped`，绝不新增建筑。
 */
export function applyVisualStates(
  scene: RenderSceneData,
  response: VisualStateResponse,
): VisualApplyResult {
  const incoming = new Map<string, VisualStateItem>();
  for (const item of response.items) {
    if (!item.buildingId) continue;
    incoming.set(item.buildingId, item);
  }

  const changed: string[] = [];
  const skipped: string[] = [];
  let unchangedCount = 0;
  let fallbackCount = 0;

  const objects = scene.objects.map((obj) => {
    // 非建筑（district/route）不参与视觉投影，原样引用也不计入复用统计。
    if (obj.entityType !== 'building') return obj;
    if (!incoming.has(obj.entityId)) {
      unchangedCount += 1; // 建筑但不在投影里：原样复用
      return obj;
    }
    const item = incoming.get(obj.entityId)!;
    const params = visualParamsOf(item);

    // 资产加载失败 → 降级为 not-started 表现，但对象保留、不删除。
    const failed = obj.renderState === 'failed';
    const effective: EvolutionVisualParams = failed
      ? { ...params, visualState: 'not-started', statusVisual: statusVisual('not-started'), due: false }
      : params;
    if (failed) fallbackCount += 1;

    // 视觉态 + 关键读数都没变 → 原样复用（不制造新引用）。
    const same =
      currentVisualState(obj) === effective.visualState &&
      obj.renderParams[VISUAL_PARAM_KEYS.masteryScore] === effective.masteryScore &&
      Boolean(obj.renderParams[VISUAL_PARAM_KEYS.due]) === effective.due;
    if (same) {
      unchangedCount += 1;
      return obj;
    }

    changed.push(obj.entityId);
    return {
      ...obj,
      // interaction / transform / assetId / districtId 全部保留 —— 学习交互不受影响。
      renderParams: {
        ...obj.renderParams,
        [VISUAL_PARAM_KEYS.visualState]: effective.visualState,
        [VISUAL_PARAM_KEYS.statusVisual]: effective.statusVisual,
        [VISUAL_PARAM_KEYS.masteryScore]: effective.masteryScore,
        [VISUAL_PARAM_KEYS.due]: effective.due,
        [VISUAL_PARAM_KEYS.nodeRef]: effective.nodeRef,
      },
    } as SceneObject;
  });

  // 投影里引用了场景不存在的建筑：只记录，绝不新增（学习数据不能造楼）。
  const present = new Set(scene.objects.map((o) => o.entityId));
  for (const buildingId of incoming.keys()) {
    if (!present.has(buildingId)) skipped.push(buildingId);
  }
  skipped.sort();

  const next: RenderSceneData = {
    ...scene,
    objects,
    registry: createSceneObjectRegistry(objects),
    diff: diffScene(scene, objects),
  };
  return {
    scene: next,
    changed: changed.sort(),
    skipped,
    unchangedCount,
    fallbackCount,
    diff: next.diff,
  };
}

/**
 * 结构操作应用：只处理知识侧的结构变化（CREATE/UPDATE/DELETE/RELINK/REPOSITION）。
 * 走 M5.4 `assemblePartial` 增量重装配，未涉及实体原样复用。
 * VISUAL_STATE_UPDATE 由 `applyVisualStates` 处理，这里明确忽略并计数。
 *
 * 前置：调用方先用演化后的 `SpatialLayoutResult` 生成 `nextLayout`（后端执行后重取），
 * 本函数只负责把 new layout 按受影响实体增量灌进现有 scene。
 */
export interface StructuralApplyResult {
  scene: RenderSceneData;
  /** 真正产生结构变化的业务实体 ID（building/route/district，不含 visual）。 */
  affectedEntityIds: string[];
  /** 被忽略的 VISUAL_STATE_UPDATE 条数（应走视觉通道）。 */
  visualOperationsIgnored: number;
  diff: AssemblyDiff;
}

export function applyStructuralOperations(
  scene: RenderSceneData,
  nextLayout: SpatialLayoutResult,
  operations: Array<{ operation: string; entityType: string; entityId: string }>,
  registry: AssetRegistry = defaultAssetRegistry,
): StructuralApplyResult {
  const structuralKinds = new Set(['CREATE', 'UPDATE', 'DELETE', 'RELINK', 'REPOSITION']);
  const affected: string[] = [];
  let visualIgnored = 0;

  for (const op of operations) {
    if (op.operation === 'VISUAL_STATE_UPDATE') {
      visualIgnored += 1;
      continue; // 视觉态绝不进结构通道
    }
    if (!structuralKinds.has(op.operation)) continue;
    if (op.entityType === 'visual') continue; // visual 实体类型永不建楼
    if (op.entityId && !affected.includes(op.entityId)) affected.push(op.entityId);
  }

  if (affected.length === 0) {
    return {
      scene,
      affectedEntityIds: [],
      visualOperationsIgnored: visualIgnored,
      diff: scene.diff,
    };
  }

  const next = assemblePartial(scene, { layout: nextLayout, registry }, affected);
  return {
    scene: next,
    affectedEntityIds: affected.sort(),
    visualOperationsIgnored: visualIgnored,
    diff: next.diff,
  };
}

/**
 * 旁路外部 store（useSyncExternalStore 模式，零 React 依赖）。
 *
 * 视觉态更新走这个 store 而不是重新装配整个场景 —— 组件用
 * `useSyncExternalStore(store.subscribe, store.getSnapshot)` 只读订阅，
 * 不触发 Canvas 重建、不动相机、不打断正在进行的学习交互。
 */
export interface EvolutionVisualSnapshot {
  version: number;
  byBuilding: Record<string, EvolutionVisualParams>;
  byNode: Record<string, string>;
}

export interface EvolutionVisualStore {
  getSnapshot(): EvolutionVisualSnapshot;
  subscribe(listener: () => void): () => void;
  /** 用后端投影整体替换快照（同一 version 不会通知，避免无意义重渲染）。 */
  setFromResponse(response: VisualStateResponse): boolean;
  /** 释放订阅者持有的快照引用：清空 store 并通知，防止旧场景被闭包持有。 */
  release(): void;
  listenerCount(): number;
}

export function createEvolutionVisualStore(
  initial: EvolutionVisualSnapshot = { version: -1, byBuilding: {}, byNode: {} },
): EvolutionVisualStore {
  let snapshot = initial;
  const listeners = new Set<() => void>();

  return {
    getSnapshot: () => snapshot,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    setFromResponse(response) {
      if (response.version === snapshot.version) return false;
      const byBuilding: Record<string, EvolutionVisualParams> = {};
      const byNode: Record<string, string> = {};
      for (const item of response.items) {
        if (!item.buildingId) continue;
        byBuilding[item.buildingId] = visualParamsOf(item);
        byNode[item.nodeRef] = item.buildingId;
      }
      snapshot = { version: response.version, byBuilding, byNode };
      listeners.forEach((listener) => listener());
      return true;
    },
    release() {
      snapshot = { version: -1, byBuilding: {}, byNode: {} };
      listeners.forEach((listener) => listener());
      listeners.clear();
    },
    listenerCount: () => listeners.size,
  };
}

/** 从投影构造「nodeRef → buildingId」映射，供下一次 `POST /visual-state` 复用。 */
export function traceIndexOf(response: VisualStateResponse): Record<string, string> {
  const index: Record<string, string> = {};
  for (const item of response.items) {
    if (item.nodeRef && item.buildingId) index[item.nodeRef] = item.buildingId;
  }
  return index;
}
