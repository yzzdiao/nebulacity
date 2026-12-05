import { memo } from 'react';
import type { BuildingProps } from './shared';
import { accentOf, useGlow, usePools } from './shared';

/**
 * ResearchBuilding —— 研究楼
 * 横向铺开的三层退台 + 立面竖窗阵列 + 屋顶观测穹顶与雷达碟。
 * 与知识塔形成「一横一竖」的体量对位。
 */
function ResearchBuildingImpl({ spec, accent }: BuildingProps) {
  const { geo, mat } = usePools();
  const glow = useGlow(accent || accentOf(spec));

  const { width: w, depth: d } = spec.footprint;
  const h = spec.height;

  const l1 = { h: h * 0.44, w: w, d: d };
  const l2 = { h: h * 0.34, w: w * 0.82, d: d * 0.86 };
  const l3 = { h: h * 0.22, w: w * 0.58, d: d * 0.66 };

  const windowCols = Math.max(4, Math.round(w / 6));

  return (
    <group>
      {/* 一层 */}
      <mesh geometry={geo.box} material={mat.body} position={[0, l1.h / 2, 0]} scale={[l1.w, l1.h, l1.d]} castShadow receiveShadow />
      {/* 一层基座压边 */}
      <mesh geometry={geo.box} material={mat.bodyDark} position={[0, 1.2, 0]} scale={[l1.w * 1.06, 2.4, l1.d * 1.06]} receiveShadow />

      {/* 二层退台 */}
      <mesh
        geometry={geo.box}
        material={mat.bodyLight}
        position={[0, l1.h + l2.h / 2, 0]}
        scale={[l2.w, l2.h, l2.d]}
        castShadow
        receiveShadow
      />
      <mesh geometry={geo.box} material={mat.metal} position={[0, l1.h + 0.4, 0]} scale={[l2.w * 1.04, 0.8, l2.d * 1.04]} />

      {/* 三层退台 */}
      <mesh
        geometry={geo.box}
        material={mat.body}
        position={[0, l1.h + l2.h + l3.h / 2, 0]}
        scale={[l3.w, l3.h, l3.d]}
        castShadow
        receiveShadow
      />

      {/* 立面竖窗阵列：正面 + 背面 */}
      {Array.from({ length: windowCols }, (_, i) => {
        const x = (i - (windowCols - 1) / 2) * (l1.w / windowCols);
        return (
          <group key={`win-${i}`}>
            <mesh
              geometry={geo.box}
              material={glow}
              position={[x, l1.h * 0.56, l1.d / 2 + 0.05]}
              scale={[l1.w / windowCols * 0.36, l1.h * 0.56, 0.1]}
            />
            <mesh
              geometry={geo.box}
              material={glow}
              position={[x, l2.h / 2 + l1.h + 0.06, l2.d / 2 + 0.05]}
              scale={[l1.w / windowCols * 0.32, l2.h * 0.5, 0.1]}
            />
          </group>
        );
      })}

      {/* 侧面长条窗 */}
      <mesh
        geometry={geo.box}
        material={glow}
        position={[l1.w / 2 + 0.05, l1.h * 0.55, 0]}
        scale={[0.1, l1.h * 0.42, l1.d * 0.8]}
      />
      <mesh
        geometry={geo.box}
        material={glow}
        position={[-l1.w / 2 - 0.05, l1.h * 0.55, 0]}
        scale={[0.1, l1.h * 0.42, l1.d * 0.8]}
      />

      {/* 屋顶观测穹顶 */}
      <group position={[-l3.w * 0.24, l1.h + l2.h + l3.h, 0]}>
        <mesh geometry={geo.sphere} material={mat.metal} scale={[l3.w * 0.42, l3.w * 0.36, l3.w * 0.42]} castShadow />
        <mesh geometry={geo.torus} material={glow} position={[0, 0.2, 0]} rotation={[Math.PI / 2, 0, 0]} scale={[l3.w * 0.46, l3.w * 0.46, l3.w * 0.46]} />
      </group>

      {/* 屋顶雷达碟 */}
      <group position={[l3.w * 0.3, l1.h + l2.h + l3.h, 0]}>
        <mesh geometry={geo.cylinderLow} material={mat.metal} position={[0, 2.2, 0]} scale={[0.7, 4.4, 0.7]} />
        <mesh geometry={geo.sphere} material={mat.bodyLight} position={[0, 5.0, 0]} scale={[4.4, 1.6, 4.4]} rotation={[0.55, 0, 0]} />
        <mesh geometry={geo.sphere} material={glow} position={[0, 5.9, 0.9]} scale={[0.7, 0.7, 0.7]} />
      </group>
    </group>
  );
}

export const ResearchBuilding = memo(ResearchBuildingImpl);
