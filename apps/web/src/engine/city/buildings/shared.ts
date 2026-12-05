import { useMemo } from 'react';
import { getGeometryPool } from '@/engine/geometries';
import { getMaterialPool, glowForAccent } from '@/engine/materials';
import type { BuildingSpec } from '@/types/city';
import { getRuntimeDistrict } from '@/data/runtimeDistricts';

/** 建筑组件统一 props：spec 驱动，材质/几何全部取自共享池 */
export interface BuildingProps {
  spec: BuildingSpec;
  accent: string;
}

export function accentOf(spec: BuildingSpec, fallback = '#34e0c8'): string {
  if (spec.districtId === 'core') return '#34e0c8';
  return getRuntimeDistrict(spec.districtId)?.accent ?? fallback;
}

/** 供组件内部统一取池 */
export function usePools() {
  return useMemo(() => ({ geo: getGeometryPool(), mat: getMaterialPool() }), []);
}

/** 局部 glow 材质：按选区色取池中材质，避免新建 */
export function useGlow(accent: string) {
  return useMemo(() => {
    const pool = getMaterialPool();
    return glowForAccent(pool, accent);
  }, [accent]);
}
