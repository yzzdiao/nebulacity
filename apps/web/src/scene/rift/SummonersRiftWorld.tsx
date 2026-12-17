/**
 * M5.8.2 / M5.8.3 — 隔离 Three.js 测试场景组件：SummonersRiftWorld。
 *
 * 边界（任务书 §9.4）：
 * - 不接入生产 SceneCanvas / App 路由；只由隔离测试页（/rift-test.html）挂载。
 * - 不含任何知识节点 / 业务 ID；地图是独立可替换的视觉模块。
 * - 加载失败 / 404 / 解析失败 → 显示错误层，不抛到整页（不影响其他 UI）。
 * - 卸载时 dispose geometry / material / texture，并中止未完成请求。
 * - M5.8.3：环境 GLB 通过同一 R3F 架构加载；支持按区域组织/按需显示（visibleRegions）、
 *   统一光照/色调映射，并回报真实 Draw Calls / 三角面统计（RenderMetrics）。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { OrbitControls } from '@react-three/drei';
import { RIFT_MAP_LAYOUT } from './map-layout.config';
import { checkRiftScene, type RiftSceneStats } from './riftSceneCheck';
import { createGltfParser } from './gltfLoaderFetcher';
import { setRegionVisibility } from './environmentRegions';

export type RiftLoadPhase = 'loading' | 'ready' | 'error';

export interface RiftRenderMetrics {
  /** 当前帧 Draw Calls（gl.info.render.calls，WebGLRenderer 真实统计） */
  drawCalls: number;
  /** 当前帧三角面数 */
  triangles: number;
  points: number;
  lines: number;
}

export interface RiftWorldProps {
  /** 覆盖 GLB 地址（测试/本地调试用）；默认取配置里的同源路径 */
  url?: string;
  /** 按区域显示：null/undefined = 全部显示；数组 = 仅显示这些区域（见 environmentRegions.ts） */
  visibleRegions?: readonly string[] | null;
  /** 状态回调（测试页显示 HUD / 自动化验收用） */
  onStateChange?: (state: RiftWorldState) => void;
}

export interface RiftWorldState {
  phase: RiftLoadPhase;
  error: string | null;
  stats: RiftSceneStats | null;
  messages: string[];
  metrics: RiftRenderMetrics | null;
}

/** 统计 THREE 场景（只读）。 */
export function collectRiftStats(root: THREE.Object3D): RiftSceneStats {
  let meshCount = 0;
  let vertexCount = 0;
  let namedCount = 0;
  let unprefixedObjectCount = 0;
  const materials = new Set<THREE.Material>();
  const box = new THREE.Box3();

  root.updateWorldMatrix(true, true);
  root.traverse((obj) => {
    const anyObj = obj as unknown as { name?: string; isMesh?: boolean; geometry?: THREE.BufferGeometry; material?: THREE.Material | THREE.Material[] };
    if (obj !== root) {
      if ((anyObj.name ?? '').startsWith(RIFT_MAP_LAYOUT.assets.objectPrefix)) namedCount += 1;
      else unprefixedObjectCount += 1;
    }
    if (anyObj.isMesh && anyObj.geometry) {
      meshCount += 1;
      const pos = anyObj.geometry.getAttribute('position');
      if (pos) vertexCount += pos.count;
      const mats = Array.isArray(anyObj.material) ? anyObj.material : anyObj.material ? [anyObj.material] : [];
      for (const m of mats) if (m) materials.add(m);
      const g = anyObj.geometry;
      if (!g.boundingBox) g.computeBoundingBox();
      if (g.boundingBox) box.union(g.boundingBox.clone().applyMatrix4(obj.matrixWorld));
    }
  });

  const size = box.isEmpty() ? new THREE.Vector3(0, 0, 0) : box.getSize(new THREE.Vector3());
  return {
    meshCount,
    vertexCount,
    materialCount: materials.size,
    namedCount,
    extentX: size.x,
    extentY: size.y,
    extentZ: size.z,
    unprefixedObjectCount,
  };
}

