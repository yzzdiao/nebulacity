import { useMemo } from 'react';
import * as THREE from 'three';
import { getGeometryPool } from '@/engine/geometries';
import { getMaterialPool } from '@/engine/materials';

export const PLATFORM_RADIUS = 300;

/**
 * CityPlatform —— 悬浮城市平台
 * 上层深色地表（近乎黑，只靠 main light 提亮）+ 下层倒锥岩体 + 两圈边缘能量环。
 * 第一版教训：不要给平台单独打点光，否则整块被烧成亮板。
 */
export function CityPlatform() {
  const { geo, mat } = useMemo(() => ({ geo: getGeometryPool(), mat: getMaterialPool() }), []);

  // 地表环纹：同心环，靠几何而非贴图
  const rings = useMemo(
    () => [
      { r: 60, opacity: 0.1, color: '#2159c9' },
      { r: 168, opacity: 0.075, color: '#2159c9' },
      { r: 252, opacity: 0.06, color: '#1b46a0' },
      { r: 298, opacity: 0.22, color: '#3fa8ff' },
      { r: 306, opacity: 0.1, color: '#3fa8ff' },
    ],
    [],
  );

  return (
    <group>
      {/* 主地表 */}
      <mesh
        geometry={geo.cylinder}
        material={mat.ground}
        position={[0, -3.0, 0]}
        scale={[PLATFORM_RADIUS * 2, 6.0, PLATFORM_RADIUS * 2]}
        receiveShadow
      />

      {/* 地表铺装：略亮一层，让建筑落地有对比 */}
      <mesh
        geometry={geo.cylinderLow}
        material={mat.ground}
        position={[0, 0.05, 0]}
        scale={[PLATFORM_RADIUS * 1.96, 0.1, PLATFORM_RADIUS * 1.96]}
        receiveShadow
      />

      {/* 同心环纹 */}
      {rings.map((r, i) => (
        <mesh
          key={`ring-${i}`}
          geometry={geo.torus}
          position={[0, 0.12, 0]}
          rotation={[Math.PI / 2, 0, 0]}
          scale={[r.r * 2, r.r * 2, r.r * 2]}
        >
          <meshBasicMaterial color={r.color} transparent opacity={r.opacity} depthWrite={false} />
        </mesh>
      ))}

      {/* 下层倒锥岩体 */}
      <mesh geometry={geo.cone} position={[0, -104, 0]} scale={[PLATFORM_RADIUS * 1.9, 200, PLATFORM_RADIUS * 1.9]}>
        <meshStandardMaterial color="#04060c" roughness={0.98} metalness={0.2} />
      </mesh>

      {/* 岩体侧壁的竖向凿纹：8 条暗色凸脊，制造巨大的体量感 */}
      {Array.from({ length: 8 }, (_, i) => {
        const a = (i / 8) * Math.PI * 2;
        return (
          <mesh
            key={`ridge-${i}`}
            geometry={geo.box}
            position={[Math.cos(a) * 258, -62, Math.sin(a) * 258]}
            rotation={[0, -a, 0.1]}
            scale={[16, 128, 10]}
          >
            <meshStandardMaterial color="#060a13" roughness={0.96} metalness={0.3} />
          </mesh>
        );
      })}

      {/* 底部聚光 */}
      <mesh position={[0, -18, 0]} rotation={[Math.PI, 0, 0]}>
        <coneGeometry args={[PLATFORM_RADIUS * 0.62, 90, 40, 1, true]} />
        <meshBasicMaterial color="#1b4fff" transparent opacity={0.045} side={THREE.DoubleSide} depthWrite={false} />
      </mesh>
    </group>
  );
}

/** 城市地面网格（细节层），用 GridHelper 省 draw call */
export function PlatformGrid() {
  return <gridHelper args={[PLATFORM_RADIUS * 1.94, 48, '#152848', '#0d1a30']} position={[0, 0.16, 0]} />;
}
