import * as THREE from 'three';
import type { BuildingSpec, CameraCommand, DistrictId } from '@/types/city';
import { getRuntimeDistrict } from '@/data/runtimeDistricts';

export const CITY_OVERVIEW_POSITION: [number, number, number] = [430, 305, 470];
export const CITY_OVERVIEW_TARGET: [number, number, number] = [0, 62, 0];

/** 沿着「目标 → 当前相机」方向退到指定距离，保证聚焦视角一致且与相机当前方位无关 */
function focusPosition(
  target: THREE.Vector3,
  distance: number,
  height: number,
  from: THREE.Vector3,
): [number, number, number] {
  const dir = new THREE.Vector3().subVectors(from, target);
  dir.y = 0;
  if (dir.lengthSq() < 1e-6) dir.set(1, 0, 1);
  dir.normalize().multiplyScalar(distance);
  return [target.x + dir.x, height, target.z + dir.z];
}

export function makeCommand(
  seq: number,
  position: [number, number, number],
  target: [number, number, number],
): CameraCommand {
  return { seq, position, target };
}

export function focusBuilding(
  seq: number,
  spec: BuildingSpec,
  from: THREE.Vector3,
): CameraCommand {
  const target = new THREE.Vector3(spec.position[0], spec.height * 0.42, spec.position[1]);
  // 城市模式 OrbitControls minDistance=110：聚焦距离必须大于它，否则镜头被 clamp、瞄准点漂移
  const distance = Math.max(130, spec.height * 1.6);
  return makeCommand(seq, focusPosition(target, distance, target.y + distance * 0.42, from), [target.x, target.y, target.z]);
}

export function focusDistrict(
  seq: number,
  districtId: DistrictId,
  from: THREE.Vector3,
): CameraCommand {
  const meta = getRuntimeDistrict(districtId);
  const target = new THREE.Vector3(meta.center[0], 70, meta.center[1]);
  const distance = 240;
  return makeCommand(seq, focusPosition(target, distance, 240, from), [target.x, target.y, target.z]);
}

export function focusCity(seq: number): CameraCommand {
  return makeCommand(seq, CITY_OVERVIEW_POSITION, CITY_OVERVIEW_TARGET);
}

// 室内相机：退到环形栅格柱（半径28）之外，核心装置完整可见且不被前景柱遮挡
export const INTERIOR_POSITION: [number, number, number] = [0, 15, 52];
export const INTERIOR_TARGET: [number, number, number] = [0, 5.5, 0];

export function focusInterior(seq: number): CameraCommand {
  return makeCommand(seq, INTERIOR_POSITION, INTERIOR_TARGET);
}
