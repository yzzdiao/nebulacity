/**
 * 运行时城区注册表（M3.3 §3）。
 *
 * 背景：focus.ts / RoadNetwork / CityProps / shared.ts 原来直接 import 静态
 * DISTRICTS 作为分区中心、半径、强调色。生产环境这些数据必须来自 API。
 * 本模块提供可写的运行时快照：Provider 加载 DB districts 后调用
 * setRuntimeDistricts() 覆盖；静态 DISTRICTS 只是 API 未到时的首帧兜底，
 * 保证几何/镜头在加载期间不空转。因为 seed 与静态数据同源，视觉零变化。
 */
import { useSyncExternalStore } from 'react';
import { DISTRICTS, DISTRICT_ORDER } from '@/data/cityData';
import type { DistrictId, DistrictMeta } from '@/types/city';

let runtime: Record<DistrictId, DistrictMeta> = { ...DISTRICTS };
let revision = 0;
const listeners = new Set<() => void>();

export function setRuntimeDistricts(metas: Partial<Record<DistrictId, DistrictMeta>>): void {
  let changed = false;
  for (const [id, meta] of Object.entries(metas)) {
    if (meta) {
      runtime[id as DistrictId] = meta;
      changed = true;
    }
  }
  if (changed) {
    revision += 1;
    listeners.forEach((fn) => fn());
  }
}

/** 让几何组件在 DB 数据到达后重建缓存（seed 同源时视觉零变化）。 */
export function useRuntimeDistrictRevision(): number {
  return useSyncExternalStore(
    (fn) => { listeners.add(fn); return () => { listeners.delete(fn); }; },
    () => revision,
    () => 0,
  );
}

export function getRuntimeDistrict(id: DistrictId): DistrictMeta {
  return runtime[id];
}

export function getRuntimeDistricts(): Record<DistrictId, DistrictMeta> {
  return runtime;
}

export function getDistrictOrder(): DistrictId[] {
  return DISTRICT_ORDER;
}

/** UI 用：建筑所属分区标签（core 固定文案，其余取运行时 cnName/name）。 */
export function districtLabelFor(id: DistrictId | 'core'): string {
  if (id === 'core') return 'AI Core · 中央核心';
  const meta = runtime[id];
  return meta ? `${meta.cnName} · ${meta.name}` : id;
}

/** UI 用：分区强调色（core 固定青色，其余取运行时 accent）。 */
export function accentOfDistrict(id: DistrictId | 'core'): string {
  if (id === 'core') return '#34e0c8';
  return runtime[id]?.accent ?? '#34e0c8';
}
