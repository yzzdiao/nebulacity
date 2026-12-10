/**
 * Module F 的组件侧 —— 装配模式的城市内容（M5.4 §三F）。
 *
 * **与 `engine/city/*` 的分工**：
 *  - `engine/city/*` 是 M2 的静态城市（吃 `BuildingSpec[]`），不感知 Layout。
 *  - 本文件吃 `RenderSceneData`（装配层产物），把 `SceneObject` 转成旧组件
 *    需要的 `BuildingSpec`，因此**没有第二套建筑几何**。
 *
 * **三条不发请求的铁律**（§三F）落在这里：
 *  1. 组件全部是纯渲染，数据从 props 来，`loader` 只在挂载时把状态读进 state。
 *  2. `useFrame` 里只有材质动画，没有任何 IO。
 *  3. 点击统一走 `userData.businessId`，不在这里查 API。
 */
import { memo, useCallback, useMemo } from 'react';
import * as THREE from 'three';
import { useFrame } from '@react-three/fiber';

import { BuildingInstance } from '@/engine/city/buildings/BuildingInstance';
import { getGeometryPool } from '@/engine/geometries';
import { getMaterialPool } from '@/engine/materials';
import { CityPlatform } from '@/engine/environment/CityPlatform';
import { accentOfSceneObject, sceneObjectToBuildingSpec } from '@/engine/scene/buildingSpec';
import type { SceneObject } from '@/scene/objectRegistry';
import type { RenderSceneData } from '@/scene/assembly';
import type { Emphasis } from '@/types/city';

export interface AssembledCityProps {
  data: RenderSceneData;
  /** 选中建筑的业务 ID（`sb-xxx`），用于计算 emphasis。 */
  selectedId: string | null;
  /** 被聚焦城区的业务 ID（`sd-xxx`）。 */
  focusedDistrictId: string | null;
  onSelect: (businessId: string) => void;
  /** 是否渲染地面平台。装配层已含 `proc.env.platform` 对象时关掉，避免双地面。 */
  showPlatform?: boolean;
}

/** 装配出来的建筑（含 hero 光圈）。 */
function AssembledBuildings({ data, selectedId, focusedDistrictId, onSelect }: AssembledCityProps) {
  const buildings = useMemo(
    () => data.objects.filter((o) => o.entityType === 'building'),
    [data],
  );

  const specs = useMemo(
    () =>
      buildings.map((obj) => ({
        obj,
        spec: sceneObjectToBuildingSpec(obj),
        accent: accentOfSceneObject(obj),
      })),
    [buildings],
  );

  const handleSelect = useCallback((id: string) => onSelect(id), [onSelect]);

  return (
    <group name="assembled-buildings">
      {specs.map(({ obj, spec, accent }) => {
        const emphasis: Emphasis =
          obj.entityId === selectedId
            ? 'selected'
            : focusedDistrictId && obj.districtId === focusedDistrictId
              ? 'district'
              : 'none';
        return (
          <group key={obj.sceneObjectId} visible={obj.visible}>
            <BuildingInstance
              spec={{ ...spec }}
              emphasis={emphasis}
              onSelect={handleSelect}
              businessId={obj.entityId}
              businessDistrictId={obj.districtId}
            />
            {obj.renderParams.isHero === true && <HeroHalo accent={accent} obj={obj} />}
          </group>
        );
      })}
    </group>
  );
}

/**
 * hero 建筑的地面光环。
 *
 * 用共享几何池的 `ring`，材质 **每条路一个**（`meshBasicMaterial` 顶点少、
 * 不吃光照，但仍要按 accent 分色）—— 这里刻意 `useMemo` 按 accent 缓存，
 * 同一 accent 的 hero 共用一份材质，避免每栋楼新建。
 */
const heroMaterialCache = new Map<string, THREE.MeshBasicMaterial>();

