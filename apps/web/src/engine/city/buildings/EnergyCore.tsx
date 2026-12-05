import { memo } from 'react';
import type { BuildingProps } from './shared';
import { accentOf, useGlow, usePools } from './shared';

/**
 * EnergyCore —— 能源核心
 * 矮胖圆台基座 + 中央发光柱 + 三层倾斜环 + 四角斜撑。
 * 每个分区一座，作为次级地标与分区色锚点。
 */
function EnergyCoreImpl({ spec, accent }: BuildingProps) {
  const { geo, mat } = usePools();
  const glow = useGlow(accent || accentOf(spec));

  const { width: w, depth: d } = spec.footprint;
  const h = spec.height;
  const radius = Math.min(w, d) * 0.5;

  return (
    <group>
      {/* 台阶基座 */}
      <mesh geometry={geo.cylinder} material={mat.bodyDark} position={[0, 1.6, 0]} scale={[radius * 2.6, 3.2, radius * 2.6]} receiveShadow />
      <mesh geometry={geo.cylinder} material={mat.body} position={[0, 4.0, 0]} scale={[radius * 2.1, 1.8, radius * 2.1]} receiveShadow />

      {/* 主体矮柱 */}
      <mesh
        geometry={geo.cylinderLow}
        material={mat.body}
        position={[0, h * 0.5, 0]}
        scale={[radius * 1.75, h, radius * 1.75]}
        castShadow
        receiveShadow
      />

      {/* 中央能量柱：自发光，贯穿上下 */}
      <mesh geometry={geo.cylinder} material={glow} position={[0, h * 0.66, 0]} scale={[radius * 0.38, h * 1.5, radius * 0.38]} />

      {/* 三层倾斜环 */}
      {[0.34, 0.6, 0.86].map((t, i) => (
        <mesh
          key={`ring-${i}`}
          geometry={geo.torus}
          material={i === 1 ? mat.glowViolet : glow}
          position={[0, h * t, 0]}
          rotation={[Math.PI / 2 + (i - 1) * 0.18, i * 0.5, 0]}
          scale={[radius * (2.4 + i * 0.42), radius * (2.4 + i * 0.42), radius * (2.4 + i * 0.42)]}
        />
      ))}

      {/* 顶部泄能口 */}
      <mesh geometry={geo.cylinderLow} material={mat.metal} position={[0, h + 2.0, 0]} scale={[radius * 1.2, 3.6, radius * 1.2]} />
      <mesh geometry={geo.sphere} material={glow} position={[0, h + 4.4, 0]} scale={[radius * 0.62, radius * 0.4, radius * 0.62]} />

      {/* 四角斜撑 */}
      {[0, 1, 2, 3].map((i) => {
        const a = (i / 4) * Math.PI * 2 + Math.PI / 4;
        return (
          <mesh
            key={`strut-${i}`}
            geometry={geo.box}
            material={mat.bodyLight}
            position={[Math.cos(a) * radius * 1.3, h * 0.44, Math.sin(a) * radius * 1.3]}
            rotation={[Math.cos(a) * 0.2, -a, Math.sin(a) * -0.2]}
            scale={[0.8, h * 0.9, 0.8]}
            castShadow
          />
        );
      })}
    </group>
  );
}

export const EnergyCore = memo(EnergyCoreImpl);
