import { memo } from 'react';
import type { BuildingProps } from './shared';
import { accentOf, useGlow, usePools } from './shared';

/**
 * DataCenter —— 数据中心
 * 低矮厚重的「黑色机柜体」：外露散热鳍片、屋顶冷却塔阵列、大面积横向扫描灯带。
 * 承担城市地坪的视觉重量，让高塔不孤立。
 */
function DataCenterImpl({ spec, accent }: BuildingProps) {
  const { geo, mat } = usePools();
  const glow = useGlow(accent || accentOf(spec));

  const { width: w, depth: d } = spec.footprint;
  const h = spec.height;

  const finCols = Math.max(5, Math.round(w / 5.4));
  const coolingCount = w > 42 ? 3 : 2;

  return (
    <group>
      {/* 基座台 */}
      <mesh geometry={geo.box} material={mat.bodyDark} position={[0, 1.8, 0]} scale={[w * 1.08, 3.6, d * 1.08]} receiveShadow />

      {/* 主箱体 */}
      <mesh
        geometry={geo.box}
        material={mat.body}
        position={[0, h / 2 + 3.6, 0]}
        scale={[w, h, d]}
        castShadow
        receiveShadow
      />

      {/* 箱体分段缝（三条暗线） */}
      {[0.3, 0.55, 0.8].map((t, i) => (
        <mesh
          key={`seam-${i}`}
          geometry={geo.box}
          material={mat.trim}
          position={[0, h * t + 3.6, 0]}
          scale={[w * 1.02, 0.9, d * 1.02]}
        />
      ))}

      {/* 正面散热鳍片阵列 */}
      {Array.from({ length: finCols }, (_, i) => {
        const x = (i - (finCols - 1) / 2) * (w / finCols);
        return (
          <mesh
            key={`fin-${i}`}
            geometry={geo.box}
            material={mat.bodyLight}
            position={[x, h * 0.52 + 3.6, d / 2 + 0.85]}
            scale={[w / finCols * 0.46, h * 0.84, 1.7]}
            castShadow
          />
        );
      })}

      {/* 横向数据灯带：两条细线 */}
      {[0.36, 0.66].map((t, i) => (
        <mesh
          key={`scan-${i}`}
          geometry={geo.box}
          material={glow}
          position={[0, h * t + 3.6, -d / 2 - 0.05]}
          scale={[w * 0.92, 0.26, 0.1]}
        />
      ))}

      {/* 屋顶冷却塔阵列 */}
      {Array.from({ length: coolingCount }, (_, i) => {
        const spacing = w / (coolingCount + 1);
        const x = (i + 1) * spacing - w / 2;
        return (
          <group key={`cool-${i}`} position={[x, h + 3.6, 0]}>
            <mesh geometry={geo.cylinder} material={mat.bodyLight} position={[0, 3.4, 0]} scale={[6.4, 6.8, 6.4]} castShadow />
            <mesh geometry={geo.cylinder} material={mat.trim} position={[0, 6.9, 0]} scale={[7.0, 0.9, 7.0]} />
            <mesh geometry={geo.torus} material={glow} position={[0, 7.5, 0]} rotation={[Math.PI / 2, 0, 0]} scale={[6.6, 6.6, 6.6]} />
          </group>
        );
      })}

      {/* 顶部短桅 + 航空障碍灯 */}
      <mesh geometry={geo.cylinderLow} material={mat.metal} position={[0, h + 12, -d * 0.06]} scale={[0.5, 8.0, 0.5]} />
      <mesh geometry={geo.sphere} material={glow} position={[0, h + 16.4, -d * 0.06]} scale={[1.1, 1.1, 1.1]} />
    </group>
  );
}

export const DataCenter = memo(DataCenterImpl);
