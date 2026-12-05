import { useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import { getDistrictOrder, getRuntimeDistrict, useRuntimeDistrictRevision } from '@/data/runtimeDistricts';
import type { BuildingSpec } from '@/types/city';
import { getGeometryPool } from '@/engine/geometries';
import { mulberry32 } from '@/data/rng';
import { PLATFORM_RADIUS } from '@/engine/environment/CityPlatform';

/**
 * CityProps —— 全 InstancedMesh 装饰层（单帧 draw call 增量 ≈ 4）
 *  - CityLamps    : 路灯柱 + 灯头
 *  - FloatingShards: 漂浮数据碎片
 *  - OrbitRing    : 远景轨道环 + 系泊塔
 */

const LAMPS_PER_ROAD = 16;

export function CityLamps() {
  const poleRef = useRef<THREE.InstancedMesh>(null);
  const headRef = useRef<THREE.InstancedMesh>(null);
  const geo = useMemo(() => getGeometryPool(), []);
  const districtRevision = useRuntimeDistrictRevision();

  const { matrices, headMatrices } = useMemo(() => {
    const rng = mulberry32(20260301);
    const list: THREE.Matrix4[] = [];
    const heads: THREE.Matrix4[] = [];
    const dummy = new THREE.Object3D();

    getDistrictOrder().forEach((id) => {
      const meta = getRuntimeDistrict(id);
      const dirX = meta.center[0];
      const dirZ = meta.center[1];
      const len = Math.hypot(dirX, dirZ);
      const nx = dirX / len;
      const nz = dirZ / len;
      const px = -nz;
      const pz = nx;

      for (let i = 1; i <= LAMPS_PER_ROAD; i += 1) {
        const t = i / (LAMPS_PER_ROAD + 1);
        const dist = t * len;
        const offset = 6.4 * (i % 2 === 0 ? 1 : -1);
        const x = nx * dist + px * offset;
        const z = nz * dist + pz * offset;

        dummy.position.set(x, 4.6, z);
        dummy.rotation.set(0, Math.atan2(nx, nz) + rng() * 0.08, 0);
        dummy.scale.set(0.5, 9.2, 0.5);
        dummy.updateMatrix();
        list.push(dummy.matrix.clone());

        dummy.position.set(x, 9.3, z);
        dummy.rotation.set(0, 0, 0);
        dummy.scale.set(1.3, 0.3, 1.3);
        dummy.updateMatrix();
        heads.push(dummy.matrix.clone());
      }
    });

    return { matrices: list, headMatrices: heads };
  }, [districtRevision]);

  useFrame(() => {
    if (poleRef.current && !poleRef.current.userData.filled) {
      matrices.forEach((m, i) => poleRef.current!.setMatrixAt(i, m));
      poleRef.current.instanceMatrix.needsUpdate = true;
      poleRef.current.userData.filled = true;
    }
    if (headRef.current && !headRef.current.userData.filled) {
      headMatrices.forEach((m, i) => headRef.current!.setMatrixAt(i, m));
      headRef.current.instanceMatrix.needsUpdate = true;
      headRef.current.userData.filled = true;
    }
  });

  return (
    <group>
      <instancedMesh ref={poleRef} args={[geo.box, undefined, matrices.length]} frustumCulled={false}>
        <meshStandardMaterial color="#242f47" roughness={0.55} metalness={0.85} />
      </instancedMesh>
      <instancedMesh ref={headRef} args={[geo.box, undefined, matrices.length]} frustumCulled={false}>
        <meshBasicMaterial color="#bfe9ff" transparent opacity={0.7} />
      </instancedMesh>
    </group>
  );
}

/** 城市上空漂浮数据碎片 —— 1 个 InstancedMesh */
export function FloatingShards() {
  const ref = useRef<THREE.InstancedMesh>(null);
  const geo = useMemo(() => getGeometryPool(), []);
  const dummy = useMemo(() => new THREE.Object3D(), []);

  const items = useMemo(() => {
    const rng = mulberry32(777001);
    return Array.from({ length: 110 }, () => {
      const a = rng() * Math.PI * 2;
      const r = 50 + rng() * (PLATFORM_RADIUS * 0.9);
      const baseY = 26 + rng() * 190;
      return {
        x: Math.cos(a) * r,
        z: Math.sin(a) * r,
        baseY,
        s: 0.6 + rng() * 2.0,
        phase: rng() * Math.PI * 2,
        speed: 0.14 + rng() * 0.36,
      };
    });
  }, []);

  useFrame((state) => {
    if (!ref.current) return;
    const t = state.clock.elapsedTime;
    items.forEach((it, i) => {
      dummy.position.set(it.x, it.baseY + Math.sin(t * it.speed + it.phase) * 4.2, it.z);
      dummy.rotation.set(t * it.speed * 0.7, t * it.speed * 1.2, 0);
      dummy.scale.setScalar(it.s);
      dummy.updateMatrix();
      ref.current!.setMatrixAt(i, dummy.matrix);
    });
    ref.current.instanceMatrix.needsUpdate = true;
  });

  return (
    <instancedMesh ref={ref} args={[geo.box, undefined, items.length]} frustumCulled={false}>
      <meshStandardMaterial
        color="#0e2033"
        emissive="#2fd6c0"
        emissiveIntensity={1.4}
        roughness={0.35}
        metalness={0.4}
        transparent
        opacity={0.7}
      />
    </instancedMesh>
  );
}

/** 远景轨道环 + 系泊塔 */
export function OrbitRing({ buildings }: { buildings: BuildingSpec[] }) {
  const geo = useMemo(() => getGeometryPool(), []);
  const ref = useRef<THREE.Group>(null);

  useFrame((state) => {
    if (ref.current) ref.current.rotation.y = state.clock.elapsedTime * 0.016;
  });

  const docks = useMemo(
    () => buildings.filter((b) => b.districtId !== 'core').slice(0, 10),
    [buildings],
  );

  return (
    <group ref={ref} position={[0, 330, 0]} rotation={[0.05, 0, 0.035]}>
      <mesh geometry={geo.torus} rotation={[Math.PI / 2, 0, 0]} scale={[760, 760, 760]}>
        <meshStandardMaterial color="#141f33" metalness={0.92} roughness={0.34} emissive="#1b4fff" emissiveIntensity={0.3} />
      </mesh>
      <mesh geometry={geo.torus} rotation={[Math.PI / 2, 0, 0]} scale={[800, 800, 800]}>
        <meshBasicMaterial color="#4f9dff" transparent opacity={0.14} />
      </mesh>
      {docks.map((b, i) => {
        const a = (i / docks.length) * Math.PI * 2;
        return (
          <mesh
            key={`dock-${b.id}`}
            geometry={geo.box}
            position={[Math.cos(a) * 760, 0, Math.sin(a) * 760]}
            rotation={[0, -a, 0]}
            scale={[14, 52, 14]}
          >
            <meshStandardMaterial color="#121c2d" metalness={0.8} roughness={0.42} emissive="#34e0c8" emissiveIntensity={0.22} />
          </mesh>
        );
      })}
    </group>
  );
}
