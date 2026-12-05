import { useCallback, useEffect, useRef, useState } from 'react';
import { useFrame, useThree } from '@react-three/fiber';
import * as THREE from 'three';

/**
 * PerfGovernor —— 画质分档与自适应降级（M2.1 重写）
 *
 * 职责拆分：
 *  - PerfGovernor（Canvas 内）：真正应用 dpr / shadowMap，按秒采样 fps 上报。
 *  - usePerfTierDecision（Canvas 外）：档位决策，带连续计数 + 冷却，避免抖动。
 *  - applyShadows：把 shadow 开关映射到正确的 three 常量（旧版误返回 NoToneMapping）。
 *
 * 四档设定：
 *   high    : DPR [1,2]     / 阴影 2048 / 后处理开 / 装饰开
 *   medium  : DPR [1,1.5]   / 阴影 1024 / 后处理开 / 装饰开
 *   low     : DPR [0.85,1]  / 阴影关   / 后处理关 / 装饰开
 *   minimal : DPR [0.75,1]  / 阴影关   / 后处理关 / 装饰关
 */
export type QualityTier = 'high' | 'medium' | 'low' | 'minimal';

export interface QualityProfile {
  tier: QualityTier;
  dpr: [number, number];
  shadows: boolean;
  shadowMapSize: number;
  postprocessing: boolean;
  decorations: boolean;
}

export const QUALITY_PROFILES: Record<QualityTier, QualityProfile> = {
  high: { tier: 'high', dpr: [1, 2], shadows: true, shadowMapSize: 2048, postprocessing: true, decorations: true },
  medium: { tier: 'medium', dpr: [1, 1.5], shadows: true, shadowMapSize: 1024, postprocessing: true, decorations: true },
  low: { tier: 'low', dpr: [0.85, 1], shadows: false, shadowMapSize: 512, postprocessing: false, decorations: true },
  minimal: { tier: 'minimal', dpr: [0.75, 1], shadows: false, shadowMapSize: 256, postprocessing: false, decorations: false },
};

/** 从高到低，供升降档索引使用 */
export const QUALITY_ORDER: QualityTier[] = ['high', 'medium', 'low', 'minimal'];

export function isQualityTier(value: string | null): value is QualityTier {
  return value === 'high' || value === 'medium' || value === 'low' || value === 'minimal';
}

/** 纯采样数据：不携带 tier，避免 Canvas 内外状态职责混淆 */
export interface PerfSample {
  fps: number;
  drawCalls: number;
  triangles: number;
}

/** HUD 收到的报告：采样 + 当前档位信息 */
export interface PerfReport extends PerfSample {
  tier: QualityTier;
  auto: boolean;
}

/**
 * 阴影开关 → 正确的 three 阴影类型。
 * 旧实现禁用时返回 THREE.NoToneMapping（色调映射常量），既不控制阴影也无调用点。
 */
export function applyShadows(enabled: boolean): THREE.ShadowMapType {
  return enabled ? THREE.PCFSoftShadowMap : THREE.BasicShadowMap;
}

/**
 * Canvas 内运行时：应用真实渲染配置 + 每秒采样。
 * 注意 onSample 用 ref 透传最新回调，避免 useFrame 闭包持有旧 tier。
 */
