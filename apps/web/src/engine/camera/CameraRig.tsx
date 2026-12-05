import { useEffect, useRef, type RefObject } from 'react';
import { useFrame, useThree } from '@react-three/fiber';
import * as THREE from 'three';
import type { CameraCommand } from '@/types/city';

/** OrbitControls 的结构契约（用最小字段描述，CameraRig 不依赖 drei 的完整类型） */
export interface ControlsLike {
  target: THREE.Vector3;
  enabled: boolean;
  autoRotate: boolean;
  update: () => void;
}

interface CameraRigProps {
  command: CameraCommand | null;
  controlsRef: RefObject<ControlsLike | null>;
  autoRotate: boolean;
  duration?: number;
}

const easeInOutCubic = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

/**
 * CameraRig —— 命令式镜头导演。
 *
 * 关键设计：命令带单调递增 seq。连续点击时新命令覆盖旧命令，
 * 动画从「当前相机位置」重新起算，因此可以任意打断，不会跳回起点。
 * 动画期间禁用 OrbitControls；结束后恢复控制与 autoRotate 偏好。
 */
export function CameraRig({ command, controlsRef, autoRotate, duration = 1.05 }: CameraRigProps) {
  const camera = useThree((s) => s.camera);
  const fromPos = useRef(new THREE.Vector3());
  const fromTarget = useRef(new THREE.Vector3());
  const toPos = useRef(new THREE.Vector3());
  const toTarget = useRef(new THREE.Vector3());
  const progress = useRef(1);
  const activeSeq = useRef(-1);

  useEffect(() => {
    if (!command || command.seq === activeSeq.current) return;
    activeSeq.current = command.seq;

    const controls = controlsRef.current;
    fromPos.current.copy(camera.position);
    if (controls) {
      fromTarget.current.copy(controls.target);
      controls.enabled = false;
      controls.autoRotate = false;
    } else {
      fromTarget.current.set(0, 62, 0);
    }

    toPos.current.set(...command.position);
    toTarget.current.set(...command.target);
    progress.current = 0;
  }, [command, camera, controlsRef]);

  // 静止状态下跟随外部 autoRotate 偏好（进入室内时关闭）
  useEffect(() => {
    const controls = controlsRef.current;
    if (controls && progress.current >= 1) controls.autoRotate = autoRotate;
  }, [autoRotate, controlsRef]);

  useFrame((_, delta) => {
    const controls = controlsRef.current;

    // DEV-only 可观测钩子：供 CDP 验证脚本读取真实相机位置，不参与业务逻辑
    if (import.meta.env.DEV) {
      (window as unknown as Record<string, unknown>).__NEBULA_CAMERA__ = {
        position: camera.position.toArray(),
        target: controls ? controls.target.toArray() : null,
        seq: activeSeq.current,
        animating: progress.current < 1,
      };
    }

    if (progress.current >= 1) return;

    progress.current = Math.min(1, progress.current + delta / duration);
    const t = easeInOutCubic(progress.current);
    camera.position.lerpVectors(fromPos.current, toPos.current, t);

    if (controls) {
      controls.target.lerpVectors(fromTarget.current, toTarget.current, t);
      controls.update();
    } else {
      camera.lookAt(toTarget.current);
    }

    if (progress.current >= 1 && controls) {
      controls.enabled = true;
      controls.autoRotate = autoRotate;
    }
  });

  return null;
}
