import { memo } from 'react';
import type { BuildingProps } from './shared';
import { accentOf, useGlow, usePools } from './shared';

/**
 * KnowledgeTower —— 知识塔
 * 体量语言：粗壮基座 → 多段收进塔身 → 竖向翼墙 → 尖顶天线。
 * 灯带只做「缝」，不做整块发光，保证形体靠明暗而不是靠自发光阅读。
 * 在 core 位置（spec.districtId === 'core'）自动升级为中央塔形态：更多段数 + 三层环。
 */
function KnowledgeTowerImpl({ spec, accent }: BuildingProps) {
  const { geo, mat } = usePools();
  const glow = useGlow(accent || accentOf(spec));

  const { width: w, depth: d } = spec.footprint;
  const h = spec.height;
  const isCore = spec.districtId === 'core';

  const segCount = isCore ? 6 : 4;
  const baseH = h * (isCore ? 0.055 : 0.07);

  // 段高：底部两段更高，顶部递增收进
  const segs = Array.from({ length: segCount }, (_, i) => {
    const t = i / segCount;
    const segH = h * (isCore ? 0.135 : 0.19);
    const inset = i * (isCore ? 3.0 : 1.7);
    return {
      i,
      y: baseH + i * segH + segH / 2,
      height: segH,
      width: Math.max(4, w - inset * 2),
      depth: Math.max(4, d - inset * 2),
      t,
    };
  });

  const crownY = baseH + segCount * (h * (isCore ? 0.135 : 0.19));

  return (
    <group>
      {/* 基座裙房：向外扩出，稳定重心 */}
      <mesh
        geometry={geo.box}
        material={mat.bodyDark}
        position={[0, baseH / 2, 0]}
        scale={[w * 1.5, baseH, d * 1.5]}
        castShadow
        receiveShadow
      />
      <mesh
        geometry={geo.box}
        material={mat.metal}
        position={[0, baseH + 0.5, 0]}
        scale={[w * 1.54, 1.0, d * 1.54]}
      />

      {segs.map((s) => (
        <group key={s.i}>
          {/* 段主体 */}
          <mesh
            geometry={geo.box}
            material={isCore ? mat.bodyLight : mat.body}
            position={[0, s.y, 0]}
            scale={[s.width, s.height * 0.94, s.depth]}
            castShadow
            receiveShadow
          />

          {/* 两侧翼墙：给立面制造纵深与投影 */}
          <mesh
            geometry={geo.box}
            material={mat.bodyLight}
            position={[s.width / 2 + 0.5, s.y, 0]}
            scale={[1.0, s.height * 0.9, s.depth * 0.82]}
            castShadow
          />
          <mesh
            geometry={geo.box}
            material={mat.bodyLight}
            position={[-s.width / 2 - 0.5, s.y, 0]}
            scale={[1.0, s.height * 0.9, s.depth * 0.82]}
            castShadow
          />

          {/* 角部竖向灯缝：四条，极细 */}
          <mesh
            geometry={geo.box}
            material={glow}
            position={[s.width / 2 * 0.62, s.y, s.depth / 2 + 0.04]}
            scale={[0.34, s.height * 0.72, 0.1]}
          />
          <mesh
            geometry={geo.box}
            material={glow}
            position={[-s.width / 2 * 0.62, s.y, s.depth / 2 + 0.04]}
            scale={[0.34, s.height * 0.72, 0.1]}
          />
          <mesh
            geometry={geo.box}
            material={glow}
            position={[s.width / 2 * 0.62, s.y, -s.depth / 2 - 0.04]}
            scale={[0.34, s.height * 0.72, 0.1]}
          />
          <mesh
            geometry={geo.box}
            material={glow}
            position={[-s.width / 2 * 0.62, s.y, -s.depth / 2 - 0.04]}
            scale={[0.34, s.height * 0.72, 0.1]}
          />

          {/* 立面横向窗格：两侧各一组细窗，让塔身在暗环境里读出体积 */}
          {[-1, 1].map((side) =>
            [0, 1, 2].map((wi) => (
              <mesh
                key={`win-${side}-${wi}`}
                geometry={geo.box}
                material={glow}
                position={[
                  side * (s.width / 2 + 0.56),
                  s.y + (wi - 1) * s.height * 0.24,
                  0,
                ]}
                scale={[0.1, s.height * 0.12, s.depth * 0.42]}
              />
            )),
          )}

          {/* 段间横向灯带 */}
          <mesh
            geometry={geo.box}
            material={glow}
            position={[0, s.y - s.height * 0.46, 0]}
            scale={[s.width * 0.96, 0.3, s.depth * 1.02]}
          />
        </group>
      ))}

      {/* 玻璃核心筒：贯穿塔身，从段缝里透出来 */}
      <mesh
        geometry={geo.box}
        material={mat.glass}
        position={[0, baseH + h * 0.4, 0]}
        scale={[w * 0.5, h * 0.72, d * 0.5]}
      />

      {/* 塔冠：四棱锥 + 信号球 + 天线 */}
      <mesh
        geometry={geo.cone}
        material={mat.metal}
        position={[0, crownY + h * 0.045, 0]}
        scale={[w * 0.62, h * 0.09, d * 0.62]}
        castShadow
      />
      <mesh geometry={geo.sphere} material={glow} position={[0, crownY + h * 0.1, 0]} scale={[2.2, 2.2, 2.2]} />
      <mesh
        geometry={geo.cylinderLow}
        material={mat.metal}
        position={[0, crownY + h * 0.15, 0]}
        scale={[0.4, h * 0.1, 0.4]}
      />

      {/* 塔冠光环 */}
      <mesh
        geometry={geo.torus}
        material={glow}
        position={[0, crownY + h * 0.012, 0]}
        rotation={[Math.PI / 2, 0, 0]}
        scale={[w * 1.5, w * 1.5, w * 1.5]}
      />

      {/* 中央塔专属：三层倾斜环，形成「轨道」识别符 */}
      {isCore && (
        <>
          <mesh
            geometry={geo.torus}
            material={mat.glowViolet}
            position={[0, h * 0.34, 0]}
            rotation={[Math.PI / 2 + 0.1, 0.3, 0]}
            scale={[w * 1.55, w * 1.55, w * 1.55]}
          />
          <mesh
            geometry={geo.torus}
            material={mat.glowBlue}
            position={[0, h * 0.56, 0]}
            rotation={[Math.PI / 2 - 0.12, -0.5, 0]}
            scale={[w * 1.35, w * 1.35, w * 1.35]}
          />
          <mesh
            geometry={geo.torus}
            material={glow}
            position={[0, h * 0.76, 0]}
            rotation={[Math.PI / 2 + 0.06, 0.15, 0]}
            scale={[w * 1.15, w * 1.15, w * 1.15]}
          />
        </>
      )}
    </group>
  );
}

export const KnowledgeTower = memo(KnowledgeTowerImpl);
