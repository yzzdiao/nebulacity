/**
 * M5.5 Module E/F/G —— 学习进度与复习安排面板。
 *
 * 显示 §三 E 的九项指标 + §三 F 的调度解释。**每个数字都带来源**：
 * 掌握度旁边标算法版本，复习间隔旁边标调度器版本，让人能追问「为什么是这个数」。
 */
import type { ProgressDTO, ReviewPlanDTO } from '@/types/learning';
import { RISK_LABEL } from '@/types/learning';
import { MasteryBar, ProgressBadge, duration, pct, shortTime } from './LearningBits';
import type { AsyncState } from '@/state/useLearning';

export interface ProgressPanelProps {
  progress: AsyncState<ProgressDTO>;
  /** 最近一次交卷得到的复习计划；没有就只显示进度里已有的安排。 */
  lastReview: ReviewPlanDTO | null;
}

/** 九项指标：一行一项，`null`/`undefined` 显示 — 而不是 0。 */
function metrics(p: ProgressDTO): Array<[string, string]> {
  return [
    ['学习状态', p.learningStatus],
    ['掌握度', pct(p.masteryScore)],
    ['掌握等级', `${p.masteryLevel} / 5`],
    ['信心水平', pct(p.confidenceLevel)],
    ['答题次数', String(p.attemptCount)],
    ['答对 / 答错', `${p.correctCount} / ${p.incorrectCount}`],
    ['正确率', pct(p.accuracy)],
    ['连续答对', String(p.correctStreak)],
    ['复习次数', `${p.reviewCount}（准时 ${p.onTimeReviews}）`],
    ['上次复习', shortTime(p.lastReviewedAt)],
    ['下次复习', shortTime(p.nextReviewAt)],
    ['复习间隔', `${p.intervalDays} 天`],
    ['难度因子', p.ease.toFixed(2)],
    ['学习时长', duration(p.learningDurationMs)],
  ];
}

export function ProgressPanel({ progress, lastReview }: ProgressPanelProps) {
  const data = progress.data;

  if (!data) {
    return <p className="learn-empty">还没有学习记录。</p>;
  }

  const plan = lastReview;

  return (
    <section className="learn-progress" aria-label="学习进度">
      <div className="learn-progress__head">
        <ProgressBadge progress={data} />
        <MasteryBar score={data.masteryScore} />
        <span className="learn-progress__score">{pct(data.masteryScore)}</span>
      </div>

      <dl className="learn-metrics">
        {metrics(data).map(([label, value]) => (
          <div className="learn-metrics__row" key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>

      {data.masteryReasons.length > 0 && (
        <>
          <h4 className="learn-h4">掌握度是怎么算的</h4>
          <ul className="learn-reasons">
            {data.masteryReasons.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
          <p className="learn-algo">算法 {data.masteryAlgorithm || '—'}</p>
        </>
      )}

      {(plan || data.reviewReasons.length > 0) && (
        <>
          <h4 className="learn-h4">下次复习是怎么定的</h4>
          {plan && (
            <p className="learn-plan">
              间隔 {plan.intervalDays} 天 · 风险 {RISK_LABEL[plan.risk]} · 优先级{' '}
              {plan.priority.toFixed(2)} · {shortTime(plan.nextReviewAt)}
            </p>
          )}
          <ul className="learn-reasons">
            {(plan?.reasons ?? data.reviewReasons).map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
          <p className="learn-algo">调度器 {plan?.schedulerVersion || data.schedulerVersion || '—'}</p>
        </>
      )}

      <p className="learn-note">
        学习时长只统计投入，不参与掌握度计算 —— 掌握度只看答题与复习表现。
      </p>
    </section>
  );
}
