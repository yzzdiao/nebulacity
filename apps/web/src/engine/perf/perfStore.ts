import type { PerfReport } from './PerfGovernor';

/**
 * perfStore —— 高频性能数据旁路（M2.1）
 *
 * 目的：PerfGovernor 每秒采样一次，若走 App 的 useState，整棵 React 树（含
 * SceneCanvas 与全部 HUD）每秒都会被重渲染。这里用模块级单例 + 原生
 * useSyncExternalStore 让只有 PerfHud 订阅者刷新，App 完全不参与高频更新。
 *
 * 不引入任何新状态库；React 18 内置 useSyncExternalStore 即可。
 */

const INITIAL: PerfReport = {
  tier: 'high',
  fps: 0,
  drawCalls: 0,
  triangles: 0,
  auto: true,
};

let current: PerfReport = INITIAL;
const listeners = new Set<() => void>();

/** 采样方（App 的 usePerfTierDecision 决策后）发布新快照 */
export function publishPerf(next: PerfReport): void {
  current = next;
  listeners.forEach((listener) => listener());
}

/** 订阅方（PerfHud）注册监听，返回取消订阅 */
export function subscribePerf(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** useSyncExternalStore 要求的稳定快照读取器 */
export function getPerfSnapshot(): PerfReport {
  return current;
}
