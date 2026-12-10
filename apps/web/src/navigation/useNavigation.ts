/**
 * M5.5 Module A —— 导航 hook。
 *
 * `useNavigation()` 订阅位置/历史/路线；`useCameraPhase()` 只订阅镜头相位。
 * 分开导出是为了让「镜头指示器」与「导航面板」互不牵连：前者每次飞行动画都会变，
 * 后者只在真正换位置时变。§三 A「避免高频 3D 动画引发整个 React 重渲染」的落点。
 */
import { useSyncExternalStore } from 'react';
import { getCamera, getNavigation, subscribeCamera, subscribeNavigation } from './navigationStore';
import type { CameraPhase, NavLocation, NavigationState } from './navigationState';

export function useNavigation(): NavigationState {
  return useSyncExternalStore(subscribeNavigation, getNavigation, getNavigation);
}

export function useCameraPhase(): CameraPhase {
  return useSyncExternalStore(subscribeCamera, () => getCamera().phase, () => getCamera().phase);
}

/** 当前位置。单独一个 hook 便于只关心位置的组件避免拿到整个 state。 */
export function useLocation(): NavLocation {
  return useSyncExternalStore(
    subscribeNavigation,
    () => getNavigation().location,
    () => getNavigation().location,
  );
}
