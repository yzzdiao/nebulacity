import { memo } from 'react';
import type { BuildingProps } from './shared';
import { accentOf, useGlow, usePools } from './shared';

/**
 * ResidentialTower —— 住宅塔（工程师工位塔）
 * 八棱柱身 + 密集层叠阳台环 + 顶部冠灯，成组出现撑起分区密度。
 */
function ResidentialTowerImpl({ spec, accent }: BuildingProps) {
  const { geo, mat } = usePools();
  const glow = useGlow(accent || accentOf(spec));

  const { width: w, depth: d } = spec.footprint;
  const h = spec.height;
  const radius = Math.min(w, d) * 0.5;

  const floorCount = Math.max(5, Math.floor(h / 13));

  return (
    <group>
      {/* 基座 */}
      <mesh
        geometry={geo.cylinderLow}
        material={mat.bodyDark}
        position={[0, 2.2, 0]}
        scale={[radius * 2.5, 4.4, radius * 2.5]}
        receiveShadow
      />

      {/* 主棱柱塔身 */}
      <mesh
        geometry={geo.cylinderLow}
        material={mat.body}
        position={[0, h / 2 + 4.4, 0]}
        scale={[radius * 2, h, radius * 2]}
        castShadow
        receiveShadow
      />

      {/* 竖向灯槽：4 条 */}
      {[0, 1, 2, 3].map((i) => {
        const a = (i / 4) * Math.PI * 2 + Math.PI / 8;
        return (
          <mesh
            key={`slot-${i}`}
            geometry={geo.box}
            material={glow}
            position={[Math.cos(a) * radius * 0.99, h / 2 + 4.4, Math.sin(a) * radius * 0.99]}
            rotation={[0, -a, 0]}
            scale={[0.3, h * 0.82, 0.3]}
          />
        );
      })}

      {/* 层叠阳台环：每层一圈，第 3 圈与第 6 圈用发光色 */}
      {Array.from({ length: floorCount }, (_, i) => {
        const y = 4.4 + ((i + 0.5) / floorCount) * h;
        const isAccent = i % 3 === 1;
        return (
          <mesh
            key={`bal-${i}`}
            geometry={geo.torus}
            material={isAccent ? glow : mat.metal}
            position={[0, y, 0]}
            rotation={[Math.PI / 2, 0, 0]}
            scale={[radius * 2.22, radius * 2.22, radius * 2.22]}
          />
        );
      })}

      {/* 顶部冠部 */}
      <mesh geometry={geo.cylinderLow} material={mat.bodyLight} position={[0, h + 4.4 + 2.0, 0]} scale={[radius * 1.55, 4.0, radius * 1.55]} castShadow />
      <mesh geometry={geo.cylinderLow} material={mat.metal} position={[0, h + 4.4 + 4.6, 0]} scale={[radius * 1.1, 1.2, radius * 1.1]} />
      <mesh geometry={geo.sphere} material={glow} position={[0, h + 4.4 + 6.0, 0]} scale={[1.4, 1.4, 1.4]} />
      <mesh geometry={geo.cylinderLow} material={mat.metal} position={[0, h + 4.4 + 8.2, 0]} scale={[0.22, 4.4, 0.22]} />
    </group>
  );
}

export const ResidentialTower = memo(ResidentialTowerImpl);
