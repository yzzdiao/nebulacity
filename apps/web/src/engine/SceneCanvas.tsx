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
import { AssembledCity } from '@/engine/scene/AssembledCity';
import { sceneObjectToBuildingSpec } from '@/engine/scene/buildingSpec';
import { ScenePerfBridge } from '@/engine/scene/ScenePerfBridge';
import type { ScenePerformanceReport } from '@/scene/perfStats';
import type { RenderSceneData } from '@/scene/assembly';
import type { SceneDataSource } from '@/scene/adapter';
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
  /**
   * 场景数据源（M5.4 §三F）。默认 `'static-city'` = 现有 33 栋静态城市，
   * 行为与本轮改动前完全一致；`'assembled-layout'` 才走装配层。
   */
  dataSource?: SceneDataSource;
  /** 装配层产物；`dataSource==='assembled-layout'` 且非空时才渲染。 */
  assembledScene?: RenderSceneData | null;
  /** 装配模式下点击建筑的业务 ID 回传（`sb-xxx`）；空白点击传 null。 */
  onSelectBusinessId?: (businessId: string | null) => void;
  /** 装配模式下的质量报告回调（观察者，不影响 PerfGovernor 决策）。 */
  onSceneReport?: (report: ScenePerformanceReport) => void;
}

/**
 * SceneCanvas —— 3D 世界装配。
 *
 * M2.1 修复：
 *  - onPointerMissed 按 viewMode 分派：城市空白=取消选择，室内空白=不消费（保留 focus）。
 *  - 画质四档贯穿 LightingRig / EffectComposer / 装饰层，不再只改 DPR。
 *  - onSample 为纯采样上报（每秒一次），档位决策收敛在 App 的 usePerfTierDecision。
 *
 * M5.4：新增 `dataSource` 开关。默认仍走旧静态城市（不删旧 33 建筑）；
 * 装配模式只替换「城市内容」这一段，DeepSpace/LightingRig/后处理/相机/PerfGovernor 全部复用。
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
  dataSource = 'static-city',
  assembledScene = null,
  onSelectBusinessId,
  onSceneReport,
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

  /** 装配模式：数据到位才切换，否则静默回退静态城市（不黑屏）。 */
  const useAssembled = dataSource === 'assembled-layout' && assembledScene !== null;

  const selectedBusinessId =
    focus.kind === 'building' ? (focus.spec.id ?? null) : null;
  const focusedDistrictId = focus.kind === 'district' ? String(focus.id) : null;

  const handleAssembledSelect = useCallback(
    (businessId: string) => {
      onSelectBusinessId?.(businessId);
      // 优先走 M2 的 spec（同一栋楼两套数据源时能直接复用详情面板）。
      const fromWorld = buildings.find((b) => b.id === businessId);
      if (fromWorld) {
        onSelect(fromWorld);
        return;
      }
      // 装配专属的楼：用 Layout 字段现场构造 spec，让 Inspector 有东西可显示。
      // 详情请求会打 M2 的 building 端点，可能 404 —— 那里已有明确的错误态，不静默。
      const obj = assembledScene?.objects.find(
        (o) => o.entityType === 'building' && o.entityId === businessId,
      );
      onSelect(obj ? sceneObjectToBuildingSpec(obj) : null);
    },
    [assembledScene, buildings, onSelect, onSelectBusinessId],
  );

  /** 装配模式的空白点击：仍按 viewMode 分派，与静态城市一致（I2）。 */
  const handlePointerMissedAssembled = useCallback(() => {
    if (viewMode !== 'city') return;
    onSelectBusinessId?.(null);
    onSelect(null);
  }, [viewMode, onSelect, onSelectBusinessId]);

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
      onPointerMissed={useAssembled ? handlePointerMissedAssembled : handlePointerMissed}
    >
      <color attach="background" args={['#04060b']} />
      <fogExp2 attach="fog" args={['#060a14', 0.00085]} />

      <Suspense fallback={null}>
        {viewMode === 'city' ? (
          <>
            <DeepSpace />
            <LightingRig shadows={profile.shadows} shadowMapSize={profile.shadowMapSize} />

            {useAssembled ? (
              /* 装配模式：地面/城区/道路/建筑全部来自 Render Scene Data。
                 `showPlatform` 由装配结果决定 —— 若资产清单声明了 env.platform 就不重复画。 */
              <AssembledCity
                data={assembledScene}
                selectedId={selectedBusinessId}
                focusedDistrictId={focusedDistrictId}
                onSelect={handleAssembledSelect}
                showPlatform={!assembledScene.assetReport.usedAssetIds.includes('proc.env.platform')}
              />
            ) : (
              <>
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
              </>
            )}

            <CityLamps />
            {profile.decorations && <FloatingShards />}

            {useAssembled && (
              <ScenePerfBridge
                tier={profile.tier}
                loadedAssets={assembledScene.assetReport.usedAssetIds.length}
                visibleObjects={assembledScene.objects.filter((o) => o.visible).length}
                onReport={onSceneReport}
              />
            )}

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
