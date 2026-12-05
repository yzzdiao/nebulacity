import { memo, useCallback, useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import { Html } from '@react-three/drei';
import * as THREE from 'three';
import type { BuildingSpec, KnowledgeNode } from '@/types/city';
import { getGeometryPool } from '@/engine/geometries';
import { getMaterialPool } from '@/engine/materials';
import { accentOf } from '@/engine/city/buildings/shared';

interface InteriorSceneProps {
  spec: BuildingSpec;
  nodes: KnowledgeNode[];
  onSelectNode: (id: string) => void;
  activeNodeId: string | null;
}

const DIFFICULTY_COLOR: Record<KnowledgeNode['difficulty'], string> = {
  foundation: '#34e0c8',
  intermediate: '#4f9dff',
  advanced: '#8f6bff',
};

/** 中央知识展示装置：缓慢旋转的核心 + 三层轨道环 */
function KnowledgeCore({ accent }: { accent: string }) {
  const coreRef = useRef<THREE.Group>(null);
  const ringRefs = useRef<(THREE.Mesh | null)[]>([]);
  const { geo, mat } = useMemo(() => ({ geo: getGeometryPool(), mat: getMaterialPool() }), []);

  useFrame((state, delta) => {
    const t = state.clock.elapsedTime;
    if (coreRef.current) {
      coreRef.current.rotation.y += delta * 0.35;
      coreRef.current.position.y = 6.6 + Math.sin(t * 1.1) * 0.35;
    }
    ringRefs.current.forEach((ring, i) => {
      if (ring) ring.rotation.z += delta * (i % 2 === 0 ? 0.45 : -0.32);
    });
  });

  return (
    <group position={[0, 0, 0]}>
      {/* 基座 */}
      <mesh geometry={geo.cylinder} material={mat.bodyDark} position={[0, 0.6, 0]} scale={[7, 1.2, 7]} receiveShadow />
      <mesh geometry={geo.cylinder} material={mat.metal} position={[0, 1.25, 0]} scale={[5.6, 0.3, 5.6]} />
      <mesh geometry={geo.torus} material={mat.glowCyan} position={[0, 1.4, 0]} rotation={[Math.PI / 2, 0, 0]} scale={[11, 11, 11]} />

      {/* 悬浮核心 */}
      <group ref={coreRef} position={[0, 6.6, 0]}>
        <mesh geometry={geo.sphere} material={mat.glass} scale={[3.4, 4.6, 3.4]} />
        <mesh geometry={geo.cone} material={mat.glowCyan} rotation={[Math.PI, 0, 0]} position={[0, -0.4, 0]} scale={[2.2, 3.6, 2.2]} />
        <mesh geometry={geo.cone} material={mat.glowViolet} position={[0, 0.4, 0]} scale={[2.2, 3.6, 2.2]} />
        <pointLight color={accent} intensity={3.2} distance={38} decay={2} />
      </group>

      {[0, 1, 2].map((i) => (
        <mesh
          key={i}
          ref={(el) => { ringRefs.current[i] = el; }}
          geometry={geo.torus}
          material={i === 1 ? mat.glowViolet : mat.glowCyan}
          position={[0, 6.6, 0]}
          rotation={[Math.PI / 2 + i * 0.55, i * 0.4, 0]}
          scale={[9 + i * 1.8, 9 + i * 1.8, 9 + i * 1.8]}
        />
      ))}
    </group>
  );
}

/** 单个知识交互点：悬浮节点 + 标签，点击后由上层打开知识详情 */
function KnowledgePoint({
  node,
  index,
  total,
  onSelect,
  active,
}: {
  node: KnowledgeNode;
  index: number;
  total: number;
  onSelect: (id: string) => void;
  active: boolean;
}) {
  const groupRef = useRef<THREE.Group>(null);
  const color = DIFFICULTY_COLOR[node.difficulty];
  const angle = (index / total) * Math.PI * 2 - Math.PI / 2;
  const radius = 17;
  const x = Math.cos(angle) * radius;
  const z = Math.sin(angle) * radius;
  const height = 3.6 + (index % 3) * 1.1;

  useFrame((state) => {
    if (groupRef.current) {
      groupRef.current.rotation.y += 0.004;
      groupRef.current.position.y = height + Math.sin(state.clock.elapsedTime * 1.4 + index) * 0.22;
    }
  });

  const handleClick = useCallback(
    (e: { stopPropagation: () => void }) => {
      e.stopPropagation();
      onSelect(node.id);
    },
    [node.id, onSelect],
  );

  return (
    <group ref={groupRef} position={[x, height, z]} onClick={handleClick}>
      <mesh>
        <octahedronGeometry args={[1.25, 0]} />
        <meshStandardMaterial
          color={color}
          emissive={color}
          emissiveIntensity={active ? 3.2 : 1.6}
          roughness={0.25}
          metalness={0.4}
        />
      </mesh>
      <mesh rotation={[Math.PI / 2, 0, 0]}>
        <torusGeometry args={[1.85, 0.05, 8, 40]} />
        <meshBasicMaterial color={color} transparent opacity={active ? 0.95 : 0.5} depthWrite={false} />
      </mesh>
      {/* 与地面的连接束 */}
      <mesh position={[0, -height / 2, 0]}>
        <cylinderGeometry args={[0.03, 0.14, height, 6]} />
        <meshBasicMaterial color={color} transparent opacity={0.28} depthWrite={false} />
      </mesh>
      <Html center distanceFactor={26} position={[0, 2.6, 0]} zIndexRange={[4, 0]} style={{ pointerEvents: 'none' }}>
        <div className={`interior-label${active ? ' is-active' : ''}`}>{node.title}</div>
      </Html>
    </group>
  );
}

function InteriorSceneImpl({ spec, nodes, onSelectNode, activeNodeId }: InteriorSceneProps) {
  const accent = accentOf(spec);
  const { geo, mat } = useMemo(() => ({ geo: getGeometryPool(), mat: getMaterialPool() }), []);

  return (
    <group>
      <color attach="background" args={['#060911']} />
      <fogExp2 attach="fog" args={['#070b16', 0.012]} />

      <ambientLight intensity={1.25} color="#8fa8d8" />
      <directionalLight position={[18, 28, 16]} intensity={2.2} color="#dce9ff" />
      <directionalLight position={[-20, 16, -16]} intensity={1.1} color={accent} />
      <pointLight position={[-20, 10, -12]} intensity={2.4} color={accent} distance={80} />
      <pointLight position={[22, 12, 18]} intensity={1.8} color="#8f6bff" distance={80} />

      {/* 室内地板：深色底材，避免强光下过曝成纯白，突出中央核心 */}
      <mesh geometry={geo.cylinder} material={mat.bodyDark} position={[0, -0.4, 0]} scale={[46, 0.8, 46]} receiveShadow />
      <mesh geometry={geo.torus} material={mat.glowCyan} position={[0, 0.05, 0]} rotation={[Math.PI / 2, 0, 0]} scale={[46, 46, 46]} />
      <mesh geometry={geo.torus} material={mat.glowViolet} position={[0, 0.08, 0]} rotation={[Math.PI / 2, 0, 0]} scale={[66, 66, 66]} />

      {/* 环形栅格柱：外移并压低，避免正面柱子横穿中央装置视线 */}
      {Array.from({ length: 24 }, (_, i) => {
        const a = (i / 24) * Math.PI * 2;
        return (
          <mesh
            key={i}
            geometry={geo.box}
            material={mat.bodyDark}
            position={[Math.cos(a) * 28, 3.6, Math.sin(a) * 28]}
            scale={[0.6, 7.2, 0.6]}
          />
        );
      })}
      {/* 顶环取消：近景金属环会横贯画面遮挡中央装置，用地面双环定义边界已足够 */}

      <KnowledgeCore accent={accent} />

      {nodes.map((node, i) => (
        <KnowledgePoint
          key={node.id}
          node={node}
          index={i}
          total={nodes.length}
          onSelect={onSelectNode}
          active={node.id === activeNodeId}
        />
      ))}
    </group>
  );
}

export const InteriorScene = memo(InteriorSceneImpl);
