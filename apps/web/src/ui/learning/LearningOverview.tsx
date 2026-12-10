/**
 * M5.5 Module G —— 城市知识状态总览。
 *
 * 三块：统计条（§三 E 九项指标的聚合）、薄弱与待复习列表（可点击定位）、
 * 城区分组（每个单元一行，五态徽标）。**所有数字都来自后端**，
 * 前端不重算掌握度、不猜风险。
 */
import { useCallback, useMemo } from 'react';
import { dispatchNavigation } from '@/navigation/navigationStore';
import type {
  DashboardResponse,
  ProgressDTO,
  ReviewQueueResponse,
  SpaceMapResponse,
} from '@/types/learning';
import { RISK_LABEL } from '@/types/learning';
import { MasteryBar, ProgressBadge, VisualBadge, duration, pct, shortTime } from './LearningBits';
import type { AsyncState } from '@/state/useLearning';

export interface LearningOverviewProps {
  space: AsyncState<SpaceMapResponse>;
  dashboard: AsyncState<DashboardResponse>;
  queue: AsyncState<ReviewQueueResponse>;
  onOpenNode: () => void;
}

/** 统计条：十项读数，缺数据时显示 —，不显示 0 冒充。 */
function StatsStrip({ stats }: { stats: SpaceMapResponse['stats'] | null }) {
  const items: Array<[string, string]> = [
    ['节点总数', stats ? String(stats.totalNodes) : '—'],
    ['已掌握', stats ? String(stats.mastered) : '—'],
    ['学习中', stats ? String(stats.learning) : '—'],
    ['未学习', stats ? String(stats.notStarted) : '—'],
    ['今日待复习', stats ? String(stats.dueToday) : '—'],
    ['已逾期', stats ? String(stats.overdue) : '—'],
    ['平均掌握', stats ? pct(stats.averageMastery) : '—'],
    ['平均信心', stats ? pct(stats.averageConfidence) : '—'],
    ['累计答题', stats ? String(stats.totalAttempts) : '—'],
    ['学习时长', stats ? duration(stats.totalDurationMs) : '—'],
  ];
  return (
    <div className="learn-stats">
      {items.map(([label, value]) => (
        <div className="learn-stats__cell" key={label}>
          <span className="learn-stats__value">{value}</span>
          <span className="learn-stats__label">{label}</span>
        </div>
      ))}
    </div>
  );
}

function ProgressRow({
  progress,
  onOpen,
}: {
  progress: ProgressDTO;
  onOpen: (nodeRef: string) => void;
}) {
  return (
    <li className="learn-row">
      <button className="learn-row__main" onClick={() => onOpen(progress.nodeRef)}>
        <span className="learn-row__title">{progress.nodeRef}</span>
        <MasteryBar score={progress.masteryScore} />
        <span className="learn-row__meta">
          {pct(progress.masteryScore)} · 答 {progress.attemptCount} · 正确率 {pct(progress.accuracy)}
        </span>
      </button>
      <ProgressBadge progress={progress} compact />
    </li>
  );
}

