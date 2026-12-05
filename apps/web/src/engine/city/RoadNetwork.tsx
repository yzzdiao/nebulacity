import { useMemo } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import { getDistrictOrder, getRuntimeDistrict, useRuntimeDistrictRevision } from '@/data/runtimeDistricts';
import { getGeometryPool } from '@/engine/geometries';

/**
 * RoadNetwork —— 道路
 * 1) 中央塔 → 四区：低亮度道路带（Bezier 采样 ribbon，单一 Mesh）
 * 2) 分区外环：巡航道
 * 3) 街道流光：一条沿主干推进的亮带（fract(vUv.x*2 - uTime*0.18)）
 * 亮度刻意压低，让建筑与核心塔成为画面主体。
 */
export function RoadNetwork() {
  const districtRevision = useRuntimeDistrictRevision();
  const { geo, trunkGeometry } = useMemo(() => {
    const pool = getGeometryPool();
    const positions: number[] = [];
    const uvs: number[] = [];
    const indices: number[] = [];
    let vertexBase = 0;
    const width = 7.0;

    getDistrictOrder().forEach((id, di) => {
      const center = getRuntimeDistrict(id).center;
      const start = new THREE.Vector3(0, 0.2, 0);
      const end = new THREE.Vector3(center[0], 0.2, center[1]);
      const dir = end.clone().sub(start).normalize();
      const normal = new THREE.Vector3(-dir.z, 0, dir.x);

      const mid = start.clone().lerp(end, 0.52);
      mid.add(normal.clone().multiplyScalar(38 * (di % 2 === 0 ? 1 : -1)));

      const curve = new THREE.QuadraticBezierCurve3(start, mid, end);
      const STEPS = 56;

      for (let i = 0; i <= STEPS; i += 1) {
        const t = i / STEPS;
        const p = curve.getPoint(t);
        const tangent = curve.getTangent(t).normalize();
        const n = new THREE.Vector3(-tangent.z, 0, tangent.x).multiplyScalar(width / 2);
        const taper = 1 - t * 0.28;
        positions.push(p.x + n.x * taper, p.y, p.z + n.z * taper);
        positions.push(p.x - n.x * taper, p.y, p.z - n.z * taper);
        uvs.push(t, 0, t, 1);
        if (i < STEPS) {
          const a = vertexBase + i * 2;
          indices.push(a, a + 1, a + 2, a + 1, a + 3, a + 2);
        }
      }
      vertexBase += (STEPS + 1) * 2;
    });

    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    g.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
    g.setIndex(indices);
    g.computeVertexNormals();
    return { geo: pool.ring, trunkGeometry: g };
  }, [districtRevision]);

  const roadMaterial = useMemo(
    () =>
      new THREE.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        uniforms: {
          uTime: { value: 0 },
          uBase: { value: new THREE.Color('#12305e') },
          uGlow: { value: new THREE.Color('#4fdcff') },
        },
        vertexShader: /* glsl */ `
          varying vec2 vUv;
          void main() {
            vUv = uv;
            gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
          }
        `,
        fragmentShader: /* glsl */ `
          varying vec2 vUv;
          uniform float uTime;
          uniform vec3 uBase;
          uniform vec3 uGlow;
          void main() {
            // 路面只保留极暗的带状微光
            float edge = smoothstep(0.0, 0.45, vUv.y) * smoothstep(1.0, 0.55, vUv.y);
            // 车道中心线
            float centerLine = smoothstep(0.03, 0.0, abs(vUv.y - 0.5)) * 0.5;
            // 流动光带
            float flow = fract(vUv.x * 2.0 - uTime * 0.18);
            float pulse = smoothstep(0.88, 1.0, flow);
            vec3 col = mix(uBase, uGlow, pulse);
            float alpha = edge * (0.05 + centerLine * 0.35 + pulse * 0.55);
            gl_FragColor = vec4(col, alpha);
          }
        `,
      }),
    [],
  );

  const ringMaterial = useMemo(
    () =>
      new THREE.MeshBasicMaterial({
        color: '#2a5cc7',
        transparent: true,
        opacity: 0.05,
        side: THREE.DoubleSide,
        depthWrite: false,
      }),
    [],
  );

  useFrame((state) => {
    roadMaterial.uniforms.uTime.value = state.clock.elapsedTime;
  });

  return (
    <group>
      <mesh geometry={trunkGeometry} material={roadMaterial} renderOrder={2} />
      <mesh geometry={geo} material={ringMaterial} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.12, 0]} scale={[300, 300, 1]} />
      <mesh geometry={geo} material={ringMaterial} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.11, 0]} scale={[226, 226, 1]} />
    </group>
  );
}

/** 空中连廊：低亮度，只在轮廓上带一条分区色光线 */
export function SkyBridges() {
  const districtRevision = useRuntimeDistrictRevision();
  const bridges = useMemo(() => {
    const list: { from: [number, number]; to: [number, number]; y: number; accent: string }[] = [];
    const order = getDistrictOrder();
    for (let i = 0; i < order.length; i += 1) {
      const a = getRuntimeDistrict(order[i]);
      const b = getRuntimeDistrict(order[(i + 1) % order.length]);
      list.push({ from: a.center, to: b.center, y: 96 + i * 14, accent: a.accent });
    }
    return list;
  }, [districtRevision]);

  return (
    <group>
      {bridges.map((b, i) => {
        const dx = b.to[0] - b.from[0];
        const dz = b.to[1] - b.from[1];
        const len = Math.hypot(dx, dz);
        const angle = Math.atan2(dx, dz);
        const midX = (b.from[0] + b.to[0]) / 2;
        const midZ = (b.from[1] + b.to[1]) / 2;
        return (
          <group key={`bridge-${i}`} position={[midX, b.y, midZ]} rotation={[0, angle, 0]}>
            <mesh>
              <boxGeometry args={[2.0, 1.4, len * 0.9]} />
              <meshStandardMaterial color="#101827" roughness={0.6} metalness={0.8} />
            </mesh>
            <mesh position={[0, 0.8, 0]}>
              <boxGeometry args={[0.5, 0.1, len * 0.9]} />
              <meshBasicMaterial color={b.accent} transparent opacity={0.55} />
            </mesh>
          </group>
        );
      })}
    </group>
  );
}
