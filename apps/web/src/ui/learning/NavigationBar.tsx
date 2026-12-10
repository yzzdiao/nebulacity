/**
 * M5.5 Module A + B —— 导航面包屑与空间状态。
 *
 * **只读导航 store，不写学习 store**（§七 第 5 条：两态分离）。
 * 这里显示的是「你在哪」，不显示「你学得怎样」—— 掌握度在 `LearningOverview`
 * 与 `RecallPanel` 里，各走各的订阅。
 *
 * **镜头相位用独立订阅**（`useCameraPhase`）：飞行动画期间每帧都变，但只影响
 * 这一行小字，不会让面包屑重算、更不会碰 3D 场景。
 */
import { useCallback } from 'react';
import { useCameraPhase, useNavigation } from '@/navigation/useNavigation';
import { dispatchNavigation } from '@/navigation/navigationStore';
import { locationTrail } from '@/navigation/navigationState';
import type { SpaceUnit } from '@/types/learning';
import { ProgressBadge } from './LearningBits';
import type { ProgressDTO } from '@/types/learning';

const PHASE_LABEL: Record<string, string> = {
  idle: '待机',
  moving: '移动中',
  settled: '已就位',
};

export interface NavigationBarProps {
  /** 全部空间单元，用于把 id 换成可读名。 */
  units: SpaceUnit[];
  /** 进度字典，key = nodeRef。 */
  progress: Record<string, ProgressDTO>;
  /** 关闭学习面板（回到纯浏览）。 */
  onClose?: () => void;
}

/** id → 可读名。找不到就退回 id，不编造。 */
function labelFor(units: SpaceUnit[], unitId: string): string {
  const unit = units.find((u) => u.unitId === unitId);
  return unit?.label ?? unitId;
}

export function NavigationBar({ units, progress, onClose }: NavigationBarProps) {
  const nav = useNavigation();
  const phase = useCameraPhase();
  const trail = locationTrail(nav.location);

  const goBack = useCallback(() => dispatchNavigation({ type: 'back' }), []);
  const goCity = useCallback(() => dispatchNavigation({ type: 'focus-city' }), []);

  const currentRef = nav.location.nodeRef;
  const currentProgress = currentRef ? progress[currentRef] : undefined;

  return (
    <nav className="learn-nav" aria-label="空间导航">
      <div className="learn-nav__row">
        <button className="learn-nav__btn" onClick={goCity} disabled={nav.location.level === 'city'}>
          全景
        </button>
        <button className="learn-nav__btn" onClick={goBack} disabled={nav.history.length === 0}>
          返回
        </button>
        <span className="learn-nav__phase" data-phase={phase}>
          镜头 {PHASE_LABEL[phase] ?? phase}
        </span>
      </div>

      <ol className="learn-nav__trail">
        {trail.map((id, i) => (
          <li key={`${id}-${i}`}>
            {i > 0 && <span className="learn-nav__sep">›</span>}
            <span className={i === trail.length - 1 ? 'learn-nav__crumb is-current' : 'learn-nav__crumb'}>
              {labelFor(units, id)}
            </span>
          </li>
        ))}
      </ol>

      <div className="learn-nav__row learn-nav__row--status">
        <span className="learn-nav__level">{nav.location.level.toUpperCase()}</span>
        {currentProgress && <ProgressBadge progress={currentProgress} compact />}
        {nav.route.length > 0 && (
          <span className="learn-nav__route">
            路线 {nav.routeIndex + 1}/{nav.route.length}
          </span>
        )}
        {onClose && (
          <button className="learn-nav__btn learn-nav__btn--ghost" onClick={onClose}>
            收起
          </button>
        )}
      </div>
    </nav>
  );
}
