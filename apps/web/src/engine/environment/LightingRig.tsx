import { useMemo } from 'react';
import * as THREE from 'three';

/**
 * LightingRig —— 三层光照
 *  Key  : 冷蓝方向光（唯一投影光源）
 *  Fill : HemisphereLight，压住暗部
 *  Rim  : 紫/蓝点光，只勾轮廓
 * 原则：只用少量实时灯；pointLight 只做「远距离大衰减」的轮廓，不照亮地面，
 *       避免平台被烧成一块亮板（第一版的核心问题）。
 */
export interface LightingRigProps {
  shadows: boolean;
  /** M2.1：由画质档位决定阴影贴图分辨率，默认 2048 保持原有视觉 */
  shadowMapSize?: number;
}

export function LightingRig({ shadows, shadowMapSize = 2048 }: LightingRigProps) {
  const keyLight = useMemo(() => new THREE.DirectionalLight('#dce9ff', 2.8), []);

  return (
    <group>
      <ambientLight intensity={0.1} color="#1b2740" />
      <hemisphereLight args={['#38507a', '#04070d', 0.42]} />

      {/* 主光：从右上侧方打，建筑立面有明暗分界 */}
      <primitive
        object={keyLight}
        position={[260, 340, 200]}
        castShadow={shadows}
        shadow-mapSize-width={shadows ? shadowMapSize : 512}
        shadow-mapSize-height={shadows ? shadowMapSize : 512}
        shadow-camera-near={1}
        shadow-camera-far={1400}
        shadow-camera-left={-420}
        shadow-camera-right={420}
        shadow-camera-top={420}
        shadow-camera-bottom={-420}
        shadow-bias={-0.0004}
        shadow-normalBias={0.02}
      />

      {/* 轮廓光：远、衰减快，只擦亮建筑边缘，不触地 */}
      <pointLight position={[-360, 210, -300]} color="#8f6bff" intensity={2600} distance={520} decay={2} />
      <pointLight position={[340, 170, 320]} color="#3f7fff" intensity={2200} distance={520} decay={2} />

      {/* 核心塔底部微光：半径很小，只作用于塔基一圈 */}
      <pointLight position={[0, 40, 0]} color="#34e0c8" intensity={900} distance={130} decay={2} />
    </group>
  );
}
