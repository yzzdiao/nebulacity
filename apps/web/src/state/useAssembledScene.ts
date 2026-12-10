/**
 * 装配场景的 React 侧状态（M5.4 §三F / §三I）。
 *
 * **职责边界**：本 Hook 只做「取 layout → 装配 → 缓存 → 按需增量刷新」，
 * 不渲染任何东西。渲染在 `engine/scene/AssembledCity.tsx`。
 *
 * **三条设计取舍**：
 * 1. `buildSceneContext` 是同步纯函数，放在 `useMemo` 里 —— 不引 useEffect，
 *    否则首帧会先画空城再跳变。
 * 2. 主题切换只重算装配（`assembleScene` 是纯计算，千级对象在毫秒量级），
 *    不重新请求 layout。所以 `themeOverride` 不进 layout 请求依赖。
 * 3. 装配失败（版本不相容 / 坐标契约不对）**不阻塞旧静态城市**：
 *    `status='error'` 时调用方回退到 `static-city`，而不是让 Canvas 黑屏。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { getLayout } from '@/api';
import { buildSceneContext, shouldReassemble, type SceneAssemblyContext } from '@/scene/adapter';
import { hasUsableCoordinateContract, isCompatibleLayout } from '@/types/layout';
import type { MaterialThemeId } from '@/scene/materialTheme';
import type { SpatialLayoutResult } from '@/types/layout';

export type AssembledSceneStatus = 'idle' | 'loading' | 'ready' | 'error';

export interface UseAssembledSceneOptions {
  /** 布局 slug（`lay-xxxxxxxxxxxx`）；为 null 时不请求。 */
  layoutId: string | null;
  /** 主题覆盖；`undefined` = 按建筑类型自动推导。 */
  theme?: MaterialThemeId;
  /** 关闭后不发请求（旧静态城市模式）。 */
  enabled?: boolean;
}

export interface UseAssembledSceneResult {
  status: AssembledSceneStatus;
  context: SceneAssemblyContext | null;
  /** 装配/加载失败原因（人类可读）。 */
  error: string | null;
  /** 后端校验报告里的错误数（0 = 干净）。装配不因它失败，只做提示。 */
  validationIssues: number;
  reload: () => void;
}

/** 装配前置检查：版本相容 + 坐标契约。不过就明确拒绝，不猜。 */
function checkLayout(layout: SpatialLayoutResult): string | null {
  if (!isCompatibleLayout(layout)) {
    return `布局 schema ${layout.metadata?.schemaVersion ?? 'unknown'} 与本前端 ${'m5.3.0'} 主版本不兼容`;
  }
  if (!hasUsableCoordinateContract(layout.coordinate)) {
    return `坐标契约不支持：axisUp=${layout.coordinate.axisUp} groundPlane=${layout.coordinate.groundPlane}`;
  }
  return null;
}

export function useAssembledScene(options: UseAssembledSceneOptions): UseAssembledSceneResult {
  const { layoutId, theme, enabled = true } = options;

  const [status, setStatus] = useState<AssembledSceneStatus>('idle');
  const [layout, setLayout] = useState<SpatialLayoutResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [validationIssues, setValidationIssues] = useState(0);
  const [nonce, setNonce] = useState(0);

  /** 上一版装配结果：传给 `assembleScene` 做 diff（§三I 增量）。 */
  const previousRef = useRef<SceneAssemblyContext | null>(null);
  /** 竞态防护：慢请求回来时如果 layoutId 已变，直接丢弃。 */
  const seqRef = useRef(0);

  const reload = useCallback(() => setNonce((v) => v + 1), []);

  useEffect(() => {
    if (!enabled || !layoutId) {
      setStatus('idle');
      setLayout(null);
      setError(null);
      return;
    }

    seqRef.current += 1;
    const seq = seqRef.current;
    const controller = new AbortController();
    setStatus('loading');
    setError(null);

    getLayout(layoutId, { signal: controller.signal })
      .then((detail) => {
        if (seq !== seqRef.current) return;
        const problem = checkLayout(detail.layout);
        if (problem) {
          setStatus('error');
          setError(problem);
          setLayout(null);
          return;
        }
        setValidationIssues(detail.validation.errors.length);
        /**
         * M5.3 交接硬约束：对外 `layoutId` 是 **store slug**（`lay-xxxxxxxxxxxx`），
         * 不是 `layout.layoutId`（几何哈希）。装配层的 Scene Version 要能被
         * 「用哪个布局查回来」对上，所以这里把几何哈希换成 slug 再交给装配。
         */
        setLayout({ ...detail.layout, layoutId: detail.summary.layoutId });
        setStatus('ready');
      })
      .catch((err: unknown) => {
        if (seq !== seqRef.current) return;
        // abort 不是错误：只是这次请求被新请求取代。
        if (err instanceof Error && err.message.includes('abort')) return;
        setStatus('error');
        setError(err instanceof Error ? err.message : '布局加载失败');
        setLayout(null);
      });

    return () => controller.abort();
  }, [enabled, layoutId, nonce]);

  /**
   * 装配。`shouldReassemble` 挡住无意义的重复装配；
   * 主题变化时它返回 true（`themeOverride` 参与比较），所以换主题会重装配 —— 这是要的。
   */
  const context = useMemo(() => {
    if (!layout) return null;
    const previous = previousRef.current;
    if (!shouldReassemble(previous, { layout, themeOverride: theme })) {
      return previous;
    }
    const next = buildSceneContext({
      layout,
      themeOverride: theme,
      previous: previous?.data,
    });
    previousRef.current = next;
    return next;
  }, [layout, theme]);

  return { status, context, error, validationIssues, reload };
}
