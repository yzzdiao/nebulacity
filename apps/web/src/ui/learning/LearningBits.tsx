/**
 * M5.5 Module G —— 学习面板的共享视觉件。
 *
 * **唯一职责**：把 `learningVisual()` 算出的五态映射成 class 与标签。
 * 所有学习面板都从这里取视觉状态，不允许各自写 `if (status === 'mastered')` ——
 * §三 G「视觉状态必须与真实学习状态对应」靠这一处集中保证。
 */
import type { LearningVisual, ProgressDTO } from '@/types/learning';
import { LEARNING_VISUAL_LABEL, learningVisual } from '@/types/learning';

/** 五态 → class 后缀。CSS 里用 `.learn-state--mastered` 之类选择。 */
export function visualClass(visual: LearningVisual): string {
  return `learn-state learn-state--${visual}`;
}

export function VisualBadge({
  visual,
  compact = false,
}: {
  visual: LearningVisual;
  compact?: boolean;
}) {
  return (
    <span className={visualClass(visual)} data-compact={compact ? 'true' : undefined}>
      {LEARNING_VISUAL_LABEL[visual]}
    </span>
  );
}

/** 从进度直接出徽标：省得每个调用点都先算一遍 visual。 */
export function ProgressBadge({
  progress,
  compact = false,
}: {
  progress: Pick<ProgressDTO, 'learningStatus' | 'masteryScore' | 'nextReviewAt'> | undefined;
  compact?: boolean;
}) {
  return <VisualBadge visual={learningVisual(progress)} compact={compact} />;
}

/** 掌握度条：宽度即真实 `masteryScore`，不四舍五入到整十，避免「0.79 显示成 80%」。 */
export function MasteryBar({ score }: { score: number }) {
  const clamped = Math.max(0, Math.min(1, score));
  return (
    <div className="learn-meter" role="meter" aria-valuemin={0} aria-valuemax={1} aria-valuenow={clamped}>
      <div className="learn-meter__fill" style={{ width: `${(clamped * 100).toFixed(1)}%` }} />
    </div>
  );
}

/** 百分比：保留一位小数。整数时不带 `.0`。 */
export function pct(value: number): string {
  const n = Math.max(0, Math.min(1, value)) * 100;
  return `${Number.isInteger(n) ? n : n.toFixed(1)}%`;
}

/** 把毫秒读成「1h 23m」或「45s」，用于学习时长（只展示，不参与掌握度）。 */
export function duration(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 0) return '0s';
  const total = Math.round(ms / 1000);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m ${seconds}s`;
  return `${seconds}s`;
}

/** ISO 时间 → `MM-DD HH:mm`；解析失败原样返回，不显示 Invalid Date。 */
export function shortTime(iso: string | null): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())} ${pad(parsed.getHours())}:${pad(parsed.getMinutes())}`;
}

/** 统一的错误条：不吞错，也不弹窗打断。 */
export function InlineError({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p className="learn-error" role="alert">
      {message}
    </p>
  );
}