export function PerfGovernor({
  profile,
  onSample,
}: {
  profile: QualityProfile;
  onSample: (sample: PerfSample) => void;
}) {
  const gl = useThree((s) => s.gl);
  const setDpr = useThree((s) => s.setDpr);

  const frames = useRef(0);
  const lastTime = useRef(performance.now());
  const onSampleRef = useRef(onSample);
  onSampleRef.current = onSample;

  useEffect(() => {
    setDpr(profile.dpr);
  }, [profile.dpr, setDpr]);

  // 依赖完整 profile：low→minimal 两档 shadows 都为 false，
  // 若只依赖 profile.shadows 则 effect 不重跑，而 R3F <Canvas shadows> 会在
  // 档位切换重渲染时把 gl.shadowMap.enabled 重置为 true，造成档位声明与真实渲染不一致。
  useEffect(() => {
    gl.shadowMap.enabled = profile.shadows;
    gl.shadowMap.type = applyShadows(profile.shadows);
    gl.shadowMap.needsUpdate = true;
  }, [gl, profile]);

  // 双保险：R3F 可能在任意重渲染后重置 shadowMap.enabled，
  // 每帧校验一个布尔值开销极小，确保真实渲染状态始终跟随档位声明。
  useFrame(() => {
    if (gl.shadowMap.enabled !== profile.shadows) {
      gl.shadowMap.enabled = profile.shadows;
      gl.shadowMap.type = applyShadows(profile.shadows);
      gl.shadowMap.needsUpdate = true;
    }

    frames.current += 1;
    const now = performance.now();
    const dt = now - lastTime.current;
    if (dt < 1000) return;

    const fps = Math.round((frames.current * 1000) / dt);
    frames.current = 0;
    lastTime.current = now;

    const info = gl.info.render;
    onSampleRef.current({ fps, drawCalls: info.calls, triangles: info.triangles });
  });

  // DEV-only 取证钩子：混合真实 gl 状态与档位声明，供 CDP 验证四档真实生效
  useEffect(() => {
    if (!import.meta.env.DEV) return;
    (window as unknown as Record<string, unknown>).__NEBULA_PERF__ = {
      tier: profile.tier,
      dpr: gl.getPixelRatio(),
      requestedDpr: profile.dpr,
      shadowsEnabled: gl.shadowMap.enabled,
      shadowType: gl.shadowMap.type,
      shadowMapSize: profile.shadowMapSize,
      postprocessing: profile.postprocessing,
      decorations: profile.decorations,
    };
  }, [gl, profile]);

  return null;
}

/**
 * Canvas 外档位决策 hook。
 * 防抖三件套：连续两次 <40 才降档、连续三次 >58 才升档、切换后 5 秒冷却。
 * 手动 forceTier 时完全跳过自动决策（关闭自动调整）。
 */
export function usePerfTierDecision(
  forceTier: QualityTier | null,
  onPerf: (report: PerfReport) => void,
) {
  const [autoTier, setAutoTier] = useState<QualityTier>(() => {
    const coarse = typeof window !== 'undefined' && window.matchMedia('(pointer: coarse)').matches;
    return coarse ? 'medium' : 'high';
  });

  const tier = forceTier ?? autoTier;
  const profile = QUALITY_PROFILES[tier];

  const lowStreak = useRef(0);
  const highStreak = useRef(0);
  const lastShift = useRef(0);

  // 回调与档位用 ref 透传，handleSample 引用保持稳定
  const tierRef = useRef(tier);
  tierRef.current = tier;
  const forceRef = useRef(forceTier);
  forceRef.current = forceTier;
  const onPerfRef = useRef(onPerf);
  onPerfRef.current = onPerf;

  const handleSample = useCallback((sample: PerfSample) => {
    onPerfRef.current({ ...sample, tier: tierRef.current, auto: forceRef.current == null });

    if (forceRef.current != null) return;

    const now = performance.now();
    if (now - lastShift.current < 5000) return;

    if (sample.fps < 40) {
      lowStreak.current += 1;
      highStreak.current = 0;
      if (lowStreak.current >= 2) {
        lowStreak.current = 0;
        setAutoTier((prev) => {
          const i = QUALITY_ORDER.indexOf(prev);
          const next = i < QUALITY_ORDER.length - 1 ? QUALITY_ORDER[i + 1] : prev;
          return next;
        });
        lastShift.current = now;
      }
    } else if (sample.fps > 58) {
      highStreak.current += 1;
      lowStreak.current = 0;
      if (highStreak.current >= 3) {
        highStreak.current = 0;
        setAutoTier((prev) => {
          const i = QUALITY_ORDER.indexOf(prev);
          return i > 0 ? QUALITY_ORDER[i - 1] : prev;
        });
        lastShift.current = now;
      }
    } else {
      lowStreak.current = 0;
      highStreak.current = 0;
    }
  }, []);

  return { tier, profile, handleSample };
}
