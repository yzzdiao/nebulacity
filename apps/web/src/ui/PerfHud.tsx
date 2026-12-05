import { useSyncExternalStore } from 'react';
import { getPerfSnapshot, subscribePerf } from '@/engine/perf/perfStore';
import type { QualityTier } from '@/engine/perf/PerfGovernor';

const TIER_LABEL: Record<QualityTier, string> = {
  high: 'HIGH',
  medium: 'MEDIUM',
  low: 'LOW',
  minimal: 'MINIMAL',
};

/** 档位短标签：四个首字母必须互不相同，否则 medium/minimal 都是 M 无法区分 */
const TIER_SHORT: Record<QualityTier, string> = {
  high: 'H',
  medium: 'M',
  low: 'L',
  minimal: 'MIN',
};

export interface PerfHudProps {
  mode: 'city' | 'interior';
  buildingCount: number;
  tier: QualityTier;
  auto: boolean;
  onTierChange: (tier: QualityTier | null) => void;
}

const TIERS: QualityTier[] = ['high', 'medium', 'low', 'minimal'];

/**
 * PerfHud —— 唯一的性能数据订阅者（M2.1 隔离）
 *
 * 只有本组件用 useSyncExternalStore 订阅高频采样，App/SceneCanvas/其他 HUD
 * 完全不因每秒上报而重渲染。手动档位切换是低频业务操作，走 props 回调。
 */
export function PerfHud({ mode, buildingCount, tier, auto, onTierChange }: PerfHudProps) {
  const perf = useSyncExternalStore(subscribePerf, getPerfSnapshot, getPerfSnapshot);
  const fpsGood = perf.fps >= 50;
  const fpsWarn = perf.fps < 32;

  return (
    <div className="hud-panel hud-status">
      <span className="hud-status__item">
        MODE
        <b className="hud-status__value">{mode === 'interior' ? 'INTERIOR' : 'CITY'}</b>
      </span>
      <span className="hud-status__item">
        FPS
        <b className="hud-status__value" data-good={fpsGood} data-warn={fpsWarn}>
          {perf.fps || '--'}
        </b>
      </span>
      <span className="hud-status__item hud-status__item--tier">
        TIER
        <b className="hud-status__value">{TIER_LABEL[perf.tier] ?? perf.tier}</b>
        <span className="hud-tier-switch" role="group" aria-label="画质档位">
          <button
            type="button"
            className={auto ? 'is-active' : ''}
            onClick={() => onTierChange(null)}
            title="自动画质"
          >
            AUTO
          </button>
          {TIERS.map((t) => (
            <button
              type="button"
              key={t}
              data-tier={t}
              className={!auto && tier === t ? 'is-active' : ''}
              onClick={() => onTierChange(t)}
              title={TIER_LABEL[t]}
            >
              {TIER_SHORT[t]}
            </button>
          ))}
        </span>
      </span>
      <span className="hud-status__item">
        DRAW
        <b className="hud-status__value">{perf.drawCalls || '--'}</b>
      </span>
      <span className="hud-status__item">
        TRIS
        <b className="hud-status__value">{perf.triangles ? `${Math.round(perf.triangles / 1000)}K` : '--'}</b>
      </span>
      <span className="hud-status__item">
        OBJ
        <b className="hud-status__value">{buildingCount}</b>
      </span>
    </div>
  );
}
