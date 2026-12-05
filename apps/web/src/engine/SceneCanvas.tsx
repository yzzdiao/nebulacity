import { Suspense, useCallback, useMemo, useRef } from 'react';
import { Canvas } from '@react-three/fiber';
import { OrbitControls, Preload } from '@react-three/drei';
import { EffectComposer, Bloom, Vignette, SMAA } from '@react-three/postprocessing';
import * as THREE from 'three';

import { DeepSpace } from '@/engine/environment/DeepSpace';
import { LightingRig } from '@/engine/environment/LightingRig';
import { CityPlatform } from '@/engine/environment/CityPlatform';
import { RoadNetwork, SkyBridges } from '@/engine/city/RoadNetwork';
import { BuildingInstance } from '@/engine/city/buildings/BuildingInstance';
import { CityLamps, FloatingShards, OrbitRing } from '@/engine/city/CityProps';
import { PerfGovernor, QUALITY_PROFILES, type PerfSample, type QualityProfile } from '@/engine/perf/PerfGovernor';
import { InteriorScene } from '@/engine/interior/InteriorScene';
import { CameraRig, type ControlsLike } from '@/engine/camera/CameraRig';
import { CITY_OVERVIEW_TARGET } from '@/engine/camera/focus';
import type {
  BuildingSpec,
  CameraCommand,
  Emphasis,
  KnowledgeNode,
  SceneFocus,
  ViewMode,
} from '@/types/city';

export interface SceneCanvasProps {
  focus: SceneFocus;
  viewMode: ViewMode;
  cameraCommand: CameraCommand | null;
  onSelect: (spec: BuildingSpec | null) => void;
  onSample: (sample: PerfSample) => void;
  activeNodeId: string | null;
  onSelectNode: (id: string) => void;
  /** 已由 App 的 usePerfTierDecision 解析出的实际画质档位配置 */
  profile: QualityProfile;
  /** 来自 Server State（API/PG）的权威数据；加载期间为空数组 → 空场景不空转 */
  buildings: BuildingSpec[];
  knowledgeMap: Map<string, KnowledgeNode>;
}

/**
 * SceneCanvas —— 3D 世界装配。
 *
 * M2.1 修复：
 *  - onPointerMissed 按 viewMode 分派：城市空白=取消选择，室内空白=不消费（保留 focus）。
 *  - 画质四档贯穿 LightingRig / EffectComposer / 装饰层，不再只改 DPR。
 *  - onSample 为纯采样上报（每秒一次），档位决策收敛在 App 的 usePerfTierDecision。
 */
export function SceneCanvas({
  focus,
  viewMode,
  cameraCommand,
  onSelect,
  onSample,
  activeNodeId,
  onSelectNode,
  profile,
  buildings,
  knowledgeMap,
}: SceneCanvasProps) {
  const controlsRef = useRef<ControlsLike | null>(null);

  const handleSelect = useCallback(
    (id: string) => {
      const spec = buildings.find((b) => b.id === id) ?? null;
      onSelect(spec);
    },
    [buildings, onSelect],
  );

  /** 空白点击：室内必须忽略，城市才取消选择 */
  const handlePointerMissed = useCallback(() => {
    if (viewMode === 'city') onSelect(null);
  }, [viewMode, onSelect]);

  // 分区高亮：选中建筑的建筑也保留自己的选中态
  const emphasisFor = useCallback(
    (spec: BuildingSpec): Emphasis => {
      if (focus.kind === 'building' && focus.spec.id === spec.id) return 'selected';
      if (focus.kind === 'district' && focus.id === spec.districtId) return 'district';
      return 'none';
    },
    [focus],
  );

  const interiorSpec = viewMode === 'interior' && focus.kind === 'building' ? focus.spec : null;
  const interiorNodes = useMemo(
    () =>
      interiorSpec
        ? interiorSpec.knowledgeNodeIds
            .map((id) => knowledgeMap.get(id))
            .filter((n): n is NonNullable<typeof n> => Boolean(n))
        : [],
    [interiorSpec, knowledgeMap],
  );

  return (
    <Canvas
      shadows
      dpr={profile.dpr}
      camera={{ position: [430, 305, 470], fov: 40, near: 1, far: 9000 }}
      gl={{
        antialias: true,
        powerPreference: 'high-performance',
        alpha: false,
        toneMapping: THREE.ACESFilmicToneMapping,
        toneMappingExposure: 1.0,
      }}
      onPointerMissed={handlePointerMissed}
    >
      <color attach="background" args={['#04060b']} />
      <fogExp2 attach="fog" args={['#060a14', 0.00085]} />

      <Suspense fallback={null}>
        {viewMode === 'city' ? (
          <>
            <DeepSpace />
            <LightingRig shadows={profile.shadows} shadowMapSize={profile.shadowMapSize} />
            <CityPlatform />
            <RoadNetwork />
            <SkyBridges />
            {profile.decorations && <OrbitRing buildings={buildings} />}

            {buildings.map((spec) => (
              <BuildingInstance
                key={spec.id}
                spec={spec}
                emphasis={emphasisFor(spec)}
                onSelect={handleSelect}
              />
            ))}

            <CityLamps />
            {profile.decorations && <FloatingShards />}

            {profile.postprocessing && (
              <EffectComposer multisampling={0}>
                <Bloom intensity={0.72} luminanceThreshold={0.55} luminanceSmoothing={0.3} mipmapBlur radius={0.62} />
                <Vignette offset={0.28} darkness={0.82} eskil={false} />
                <SMAA />
              </EffectComposer>
            )}
          </>
        ) : interiorSpec ? (
          <InteriorScene
            spec={interiorSpec}
            nodes={interiorNodes}
            onSelectNode={onSelectNode}
            activeNodeId={activeNodeId}
          />
        ) : null}

        <Preload all />
      </Suspense>

      <OrbitControls
        ref={controlsRef as React.Ref<React.ComponentRef<typeof OrbitControls>>}
        makeDefault
        enableDamping
        dampingFactor={0.06}
        minDistance={viewMode === 'interior' ? 12 : 110}
        maxDistance={viewMode === 'interior' ? 110 : 1500}
        maxPolarAngle={viewMode === 'interior' ? Math.PI * 0.78 : Math.PI * 0.492}
        minPolarAngle={0.1}
        target={viewMode === 'interior' ? [0, 6.5, 0] : CITY_OVERVIEW_TARGET}
        autoRotate={viewMode === 'city' && focus.kind === 'city'}
        autoRotateSpeed={0.22}
        enablePan
        panSpeed={0.7}
        zoomSpeed={0.9}
        rotateSpeed={0.55}
      />

      <CameraRig
        command={cameraCommand}
        controlsRef={controlsRef}
        autoRotate={viewMode === 'city' && focus.kind === 'city'}
      />
      <PerfGovernor profile={profile} onSample={onSample} />
    </Canvas>
  );
}

export { QUALITY_PROFILES };
