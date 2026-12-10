/**
 * Module H 的 Canvas 内接线（M5.4 §三H）。
 *
 * **只做一件事**：每帧读 `gl.info.render` 与 `delta`，喂给
 * `ScenePerfRecorder`，窗口满后把报告通过 `onReport` 抛给 Canvas 外。
 *
 * **四条禁令**（§三H「禁止出现第二套性能控制器」）：
 *  1. 不读也不写 `gl.getPixelRatio()` / `gl.setPixelRatio()` —— DPR 只归 `PerfGovernor`。
 *  2. 不碰 `gl.shadowMap` —— 阴影开关也只归 `PerfGovernor`。
 *  3. 不碰 `<Canvas dpr>` prop —— 那是 `profile.dpr` 的入口。
 *  4. 不发请求、不 setState、不 import 任何 store。
 *
 * 因此本组件可以安全地和 `PerfGovernor` 并存：一个是**决策者**，一个是**观察者**。
 */
import { useEffect, useMemo, useRef } from 'react';
import { useFrame, useThree } from '@react-three/fiber';

import {
  ScenePerfRecorder,
  type ScenePerformanceReport,
} from '@/scene/perfStats';

export interface ScenePerfBridgeProps {
  /** 采样间隔（秒）。默认 1.0，与 PerfGovernor 同频，便于对照。 */
  intervalSeconds?: number;
  /** 已加载资产数（装配层给），用于报告。 */
  loadedAssets?: number;
  /** 可见对象数（装配层给）。 */
  visibleObjects?: number;
  /** 当前档位名（只用于报告标注，不由本组件决定）。 */
  tier: string;
  /** 窗口满后的报告回调。每秒最多一次。 */
  onReport?: (report: ScenePerformanceReport) => void;
}

/**
 * `PerfGovernor` 内部 `tier` 是 `QualityTier`，这里是字符串 —— 刻意不 import
 * `QualityTier` 以避免两个模块互相依赖。
 */
export function ScenePerfBridge({
  intervalSeconds = 1,
  loadedAssets = 0,
  visibleObjects = 0,
  tier,
  onReport,
}: ScenePerfBridgeProps) {
  const gl = useThree((state) => state.gl);
  // 记 60 帧窗口 ≈ 1 秒；`emitDuringWarmup` 关掉，前 60 帧不出报告。
  const recorder = useMemo(() => new ScenePerfRecorder({ windowSize: 60 }), []);
  const lastEmit = useRef(0);

  // 计数变化时同步（不进 useFrame，避免每帧写）。
  useEffect(() => {
    recorder.updateCounts({ loadedAssets, visibleObjects });
  }, [recorder, loadedAssets, visibleObjects]);

  useEffect(() => () => recorder.reset(), [recorder]);

  useFrame((state, delta) => {
    const deltaMs = delta * 1000;
    recorder.recordFrame(deltaMs, state.clock.elapsedTime * 1000);

    const now = state.clock.elapsedTime;
    if (now - lastEmit.current < intervalSeconds) return;
    lastEmit.current = now;

    const info = gl.info?.render;
    recorder.updateRenderInfo(
      info && typeof info.calls === 'number'
        ? { calls: info.calls, triangles: info.triangles }
        : null,
    );

    const report = recorder.snapshot(tier);
    if (report && onReport) onReport(report);
  });

  return null;
}
