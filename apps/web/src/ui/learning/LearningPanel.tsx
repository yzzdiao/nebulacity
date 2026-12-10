/**
 * M5.5 Module G —— 学习闭环主面板（容器）。
 *
 * **职责边界**：只做「取数 + 分派 + 组合」，不含任何业务算法。
 * 掌握度、复习间隔、评分全部在后端；这里算的只有「显示哪一个 tab」。
 *
 * **两个 store 严格分离**：
 * - 导航状态走 `navigationStore`（旁路订阅，不碰 React Context）；
 * - 学习数据走 `useLearning*` hooks（每个面板各自订阅）。
 * 交卷不会让导航栏重渲染，转镜头也不会让答题面板重算。
 *
 * **没有 layoutId 时**：显示「未接入」而不是报错 —— 静态城市模式本来就没有
 * 学习闭环，这不是失败。
 */
import { useCallback, useMemo, useState } from 'react';
import { useLearningDashboard, useLearningNode, useLearningSpace } from '@/state/useLearning';
import { useNavigation } from '@/navigation/useNavigation';
import { dispatchNavigation } from '@/navigation/navigationStore';
import type { AttemptResultDTO } from '@/types/learning';
import { NavigationBar } from './NavigationBar';
import { LearningOverview } from './LearningOverview';
import { CuePanel } from './CuePanel';
import { RecallPanel } from './RecallPanel';
import { ProgressPanel } from './ProgressPanel';

type Tab = 'overview' | 'node' | 'recall' | 'progress';

const TAB_LABEL: Record<Tab, string> = {
  overview: '城市状态',
  node: '记忆线索',
  recall: '主动回忆',
  progress: '进度与复习',
};

export interface LearningPanelProps {
  /** store slug（`lay-xxxxxxxxxxxx`）；null = 未接入学习闭环。 */
  layoutId: string | null;
  onClose: () => void;
}

export function LearningPanel({ layoutId, onClose }: LearningPanelProps) {
  const nav = useNavigation();
  const space = useLearningSpace(layoutId);
  const { dashboard, queue, reload: reloadDashboard } = useLearningDashboard(layoutId);

  const activeNodeRef = nav.location.nodeRef ?? null;
  const node = useLearningNode(activeNodeRef, layoutId);

  const [tab, setTab] = useState<Tab>('overview');
  const [lastReview, setLastReview] = useState<AttemptResultDTO['review'] | null>(null);

  // 概览自己带 units，定位与归属由它派发；容器只负责切 tab。
  const openNode = useCallback(() => {
    setTab('node');
    setLastReview(null);
  }, []);

  const handleSubmit = useCallback(
    async (input: { questionId: string; answer: string; durationMs: number; confidence?: number }) => {
      const result = await node.answer(input);
      if (result) {
        setLastReview(result.review);
        // 交卷改了掌握度与复习计划，总览与队列都要跟着变。
        reloadDashboard();
        space.reload();
      }
      return result;
    },
    [node, reloadDashboard, space],
  );

  const units = space.data?.units ?? [];
  const progress = space.data?.progress ?? {};

  const body = useMemo(() => {
    if (!layoutId) {
      return (
        <p className="learn-empty">
          当前是静态城市模式，没有接入学习闭环。用 <code>?layout=lay-xxxxxxxxxxxx</code> 打开一个已生成的布局即可。
        </p>
      );
    }
    if (tab === 'overview') {
      return (
        <LearningOverview space={space} dashboard={dashboard} queue={queue} onOpenNode={openNode} />
      );
    }
    if (!activeNodeRef) {
      return <p className="learn-empty">先在「城市状态」里选一个知识点。</p>;
    }
    if (tab === 'node') {
      return (
        <CuePanel
          cue={node.cue}
          busy={node.busy}
          actionError={node.actionError}
          onRegenerate={node.regenerateCue}
          onSave={node.saveCue}
        />
      );
    }
    if (tab === 'recall') {
      return (
        <RecallPanel
          questions={node.questions}
          busy={node.busy}
          actionError={node.actionError}
          onGenerate={node.makeQuestions}
          onSubmit={handleSubmit}
          onResetAttempt={node.resetAttempt}
        />
      );
    }
    return <ProgressPanel progress={node.progress} lastReview={lastReview} />;
  }, [layoutId, tab, activeNodeRef, space, dashboard, queue, node, lastReview, openNode, handleSubmit]);

  return (
    <aside className="learn-panel hud-panel" aria-label="学习闭环">
      <header className="learn-panel__head">
        <span className="learn-panel__title">LEARNING LOOP</span>
        <button className="inspector__close" onClick={onClose} aria-label="关闭学习面板">
          ×
        </button>
      </header>

      <NavigationBar units={units} progress={progress} />

      <div className="learn-tabs" role="tablist">
        {(Object.keys(TAB_LABEL) as Tab[]).map((key) => (
          <button
            key={key}
            role="tab"
            aria-selected={tab === key}
            className="learn-tab"
            data-on={tab === key ? 'true' : undefined}
            onClick={() => setTab(key)}
          >
            {TAB_LABEL[key]}
          </button>
        ))}
      </div>

      <div className="learn-panel__body">{body}</div>

      {activeNodeRef && (
        <footer className="learn-panel__foot">
          <button
            className="learn-btn learn-btn--ghost"
            onClick={() => dispatchNavigation({ type: 'focus-node', nodeRef: activeNodeRef })}
          >
            定位到此处
          </button>
          <span className="learn-panel__ref">{activeNodeRef}</span>
        </footer>
      )}
    </aside>
  );
}
