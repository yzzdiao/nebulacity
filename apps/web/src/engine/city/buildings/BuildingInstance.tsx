import { memo, useCallback, useRef } from 'react';
import type { ThreeEvent } from '@react-three/fiber';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import type { BuildingKind, BuildingSpec, Emphasis } from '@/types/city';
import { KnowledgeTower } from './KnowledgeTower';
import { ResearchBuilding } from './ResearchBuilding';
import { DataCenter } from './DataCenter';
import { ResidentialTower } from './ResidentialTower';
import { EnergyCore } from './EnergyCore';
import { accentOf } from './shared';

/** 组件注册表：kind -> 渲染组件。新增建筑类型只需在此登记。 */
const REGISTRY: Record<BuildingKind, React.ComponentType<{ spec: BuildingSpec; accent: string }>> = {
  'knowledge-tower': KnowledgeTower,
  'research-building': ResearchBuilding,
  'data-center': DataCenter,
  'residential-tower': ResidentialTower,
  'energy-core': EnergyCore,
};

export interface BuildingInstanceProps {
  spec: BuildingSpec;
  /** selected = 当前精确选中；district = 所属城区被聚焦 */
  emphasis: Emphasis;
  onSelect: (id: string) => void;
  /**
   * 业务 ID（M5.4 §三D）。装配层渲染时传 `sb-xxx`；
   * 旧静态城市不传，`userData.buildingId` 仍然是唯一锚点，行为不变。
   */
  businessId?: string;
  /** 业务城区 ID（M5.4 的 `sd-xxx`），与 `spec.districtId` 不是同一套命名。 */
  businessDistrictId?: string;
}

/**
 * 单个建筑实例：定位、旋转、点击拾取、选中/分区高亮。
 * 高亮采用「地面能量光圈 + 上升扫描环 + 轮廓描边」组合，不只是改颜色。
 */
function BuildingInstanceImpl({ spec, emphasis, onSelect, businessId, businessDistrictId }: BuildingInstanceProps) {
  const Component = REGISTRY[spec.kind];
  const accent = accentOf(spec);
  const selected = emphasis === 'selected';
  const inDistrict = emphasis === 'district';
  const scanRef = useRef<THREE.Group>(null);

  const handleClick = useCallback(
    (event: ThreeEvent<MouseEvent>) => {
      event.stopPropagation();
      onSelect(spec.id);
    },
    [onSelect, spec.id],
  );

  const handleOver = useCallback((event: ThreeEvent<PointerEvent>) => {
    event.stopPropagation();
    document.body.style.cursor = 'pointer';
  }, []);

  const handleOut = useCallback(() => {
    document.body.style.cursor = 'default';
  }, []);

  // 扫描环沿建筑高度循环上升
  useFrame((state) => {
    if (!scanRef.current || !selected) return;
    const t = (state.clock.elapsedTime * 0.42) % 1;
    scanRef.current.position.y = 1 + t * spec.height;
    const s = spec.footprint.width * (1.15 + t * 0.25);
    scanRef.current.scale.set(s, 1, spec.footprint.depth * (1.15 + t * 0.25) / spec.footprint.width);
    const mats = scanRef.current.children;
    mats.forEach((child) => {
      const mesh = child as THREE.Mesh;
      const m = mesh.material as THREE.MeshBasicMaterial;
      m.opacity = 0.75 * (1 - t);
    });
  });

  const haloOpacity = selected ? 0.9 : inDistrict ? 0.45 : 0;

  return (
    <group
      position={[spec.position[0], 0, spec.position[1]]}
      rotation={[0, spec.rotationY, 0]}
      onClick={handleClick}
      onPointerOver={handleOver}
      onPointerOut={handleOut}
      userData={{
        buildingId: spec.id,
        kind: spec.kind,
        // 装配层用：业务 ID 贯穿点击（§三F）。旧静态城市不传 businessId，
        // `resolvePick` 会跳过它，行为与 M2 完全一致。
        ...(businessId
          ? { businessId, entityType: 'building' as const, districtId: businessDistrictId ?? null }
          : {}),
      }}
    >
      <Component spec={spec} accent={accent} />

      {/* 分区聚焦：柔和地面底盘 */}
      {inDistrict && (
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.1, 0]}>
          <circleGeometry args={[Math.max(spec.footprint.width, spec.footprint.depth) * 0.85, 48]} />
          <meshBasicMaterial color={accent} transparent opacity={0.1} depthWrite={false} side={THREE.DoubleSide} />
        </mesh>
      )}

      {(selected || inDistrict) && (
        <group position={[0, 0.14, 0]}>
          {/* 双层地面能量光圈 */}
          <mesh rotation={[-Math.PI / 2, 0, 0]} scale={[spec.footprint.width * 2.4, spec.footprint.depth * 2.4, 1]}>
            <ringGeometry args={[0.42, 0.5, 64]} />
            <meshBasicMaterial color={accent} transparent opacity={haloOpacity} side={THREE.DoubleSide} depthWrite={false} />
          </mesh>
          <mesh rotation={[-Math.PI / 2, 0, 0]} scale={[spec.footprint.width * 3.0, spec.footprint.depth * 3.0, 1]}>
            <ringGeometry args={[0.47, 0.5, 64]} />
            <meshBasicMaterial color={accent} transparent opacity={haloOpacity * 0.4} side={THREE.DoubleSide} depthWrite={false} />
          </mesh>
        </group>
      )}

      {/* 选中：能量扫描环沿塔身上升 */}
      {selected && (
        <group ref={scanRef} position={[0, 1, 0]}>
          <mesh rotation={[Math.PI / 2, 0, 0]}>
            <torusGeometry args={[1, 0.028, 8, 48]} />
            <meshBasicMaterial color={accent} transparent opacity={0.7} depthWrite={false} />
          </mesh>
          <mesh rotation={[Math.PI / 2, 0, 0]} scale={[1.18, 1.18, 1]}>
            <torusGeometry args={[1, 0.012, 8, 48]} />
            <meshBasicMaterial color="#ffffff" transparent opacity={0.5} depthWrite={false} />
          </mesh>
        </group>
      )}
    </group>
  );
}

export const BuildingInstance = memo(BuildingInstanceImpl);
