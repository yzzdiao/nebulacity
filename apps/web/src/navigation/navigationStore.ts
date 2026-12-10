/**
 * M5.5 Module A —— 导航 store（React 之外的旁路订阅）。
 *
 * **为什么不用 Context**：§三 A 要求「避免高频 3D 动画引发整个 React 重渲染」。
 * 导航命令每次点击都会推镜头相位，如果放 Context，整棵 App 树都会因为一次
 * `camera.phase: moving` 重渲染，3D 场景的 memo 也就跟着白做。
 *
 * 这里用 `useSyncExternalStore` 的标准形态：
 * - 状态存模块级单例；
 * - `subscribe` / `getSnapshot` 稳定引用；
 * - **两个独立订阅通道**：`subscribe`（位置与历史）与 `subscribeCamera`（镜头相位）。
 *   指示器只订阅后者，所以镜头每帧变化不会让导航面板重算。
 *
 * 与 `perfStore`（M2）同一套模式，不引入状态库。
 */
import {
  INITIAL_NAVIGATION,
  navigationReducer,
  type CameraState,
  type NavigationAction,
  type NavigationState,
} from './navigationState';

type Listener = () => void;

let state: NavigationState = INITIAL_NAVIGATION;
const listeners = new Set<Listener>();
const cameraListeners = new Set<Listener>();

/** 上一次广播出去的镜头对象。用于判断「这次变化是否只动镜头」。 */
let lastCamera: CameraState = state.camera;

function emit(): void {
  for (const listener of listeners) listener();
}

function emitCamera(): void {
  for (const listener of cameraListeners) listener();
}

/** 派发一个导航动作。同步执行，返回后的 `getNavigation()` 已是新状态。 */
export function dispatchNavigation(action: NavigationAction): void {
  const previous = state;
  const next = navigationReducer(previous, action);
  if (next === previous) return;

  const cameraChanged = next.camera !== previous.camera;
  // 只有位置 / 历史 / 路线真的变了才惊动导航面板；纯镜头相位变化不广播。
  const structuralChanged =
    next.location !== previous.location ||
    next.history !== previous.history ||
    next.route !== previous.route ||
    next.routeIndex !== previous.routeIndex;

  state = next;

  if (cameraChanged) {
    lastCamera = next.camera;
    emitCamera();
  }
  if (structuralChanged) emit();
}

export function getNavigation(): NavigationState {
  return state;
}

export function getCamera(): CameraState {
  return lastCamera;
}

export function subscribeNavigation(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function subscribeCamera(listener: Listener): () => void {
  cameraListeners.add(listener);
  return () => {
    cameraListeners.delete(listener);
  };
}

/** 测试用：把 store 恢复到初始态并清空订阅者。 */
export function resetNavigation(): void {
  state = INITIAL_NAVIGATION;
  lastCamera = state.camera;
  listeners.clear();
  cameraListeners.clear();
}
