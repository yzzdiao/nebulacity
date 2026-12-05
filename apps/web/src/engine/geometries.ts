import * as THREE from 'three';

/**
 * 共享几何池 —— 全部基于「单位几何 + 缩放」策略。
 * 一栋楼 = 若干单位 box/cylinder 的缩放组合，因此 60 栋楼只占一套几何内存。
 */
export interface GeometryPool {
  box: THREE.BoxGeometry;
  cylinder: THREE.CylinderGeometry;
  cylinderLow: THREE.CylinderGeometry;
  cone: THREE.ConeGeometry;
  torus: THREE.TorusGeometry;
  sphere: THREE.SphereGeometry;
  plane: THREE.PlaneGeometry;
  ring: THREE.RingGeometry;
  dispose(): void;
}

let pool: GeometryPool | null = null;

export function getGeometryPool(): GeometryPool {
  if (pool) return pool;
  const box = new THREE.BoxGeometry(1, 1, 1);
  const cylinder = new THREE.CylinderGeometry(0.5, 0.5, 1, 24);
  const cylinderLow = new THREE.CylinderGeometry(0.5, 0.5, 1, 8);
  const cone = new THREE.ConeGeometry(0.5, 1, 20);
  const torus = new THREE.TorusGeometry(0.5, 0.055, 10, 40);
  const sphere = new THREE.SphereGeometry(0.5, 20, 14);
  const plane = new THREE.PlaneGeometry(1, 1);
  const ring = new THREE.RingGeometry(0.5, 1, 48);

  pool = {
    box,
    cylinder,
    cylinderLow,
    cone,
    torus,
    sphere,
    plane,
    ring,
    dispose() {
      [box, cylinder, cylinderLow, cone, torus, sphere, plane, ring].forEach((g) => g.dispose());
      pool = null;
    },
  };
  return pool;
}