/** 释放场景内所有 GPU 资源（geometry / material 的 map 等）。 */
export function disposeObjectTree(root: THREE.Object3D | null): void {
  if (!root) return;
  root.traverse((obj) => {
    const anyObj = obj as unknown as { isMesh?: boolean; geometry?: THREE.BufferGeometry; material?: THREE.Material | THREE.Material[] };
    if (!anyObj.isMesh) return;
    anyObj.geometry?.dispose?.();
    const mats = Array.isArray(anyObj.material) ? anyObj.material : anyObj.material ? [anyObj.material] : [];
    for (const m of mats) {
      const anyMat = m as unknown as Record<string, unknown>;
      for (const key of ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'emissiveMap', 'aoMap']) {
        const tex = anyMat[key] as THREE.Texture | undefined;
        tex?.dispose?.();
      }
      m.dispose?.();
    }
  });
}

/** 内部：加载 GLB 并在场景里挂载。 */
function RiftModel({
  url,
  visibleRegions,
  onState,
}: {
  url: string;
  visibleRegions: readonly string[] | null | undefined;
  onState: (s: Omit<RiftWorldState, 'metrics'>) => void;
}) {
  const [root, setRoot] = useState<THREE.Group | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    let cancelled = false;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setRoot(null);
    onState({ phase: 'loading', error: null, stats: null, messages: [] });

    (async () => {
      try {
        const res = await fetch(url, { signal: controller.signal });
        if (!res.ok) {
          throw new Error(`GLB 请求失败：HTTP ${res.status}（${url}）`);
        }
        const buffer = await res.arrayBuffer();
        const magic = new TextDecoder().decode(new Uint8Array(buffer, 0, 4));
        if (magic !== 'glTF') {
          throw new Error(`不是合法 GLB（magic=${JSON.stringify(magic)}）`);
        }
        const parse = await createGltfParser();
        const scene = await parse(buffer);
        if (cancelled) {
          disposeObjectTree(scene);
          return;
        }
        setRoot(scene);
      } catch (err) {
        if (cancelled) return;
        const e = err as Error;
        const msg = e?.name === 'AbortError' ? '加载已取消' : (e?.message ?? String(err));
        onState({ phase: 'error', error: msg, stats: null, messages: [] });
      }
    })();

    return () => {
      cancelled = true;
      controller.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url]);

  // 场景挂载：阴影、统计、初始区域可见性；卸载时释放 GPU 资源
  useEffect(() => {
    if (!root) return;
    root.traverse((obj) => {
      const mesh = obj as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.castShadow = true;
        mesh.receiveShadow = true;
      }
    });
    const stats = collectRiftStats(root);
    const check = checkRiftScene(stats);
    if (check.scaleFix !== null) {
      root.scale.setScalar(check.scaleFix);
    }
    setRegionVisibility(root, visibleRegions);
    onState({ phase: 'ready', error: null, stats, messages: check.messages });
    return () => {
      disposeObjectTree(root);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [root]);

  // 按需显示：visibleRegions 变化时只切换环境对象可见性，不重新加载 GLB
  useEffect(() => {
    if (!root) return;
    setRegionVisibility(root, visibleRegions);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [root, visibleRegions]);

  if (!root) return null;
  return <primitive object={root} />;
}

/** 首帧渲染后采样 WebGLRenderer 真实统计（draw calls / triangles）。 */
function RenderMetrics({
  ready,
  onMetrics,
}: {
  ready: boolean;
  onMetrics: (m: RiftRenderMetrics) => void;
}) {
  const gl = useThree((s) => s.gl);
  const framesRef = useRef(0);
  const sentRef = useRef(false);
  useEffect(() => {
    framesRef.current = 0;
    sentRef.current = false;
  }, [ready]);
  useFrame(() => {
    if (!ready || sentRef.current) return;
    framesRef.current += 1;
    if (framesRef.current >= 6) {
      sentRef.current = true;
      onMetrics({
        drawCalls: gl.info.render.calls,
        triangles: gl.info.render.triangles,
        points: gl.info.render.points,
        lines: gl.info.render.lines,
      });
    }
  });
  return null;
}

function RiftSceneShell({
  url,
  ready,
  visibleRegions,
  onState,
  onMetrics,
}: {
  url: string;
  ready: boolean;
  visibleRegions: readonly string[] | null | undefined;
  onState: (s: Omit<RiftWorldState, 'metrics'>) => void;
  onMetrics: (m: RiftRenderMetrics) => void;
}) {
  const camera = useThree((s) => s.camera);
  useEffect(() => {
    camera.position.set(0, 1500, 1100);
    camera.lookAt(0, 0, 0);
  }, [camera]);
  return (
    <>
      <color attach="background" args={['#16202f']} />
      <fog attach="fog" args={['#16202f', 2000, 4600]} />
      {/* M5.8.3 环境光照：半球环境光 + 主太阳光（投影）+ 冷色补光；色调映射见 Canvas onCreated */}
      <hemisphereLight args={['#cfe0ff', '#3a3428', 0.95]} />
      <directionalLight
        position={[420, 700, 260]}
        intensity={2.3}
        color="#fff3dd"
        castShadow
        shadow-mapSize-width={1024}
        shadow-mapSize-height={1024}
        shadow-camera-left={-600}
        shadow-camera-right={600}
        shadow-camera-top={600}
        shadow-camera-bottom={-600}
        shadow-camera-near={100}
        shadow-camera-far={2400}
        shadow-bias={-0.0006}
      />
      <directionalLight position={[-320, 260, -420]} intensity={0.4} color="#9db7ff" />
      <RiftModel url={url} visibleRegions={visibleRegions} onState={onState} />
      <RenderMetrics ready={ready} onMetrics={onMetrics} />
      <OrbitControls makeDefault enableDamping />
    </>
  );
}

export function SummonersRiftWorld({ url, visibleRegions, onStateChange }: RiftWorldProps) {
  const glbUrl = url ?? RIFT_MAP_LAYOUT.assets.glbUrl;
  const [state, setState] = useState<RiftWorldState>({
    phase: 'loading',
    error: null,
    stats: null,
    messages: [],
    metrics: null,
  });

  const stateRef = useRef(state);
  stateRef.current = state;

  const handleState = useCallback(
    (s: Omit<RiftWorldState, 'metrics'>) => {
      const next: RiftWorldState = { ...s, metrics: s.phase === 'ready' ? stateRef.current.metrics : null };
      setState(next);
      onStateChange?.(next);
    },
    [onStateChange],
  );

  const handleMetrics = useCallback(
    (m: RiftRenderMetrics) => {
      const cur = stateRef.current;
      if (cur.phase !== 'ready') return;
      const next: RiftWorldState = { ...cur, metrics: m };
      setState(next);
      onStateChange?.(next);
    },
    [onStateChange],
  );

  const overlay = useMemo(() => {
    if (state.phase === 'loading') return '加载中：' + glbUrl;
    if (state.phase === 'error') return '地图加载失败（不影响其他功能）：' + state.error;
    return null;
  }, [state, glbUrl]);

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%' }}>
      <Canvas
        shadows
        camera={{ position: [0, 1500, 1100], fov: 40, near: 1, far: 9000 }}
        gl={{ antialias: true, powerPreference: 'high-performance' }}
        onCreated={({ gl }) => {
          gl.toneMapping = THREE.ACESFilmicToneMapping;
          gl.toneMappingExposure = 1.0;
          gl.outputColorSpace = THREE.SRGBColorSpace;
        }}
      >
        <RiftSceneShell
          url={glbUrl}
          ready={state.phase === 'ready'}
          visibleRegions={visibleRegions}
          onState={handleState}
          onMetrics={handleMetrics}
        />
      </Canvas>
      {overlay && (
        <div
          role="status"
          style={{
            position: 'absolute',
            left: 12,
            top: 12,
            padding: '8px 12px',
            background: state.phase === 'error' ? 'rgba(120,20,20,0.9)' : 'rgba(20,30,60,0.9)',
            color: '#fff',
            fontFamily: 'monospace',
            fontSize: 13,
            borderRadius: 6,
            maxWidth: '80%',
          }}
        >
          {overlay}
        </div>
      )}
    </div>
  );
}