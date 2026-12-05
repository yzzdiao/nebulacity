import * as THREE from 'three';

/**
 * 共享材质池 —— 全局只创建一次。
 * M1.md 性能要求：避免每栋建筑重复创建材质。
 */
export interface MaterialPool {
  body: THREE.MeshStandardMaterial;
  bodyDark: THREE.MeshStandardMaterial;
  bodyLight: THREE.MeshStandardMaterial;
  glass: THREE.MeshStandardMaterial;
  metal: THREE.MeshStandardMaterial;
  trim: THREE.MeshStandardMaterial;
  glowCyan: THREE.MeshStandardMaterial;
  glowViolet: THREE.MeshStandardMaterial;
  glowBlue: THREE.MeshStandardMaterial;
  glowAmber: THREE.MeshStandardMaterial;
  ground: THREE.MeshStandardMaterial;
  platformEdge: THREE.MeshStandardMaterial;
  dispose(): void;
}

let pool: MaterialPool | null = null;

export function getMaterialPool(): MaterialPool {
  if (pool) return pool;

  // 主体偏亮的蓝灰，保证在深空底上有形体阅读性
  const body = new THREE.MeshStandardMaterial({ color: '#2b3a56', roughness: 0.52, metalness: 0.72 });
  const bodyDark = new THREE.MeshStandardMaterial({ color: '#131c2e', roughness: 0.72, metalness: 0.55 });
  const bodyLight = new THREE.MeshStandardMaterial({ color: '#41547a', roughness: 0.38, metalness: 0.82 });
  const glass = new THREE.MeshStandardMaterial({
    color: '#16233a',
    roughness: 0.1,
    metalness: 0.96,
    transparent: true,
    opacity: 0.62,
  });
  const metal = new THREE.MeshStandardMaterial({ color: '#7d8fae', roughness: 0.28, metalness: 0.98 });
  const trim = new THREE.MeshStandardMaterial({ color: '#0a1120', roughness: 0.92, metalness: 0.3 });

  const glowCyan = new THREE.MeshStandardMaterial({
    color: '#062a28',
    emissive: '#48f2d8',
    emissiveIntensity: 4.2,
    roughness: 0.32,
    metalness: 0.1,
  });
  const glowViolet = new THREE.MeshStandardMaterial({
    color: '#1b1040',
    emissive: '#a583ff',
    emissiveIntensity: 4.0,
    roughness: 0.32,
    metalness: 0.1,
  });
  const glowBlue = new THREE.MeshStandardMaterial({
    color: '#0a1e40',
    emissive: '#5aa8ff',
    emissiveIntensity: 3.6,
    roughness: 0.32,
    metalness: 0.1,
  });
  const glowAmber = new THREE.MeshStandardMaterial({
    color: '#2e1f08',
    emissive: '#ffc266',
    emissiveIntensity: 3.4,
    roughness: 0.32,
    metalness: 0.1,
  });

  const ground = new THREE.MeshStandardMaterial({ color: '#080d18', roughness: 0.86, metalness: 0.42 });
  const platformEdge = new THREE.MeshStandardMaterial({
    color: '#0a1020',
    emissive: '#2b6fff',
    emissiveIntensity: 1.6,
    roughness: 0.6,
    metalness: 0.4,
  });

  pool = {
    body,
    bodyDark,
    bodyLight,
    glass,
    metal,
    trim,
    glowCyan,
    glowViolet,
    glowBlue,
    glowAmber,
    ground,
    platformEdge,
    dispose() {
      [body, bodyDark, bodyLight, glass, metal, trim, glowCyan, glowViolet, glowBlue, glowAmber, ground, platformEdge].forEach(
        (m) => m.dispose(),
      );
      pool = null;
    },
  };

  return pool;
}

/** 分区色 → 灯带材质 */
export function glowForAccent(pool: MaterialPool, accent: string): THREE.MeshStandardMaterial {
  if (accent === '#34e0c8') return pool.glowCyan;
  if (accent === '#8f6bff') return pool.glowViolet;
  if (accent === '#4f9dff') return pool.glowBlue;
  return pool.glowAmber;
}
