/**
 * Server State Provider（M3.3 §5）。
 *
 * 三类状态严格分离：
 *  - UI State（focus/viewMode/activeNodeId…）仍在 App.tsx useState；
 *  - Three.js Runtime State（相机 ref / 帧循环 / perfStore）仍在 engine/**；
 *  - 本文件只持有 Server State：城市世界数据 + 建筑详情 + 加载/错误状态。
 *
 * 竞态防护：loadBuildingDetail 用递增 requestSeq + AbortController。
 * 快速切换建筑时旧请求即使后到也不会覆盖新结果（seq 校验）。
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import {
  getBuilding,
  getBuildingKnowledge,
  getCity,
  getWorld,
  invalidateApiCache,
} from '@/api';
import { describeError, isNotFound } from '@/api';
import { buildMockSceneData, buildSceneData, toKnowledgeNode, type SceneData } from '@/data/apiAdapter';
import type { BuildingSpec, KnowledgeNode } from '@/types/city';

export const CITY_ID = 'nebulacity';

export type LoadStatus = 'idle' | 'loading' | 'ready' | 'error';

export interface BuildingDetailState {
  status: LoadStatus;
  error: string | null;
  notFound: boolean;
  spec: BuildingSpec | null;
  knowledgeIds: string[];
  /** M3.3.1 P1-3：详情接口返回的真实关联节点，不依赖 world 缓存，避免缓存过期显示旧关联。 */
  knowledgeNodes: KnowledgeNode[];
}

const EMPTY_DETAIL: BuildingDetailState = {
  status: 'idle',
  error: null,
  notFound: false,
  spec: null,
  knowledgeIds: [],
  knowledgeNodes: [],
};

interface CityDataContextValue {
  scene: SceneData | null;
  status: LoadStatus;
  error: string | null;
  isMock: boolean;
  retry: () => void;
  detail: BuildingDetailState;
  loadBuildingDetail: (id: string) => void;
  clearDetail: () => void;
}

const CityDataContext = createContext<CityDataContextValue | null>(null);

/** 生产构建永远忽略 mock 开关，杜绝静默回退。 */
const USE_MOCK =
  import.meta.env.DEV && import.meta.env.VITE_USE_MOCK_DATA === 'true';

export function CityDataProvider({ children }: { children: ReactNode }) {
  const [scene, setScene] = useState<SceneData | null>(null);
  const [status, setStatus] = useState<LoadStatus>('idle');
  const [error, setError] = useState<string | null>(null);
  const [detail, setDetail] = useState<BuildingDetailState>(EMPTY_DETAIL);
  const [reloadToken, setReloadToken] = useState(0);

  // 首屏加载：city + world 并发；失败不卸载 Canvas（scene 保持 null → 空场景）。
  useEffect(() => {
    let cancelled = false;

    if (USE_MOCK) {
      setScene(buildMockSceneData());
      setStatus('ready');
      setError(null);
      return () => { cancelled = true; };
    }

    setStatus('loading');
    setError(null);
    Promise.all([getCity(CITY_ID), getWorld(CITY_ID)])
      .then(([city, world]) => {
        if (cancelled) return;
        setScene(buildSceneData(city, world));
        setStatus('ready');
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(describeError(err));
        setStatus('error');
      });

    return () => { cancelled = true; };
  }, [reloadToken]);

  const retry = useCallback(() => {
    invalidateApiCache();
    setReloadToken((n) => n + 1);
  }, []);

  // 建筑详情：seq 防竞态 + AbortController（与 client.ts 的调用方 signal 协作）。
  const detailSeq = useRef(0);
  const detailAbort = useRef<AbortController | null>(null);

  const loadBuildingDetail = useCallback((id: string) => {
    const seq = ++detailSeq.current;
    detailAbort.current?.abort();
    const controller = new AbortController();
    detailAbort.current = controller;

    setDetail({ ...EMPTY_DETAIL, status: 'loading' });

    Promise.all([
      getBuilding(id, { signal: controller.signal }),
      getBuildingKnowledge(id, { signal: controller.signal }),
    ])
      .then(([spec, nodes]) => {
        if (seq !== detailSeq.current) return; // 过期请求直接丢弃
        setDetail({
          status: 'ready',
          error: null,
          notFound: false,
          spec: {
            id: spec.id,
            kind: spec.kind,
            type: spec.type,
            name: spec.name,
            districtId: spec.districtId,
            position: spec.position,
            rotationY: spec.rotationY,
            footprint: spec.footprint,
            height: spec.height,
            variant: spec.variant,
            units: spec.units,
            description: spec.description,
            knowledgeNodeIds: spec.knowledgeNodeIds,
            masteryStatus: spec.masteryStatus,
          },
          knowledgeIds: nodes.map((n) => n.id),
          knowledgeNodes: nodes.map(toKnowledgeNode),
        });
      })
      .catch((err: unknown) => {
        if (seq !== detailSeq.current) return;
        if (controller.signal.aborted) return; // 主动取消不当成错误
        setDetail({
          ...EMPTY_DETAIL,
          status: 'error',
          error: describeError(err),
          notFound: isNotFound(err),
        });
      });
  }, []);

  const clearDetail = useCallback(() => {
    detailSeq.current += 1; // 让在途请求失效
    detailAbort.current?.abort();
    setDetail(EMPTY_DETAIL);
  }, []);

  useEffect(() => () => detailAbort.current?.abort(), []);

  const value = useMemo<CityDataContextValue>(
    () => ({ scene, status, error, isMock: USE_MOCK, retry, detail, loadBuildingDetail, clearDetail }),
    [scene, status, error, retry, detail, loadBuildingDetail, clearDetail],
  );

  return <CityDataContext.Provider value={value}>{children}</CityDataContext.Provider>;
}

export function useCityData(): CityDataContextValue {
  const ctx = useContext(CityDataContext);
  if (!ctx) throw new Error('useCityData 必须在 CityDataProvider 内部使用');
  return ctx;
}