export function LearningOverview({ space, dashboard, queue, onOpenNode }: LearningOverviewProps) {
  const units = space.data?.units ?? [];
  const progress = space.data?.progress ?? {};
  const stats = dashboard.data?.stats ?? space.data?.stats ?? null;

  /** 按城区分组：城区单元自己 + 归属它的建筑/房间。 */
  const grouped = useMemo(() => {
    const districts = units.filter((u) => u.unitType === 'district');
    return districts.map((district) => ({
      district,
      children: units.filter((u) => u.districtId === district.districtId && u.unitType !== 'district'),
    }));
  }, [units]);

  const openNode = useCallback(
    (nodeRef: string) => {
      const unit = units.find((u) => u.nodeRefs.includes(nodeRef)) ?? units.find((u) => u.nodeRef === nodeRef);
      dispatchNavigation({
        type: 'focus-node',
        nodeRef,
        districtId: unit?.districtId ?? undefined,
        buildingId: unit?.buildingId ?? undefined,
        roomId: unit?.roomName ?? undefined,
      });
      onOpenNode();
    },
    [units, onOpenNode],
  );

  const error = space.error ?? dashboard.error ?? queue.error;

  return (
    <section className="learn-overview" aria-label="学习总览">
      <StatsStrip stats={stats} />

      {error && (
        <p className="learn-error" role="alert">
          {error}
        </p>
      )}

      {dashboard.data && dashboard.data.weakNodes.length > 0 && (
        <>
          <h3 className="learn-h3">薄弱知识点</h3>
          <ul className="learn-list">
            {dashboard.data.weakNodes.map((p) => (
              <ProgressRow key={p.nodeRef} progress={p} onOpen={openNode} />
            ))}
          </ul>
        </>
      )}

      {dashboard.data && dashboard.data.dueNodes.length > 0 && (
        <>
          <h3 className="learn-h3">待复习</h3>
          <ul className="learn-list">
            {dashboard.data.dueNodes.map((p) => (
              <ProgressRow key={p.nodeRef} progress={p} onOpen={openNode} />
            ))}
          </ul>
        </>
      )}

      {queue.data && queue.data.items.length > 0 && (
        <>
          <h3 className="learn-h3">复习队列</h3>
          <ul className="learn-list">
            {queue.data.items.map((item) => (
              <li className="learn-row" key={item.nodeRef}>
                <button className="learn-row__main" onClick={() => openNode(item.nodeRef)}>
                  <span className="learn-row__title">{item.nodeRef}</span>
                  <span className="learn-row__meta">
                    优先级 {item.priority.toFixed(2)} · {RISK_LABEL[item.risk]} ·{' '}
                    {item.daysUntil < 0 ? `逾期 ${Math.abs(item.daysUntil)} 天` : `${item.daysUntil} 天后`}
                  </span>
                  {item.reasons.length > 0 && (
                    <span className="learn-row__reason">{item.reasons[item.reasons.length - 1]}</span>
                  )}
                </button>
                <VisualBadge visual={item.daysUntil < 0 ? 'due' : 'learning'} compact />
              </li>
            ))}
          </ul>
        </>
      )}

      <h3 className="learn-h3">城市知识状态</h3>
      {grouped.length === 0 && <p className="learn-empty">还没有可学习的空间单元。</p>}
      {grouped.map(({ district, children }) => (
        <div className="learn-district" key={district.unitId}>
          <button
            className="learn-district__head"
            onClick={() => dispatchNavigation({ type: 'enter-district', districtId: district.districtId ?? district.unitId })}
          >
            <span>{district.label}</span>
            <ProgressBadge progress={progress[district.nodeRef]} compact />
          </button>
          <ul className="learn-list learn-list--tight">
            {children.map((unit) => (
              <li className="learn-row" key={unit.unitId}>
                <button
                  className="learn-row__main"
                  onClick={() => openNode(unit.nodeRef)}
                  disabled={!unit.learnable}
                >
                  <span className="learn-row__title">
                    {unit.unitType === 'room' ? `· ${unit.label}` : unit.label}
                  </span>
                  <span className="learn-row__meta">
                    {unit.nodeRefs.length > 1 ? `${unit.nodeRefs.length} 个节点` : unit.nodeRef}
                  </span>
                </button>
                <ProgressBadge progress={progress[unit.nodeRef]} compact />
              </li>
            ))}
          </ul>
        </div>
      ))}

      {dashboard.data && dashboard.data.recentMastered.length > 0 && (
        <>
          <h3 className="learn-h3">近期掌握</h3>
          <ul className="learn-list learn-list--tight">
            {dashboard.data.recentMastered.map((p) => (
              <li className="learn-row" key={p.nodeRef}>
                <span className="learn-row__title">{p.nodeRef}</span>
                <span className="learn-row__meta">
                  {pct(p.masteryScore)} · {shortTime(p.updatedAt)}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
