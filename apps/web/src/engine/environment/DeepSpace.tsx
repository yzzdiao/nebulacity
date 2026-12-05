import { useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';

/**
 * 深空背景：三层
 *  1. StarField：20000 点，单 draw call，自定义 shader 圆点
 *  2. NebulaCloud：4 张 600–1000u 的柔光 sprite（第一版过大糊满天空，已收小、降不透明度）
 *  3. DistantPlanet：两颗远景行星 + 环，建立纵深与尺度参照
 */
export function DeepSpace() {
  const starsRef = useRef<THREE.Points>(null);

  const geometry = useMemo(() => {
    const count = 20000;
    const positions = new Float32Array(count * 3);
    const colors = new Float32Array(count * 3);
    const sizes = new Float32Array(count);

    const palette = [
      new THREE.Color('#ffffff'),
      new THREE.Color('#d6e4ff'),
      new THREE.Color('#9fbcff'),
      new THREE.Color('#a68bff'),
      new THREE.Color('#7fe6d6'),
    ];

    for (let i = 0; i < count; i += 1) {
      const r = 1200 + Math.random() * 2000;
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      positions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      positions[i * 3 + 1] = r * Math.cos(phi) * 0.72;
      positions[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);

      const c = palette[Math.floor(Math.random() * palette.length)];
      const bright = 0.3 + Math.random() * 0.7;
      colors[i * 3] = c.r * bright;
      colors[i * 3 + 1] = c.g * bright;
      colors[i * 3 + 2] = c.b * bright;
      sizes[i] = 1.4 + Math.random() * 4.2;
    }

    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    g.setAttribute('aColor', new THREE.BufferAttribute(colors, 3));
    g.setAttribute('aSize', new THREE.BufferAttribute(sizes, 1));
    return g;
  }, []);

  const starMaterial = useMemo(
    () =>
      new THREE.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        uniforms: {
          uPixelRatio: { value: Math.min(window.devicePixelRatio, 2) },
        },
        vertexShader: /* glsl */ `
          attribute float aSize;
          attribute vec3 aColor;
          varying vec3 vColor;
          uniform float uPixelRatio;
          void main() {
            vColor = aColor;
            vec4 mv = modelViewMatrix * vec4(position, 1.0);
            gl_Position = projectionMatrix * mv;
            gl_PointSize = aSize * uPixelRatio * (420.0 / max(-mv.z, 1.0));
          }
        `,
        fragmentShader: /* glsl */ `
          varying vec3 vColor;
          void main() {
            vec2 uv = gl_PointCoord - 0.5;
            float d = length(uv);
            if (d > 0.5) discard;
            float alpha = smoothstep(0.5, 0.06, d);
            gl_FragColor = vec4(vColor, alpha);
          }
        `,
      }),
    [],
  );

  useFrame((state) => {
    if (starsRef.current) starsRef.current.rotation.y = state.clock.elapsedTime * 0.0035;
  });

  return (
    <group>
      <points ref={starsRef} geometry={geometry} material={starMaterial} frustumCulled={false} />
      <NebulaCloud />
      <DistantPlanet position={[-1500, 460, -2200]} radius={420} color="#1d2b4d" ring="#4f9dff" />
      <DistantPlanet position={[2100, 720, -1800]} radius={170} color="#4a2020" ring="#ff8a5c" />
    </group>
  );
}