function heroMaterial(accent: string): THREE.MeshBasicMaterial {
  let mat = heroMaterialCache.get(accent);
  if (!mat) {
    mat = new THREE.MeshBasicMaterial({
      color: accent,
      transparent: true,
      opacity: 0.22,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    heroMaterialCache.set(accent, mat);
  }
  return mat;
}

/** 释放 hero 材质缓存（场景卸载时调用，避免热重载累积）。 */
export function disposeHeroMaterials(): void {
  heroMaterialCache.forEach((m) => m.dispose());
  heroMaterialCache.clear();
}

function HeroHaloImpl({ accent, obj }: { accent: string; obj: SceneObject }) {
  const geo = getGeometryPool();
  const width = typeof obj.renderParams.width === 'number' ? obj.renderParams.width : 18;
  const depth = typeof obj.renderParams.depth === 'number' ? obj.renderParams.depth : 18;
  return (
    <mesh
      geometry={geo.ring}
      material={heroMaterial(accent)}
      position={[obj.transform.position[0], obj.transform.position[1] + 0.16, obj.transform.position[2]]}
      rotation={[-Math.PI / 2, 0, 0]}
      scale={[width * 1.6, depth * 1.6, 1]}
    />
  );
}

const HeroHalo = memo(HeroHaloImpl);

/**
 * 装配出来的道路。
 *
 * M5.3 给的是折线 `points[]`，这里每条路建一个 ribbon 几何。
 * **不是 InstancedMesh**：每条路点数与宽度都不同，实例化省不了 draw call
 * 反而增加矩阵组装成本。超过 200 条路时才值得换方案 —— 记为已知扩展点。
 */
function AssembledRoutes({ data }: { data: RenderSceneData }) {
  const routes = useMemo(() => data.objects.filter((o) => o.entityType === 'route'), [data]);

  const meshes = useMemo(() => {
    const mat = getMaterialPool();
    return routes.map((obj) => {
      const points = obj.renderParams.points;
      const list = Array.isArray(points) ? (points as Array<{ x: number; y: number; z: number }>) : [];
      const width = typeof obj.renderParams.width === 'number' ? obj.renderParams.width : 1.2;
      const geometry = ribbonGeometry(list, width);
      const accent = accentOfSceneObject(obj);
      return { obj, geometry, accent, fallbackMaterial: mat.ground };
    });
  }, [routes]);

  return (
    <group name="assembled-routes">
      {meshes.map(({ obj, geometry, accent, fallbackMaterial }) =>
        geometry ? (
          <mesh key={obj.sceneObjectId} geometry={geometry} visible={obj.visible}>
            <meshStandardMaterial
              color={accent}
              emissive={accent}
              emissiveIntensity={1.4}
              roughness={0.45}
              metalness={0.2}
              transparent
              opacity={0.72}
            />
          </mesh>
        ) : (
          // 只有一个点（退化路）时给一个小圆点，不画零面积几何。
          <mesh
            key={obj.sceneObjectId}
            geometry={getGeometryPool().sphere}
            material={fallbackMaterial}
            position={obj.transform.position}
            scale={0.6}
          />
        ),
      )}
    </group>
  );
}

/**
 * 折线 → 贴地 ribbon。
 *
 * 手工构造 BufferGeometry 而不是用 `TubeGeometry`：路是**平的**，
 * 管子会有厚度并吃掉地面阴影；ribbon 只有两个三角形/段，顶点数少一半。
 * 返回 `null` 表示点数不足两段（退化路），调用方走圆点兜底。
 */
function ribbonGeometry(points: Array<{ x: number; y: number; z: number }>, width: number): THREE.BufferGeometry | null {
  if (points.length < 2) return null;
  const positions: number[] = [];
  const indices: number[] = [];
  const half = Math.max(0.05, width / 2);

  for (let i = 0; i < points.length; i += 1) {
    const cur = points[i];
    const prev = points[Math.max(0, i - 1)];
    const next = points[Math.min(points.length - 1, i + 1)];
    const dx = next.x - prev.x;
    const dz = next.z - prev.z;
    const len = Math.hypot(dx, dz) || 1;
    // 平面法向：路沿 (dx,dz) 走，横向就是 (-dz, dx)。
    const nx = (-dz / len) * half;
    const nz = (dx / len) * half;
    positions.push(cur.x + nx, cur.y, cur.z + nz, cur.x - nx, cur.y, cur.z - nz);
    if (i < points.length - 1) {
      const a = i * 2;
      indices.push(a, a + 1, a + 2, a + 1, a + 3, a + 2);
    }
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}

/** 城区地面圆盘。颜色取城区对象里的 accent，半径取 `renderParams.radius`。 */
function AssembledDistricts({ data }: { data: RenderSceneData }) {
  const districts = useMemo(() => data.objects.filter((o) => o.entityType === 'district'), [data]);
  const geo = getGeometryPool();

  return (
    <group name="assembled-districts">
      {districts.map((obj) => {
        const radius = typeof obj.renderParams.radius === 'number' ? obj.renderParams.radius : 40;
        const accent = accentOfSceneObject(obj);
        return (
          <group key={obj.sceneObjectId} position={obj.transform.position}>
            <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.06, 0]} scale={[radius * 2, radius * 2, 1]}>
              <ringGeometry args={[0.42, 0.5, 64]} />
              <meshBasicMaterial
                color={accent}
                transparent
                opacity={0.14}
                side={THREE.DoubleSide}
                depthWrite={false}
              />
            </mesh>
            <mesh
              geometry={geo.ring}
              rotation={[-Math.PI / 2, 0, 0]}
              position={[0, 0.04, 0]}
              scale={[radius * 2, radius * 2, 1]}
            >
              <meshBasicMaterial
                color={accent}
                transparent
                opacity={0.05}
                side={THREE.DoubleSide}
                depthWrite={false}
              />
            </mesh>
          </group>
        );
      })}
    </group>
  );
}

/**
 * 主题色呼吸：让 glow 材质有微弱脉动，证明「主题真的作用到渲染」。
 *
 * **在 `useFrame` 里只改材质属性，不发请求、不 setState。**
 * 强度上限压到 1.08 倍 —— 脉动是为了让静态画面不呆板，不是为了抢视线。
 */
function ThemeBreath({ data }: { data: RenderSceneData }) {
  const pool = getMaterialPool();
  const signatures = useMemo(
    () => data.objects.map((o) => accentOfSceneObject(o)).sort().join('|'),
    [data],
  );

  useFrame((state) => {
    const t = state.clock.elapsedTime;
    const k = 1 + Math.sin(t * 0.7) * 0.04;
    const glows = [pool.glowBlue, pool.glowCyan, pool.glowViolet, pool.glowAmber];
    glows.forEach((m, i) => {
      // 每个槽位相位错开，避免四色同频闪成一片。
      const phase = 1 + Math.sin(t * 0.7 + i * 1.3) * 0.04;
      m.emissiveIntensity = (m.userData.baseIntensity ?? (m.userData.baseIntensity = m.emissiveIntensity)) * phase * k;
    });
  });

  // signatures 只为了让主题变化时重挂 useFrame 闭包（不改材质基准值）。
  void signatures;
  return null;
}

/** 装配模式的城市整体。 */
export function AssembledCity(props: AssembledCityProps) {
  const { data, showPlatform = true } = props;
  return (
    <group name="assembled-city">
      {showPlatform && <CityPlatform />}
      <AssembledDistricts data={data} />
      <AssembledRoutes data={data} />
      <AssembledBuildings {...props} />
      <ThemeBreath data={data} />
    </group>
  );
}