function DistantPlanet({
  position,
  radius,
  color,
  ring,
}: {
  position: [number, number, number];
  radius: number;
  color: string;
  ring: string;
}) {
  const groupRef = useRef<THREE.Group>(null);
  useFrame((state) => {
    if (groupRef.current) groupRef.current.rotation.y = state.clock.elapsedTime * 0.008;
  });

  // 程序化气态行星纹理：纬度条带 + 细噪点，避免纯色球在近距离糊成一块色板
  const texture = useMemo(() => {
    const w = 512;
    const h = 256;
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d')!;
    const base = new THREE.Color(color);
    ctx.fillStyle = `#${base.getHexString()}`;
    ctx.fillRect(0, 0, w, h);

    let seed = color.length * 9301 + radius;
    const rnd = () => {
      seed = (seed * 9301 + 49297) % 233280;
      return seed / 233280;
    };

    // 气态条带：按纬度叠加明暗带
    for (let y = 0; y < h; y += 1) {
      const band = Math.sin(y * 0.09) * 0.5 + Math.sin(y * 0.031 + 1.7) * 0.32 + (rnd() - 0.5) * 0.12;
      const shade = 0.72 + band * 0.32;
      const c = base.clone().multiplyScalar(shade);
      ctx.fillStyle = `rgba(${Math.round(c.r * 255)},${Math.round(c.g * 255)},${Math.round(c.b * 255)},0.55)`;
      ctx.fillRect(0, y, w, 1);
    }
    // 大红斑式的局部涡旋
    for (let i = 0; i < 5; i += 1) {
      const x = rnd() * w;
      const y = h * (0.3 + rnd() * 0.4);
      const rw = 18 + rnd() * 46;
      const rh = 4 + rnd() * 9;
      ctx.beginPath();
      ctx.ellipse(x, y, rw, rh, 0, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(255,255,255,${0.04 + rnd() * 0.08})`;
      ctx.fill();
    }

    const tex = new THREE.CanvasTexture(canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.wrapS = THREE.RepeatWrapping;
    return tex;
  }, [color, radius]);

  return (
    <group ref={groupRef} position={position} rotation={[0.22, 0, 0.18]}>
      <mesh>
        <sphereGeometry args={[radius, 48, 32]} />
        <meshStandardMaterial map={texture} color="#ffffff" roughness={0.95} metalness={0.1} />
      </mesh>
      {/* FrontSide：相机万一贴近也只渲染外表面，不会糊成满屏色块 */}
      <mesh scale={1.045}>
        <sphereGeometry args={[radius, 40, 26]} />
        <meshBasicMaterial color={ring} transparent opacity={0.1} side={THREE.FrontSide} depthWrite={false} />
      </mesh>
      <mesh rotation={[Math.PI / 2 - 0.26, 0, 0.16]}>
        <ringGeometry args={[radius * 1.4, radius * 1.72, 96]} />
        <meshBasicMaterial color={ring} transparent opacity={0.18} side={THREE.DoubleSide} depthWrite={false} />
      </mesh>
    </group>
  );
}

/** 星云：缩小到 600–1000u，并压低不透明度，只作为天空的冷暖色块 */
function NebulaCloud() {
  const texture = useMemo(() => {
    const size = 256;
    const canvas = document.createElement('canvas');
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext('2d')!;
    const grad = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    grad.addColorStop(0, 'rgba(255,255,255,0.8)');
    grad.addColorStop(0.35, 'rgba(255,255,255,0.2)');
    grad.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, size, size);
    const tex = new THREE.CanvasTexture(canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    return tex;
  }, []);

  const clouds = useMemo(
    () =>
      [
        { pos: [-1000, 900, -3200] as const, size: 900, color: '#3d2a8f', opacity: 0.11 },
        { pos: [1300, 260, -3000] as const, size: 780, color: '#12457a', opacity: 0.1 },
        { pos: [200, 1500, -3400] as const, size: 950, color: '#5c1f6b', opacity: 0.07 },
        { pos: [-1600, -260, -2800] as const, size: 700, color: '#123a6b', opacity: 0.08 },
      ] as const,
    [],
  );

  return (
    <group>
      {clouds.map((c, i) => (
        <sprite key={`neb-${i}`} position={[c.pos[0], c.pos[1], c.pos[2]]} scale={[c.size, c.size * 0.7, 1]}>
          <spriteMaterial
            map={texture}
            color={c.color}
            transparent
            opacity={c.opacity}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </sprite>
      ))}
    </group>
  );
}
