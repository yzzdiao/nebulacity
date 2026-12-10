/**
 * M5.5 Module E/G —— 学习状态 hook（与导航状态严格分离）。
 *
 * **为什么不用 Context**：学习面板里有答题、线索编辑、复习队列三处独立写入，
 * 放 Context 会让「改一条线索」重渲染整个面板树。这里每个 hook 各自持有一份
 * 局部 state，写入只影响订阅它的组件。
 *
 * **不缓存业务状态到全局**：`apiGet` 已有 TTL 缓存；写请求会清掉
 * `/api/v1/learning` 前缀。这里只保存「当前这次渲染要显示的快照」。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  generateCue,
  generateQuestions,
  getCue,
  getLearningDashboard,
  getLearningSpace,
  getProgress,
  getReviewQueue,
  listQuestions,
  newAttemptId,
  submitAttempt,
  updateCue,
} from '@/api';
import { describeError } from '@/api';
import type {
  AttemptResultDTO,
  CueDTO,
  DashboardResponse,
  GenerateQuestionsPayload,
  ProgressDTO,
  QuestionDTO,
  ReviewQueueResponse,
  SpaceMapResponse,
  UpdateCuePayload,
} from '@/types/learning';

/** 统一的异步快照形状。`error` 是给人看的中文串，不是异常对象。 */
export interface AsyncState<T> {
  status: 'idle' | 'loading' | 'ready' | 'error';
  data: T | null;
  error: string | null;
}

const IDLE: AsyncState<never> = { status: 'idle', data: null, error: null };

function loading<T>(prev: T | null): AsyncState<T> {
  return { status: 'loading', data: prev, error: null };
}

function ready<T>(data: T): AsyncState<T> {
  return { status: 'ready', data, error: null };
}

function failed<T>(prev: T | null, error: unknown): AsyncState<T> {
  return { status: 'error', data: prev, error: describeError(error) };
}

/**
 * 知识空间：三层单元 + 已有进度 + 统计。
 *
 * `layoutId` 为空时不发请求（返回 idle）—— 静态城市模式下没有学习闭环，
 * 这不是错误，UI 要能区分「没开」与「加载失败」。
 */
export function useLearningSpace(layoutId: string | null): AsyncState<SpaceMapResponse> & {
  reload: () => void;
} {
  const [state, setState] = useState<AsyncState<SpaceMapResponse>>(IDLE);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    if (!layoutId) {
      setState(IDLE);
      return;
    }
    let cancelled = false;
    setState((prev) => loading(prev.data));
    getLearningSpace(layoutId, { cacheTtlMs: 0 })
      .then((data) => {
        if (!cancelled) setState(ready(data));
      })
      .catch((error: unknown) => {
        if (!cancelled) setState((prev) => failed(prev.data, error));
      });
    return () => {
      cancelled = true;
    };
  }, [layoutId, nonce]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { ...state, reload };
}

/** 学习总览 + 复习队列。两者一起取，因为「待复习」是总览的一部分。 */
export function useLearningDashboard(layoutId: string | null): {
  dashboard: AsyncState<DashboardResponse>;
  queue: AsyncState<ReviewQueueResponse>;
  reload: () => void;
} {
  const [dashboard, setDashboard] = useState<AsyncState<DashboardResponse>>(IDLE);
  const [queue, setQueue] = useState<AsyncState<ReviewQueueResponse>>(IDLE);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    if (!layoutId) {
      setDashboard(IDLE);
      setQueue(IDLE);
      return;
    }
    let cancelled = false;
    setDashboard((prev) => loading(prev.data));
    setQueue((prev) => loading(prev.data));

    getLearningDashboard(layoutId, { cacheTtlMs: 0 })
      .then((data) => {
        if (!cancelled) setDashboard(ready(data));
      })
      .catch((error: unknown) => {
        if (!cancelled) setDashboard((prev) => failed(prev.data, error));
      });

    getReviewQueue({ layoutId, limit: 20, cacheTtlMs: 0 })
      .then((data) => {
        if (!cancelled) setQueue(ready(data));
      })
      .catch((error: unknown) => {
        if (!cancelled) setQueue((prev) => failed(prev.data, error));
      });

    return () => {
      cancelled = true;
    };
  }, [layoutId, nonce]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { dashboard, queue, reload };
}

/**
 * 单个知识点的学习闭环：进度 + 线索 + 题目 + 交卷。
 *
 * 四个写动作（生成线索 / 改写线索 / 出题 / 交卷）都在这里，
 * 每个成功后**只刷新受影响的片段**，不整页重取 —— 交卷后刷新进度与题目，
 * 但不必重取线索。
 */
export function useLearningNode(nodeRef: string | null, layoutId: string | null) {
  const [progress, setProgress] = useState<AsyncState<ProgressDTO>>(IDLE);
  const [cue, setCue] = useState<AsyncState<CueDTO | null>>(IDLE);
  const [questions, setQuestions] = useState<AsyncState<QuestionDTO[]>>(IDLE);
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  /** 交卷幂等键：一次作答一个 ID，重试复用；换题才换 ID。 */
  const attemptIdRef = useRef<string>('');

  useEffect(() => {
    if (!nodeRef) {
      setProgress(IDLE);
      setCue(IDLE);
      setQuestions(IDLE);
      return;
    }
    let cancelled = false;
    setProgress((prev) => loading(prev.data));
    setCue((prev) => loading(prev.data));
    setQuestions((prev) => loading(prev.data));

    getProgress(nodeRef, { cacheTtlMs: 0 })
      .then((data) => {
        if (!cancelled) setProgress(ready(data));
      })
      .catch((error: unknown) => {
        if (!cancelled) setProgress((prev) => failed(prev.data, error));
      });

    getCue(nodeRef, { cacheTtlMs: 0 })
      .then((data) => {
        if (!cancelled) setCue(ready(data));
      })
      .catch((error: unknown) => {
        if (!cancelled) setCue((prev) => failed(prev.data, error));
      });

    listQuestions(nodeRef, { cacheTtlMs: 0 })
      .then((data) => {
        if (!cancelled) setQuestions(ready(data.items));
      })
      .catch((error: unknown) => {
        if (!cancelled) setQuestions((prev) => failed(prev.data, error));
      });

    return () => {
      cancelled = true;
    };
  }, [nodeRef]);

  const run = useCallback(
    async <T,>(label: string, task: () => Promise<T>): Promise<T | null> => {
      setBusy(label);
      setActionError(null);
      try {
        return await task();
      } catch (error) {
        setActionError(describeError(error));
        return null;
      } finally {
        setBusy(null);
      }
    },
    [],
  );

  const reloadProgress = useCallback(async () => {
    if (!nodeRef) return;
    const data = await run('progress', () => getProgress(nodeRef, { cacheTtlMs: 0 }));
    if (data) setProgress(ready(data));
  }, [nodeRef, run]);

  const regenerateCue = useCallback(
    async (hint = '') => {
      if (!nodeRef) return null;
      const result = await run('cue', () => generateCue(nodeRef, { regenerate: true, hint }));
      if (result) setCue(ready(result.cue));
      return result;
    },
    [nodeRef, run],
  );

  const saveCue = useCallback(
    async (payload: UpdateCuePayload) => {
      if (!nodeRef) return null;
      const result = await run('cue', () => updateCue(nodeRef, payload));
      if (result) setCue(ready(result));
      return result;
    },
    [nodeRef, run],
  );

  const makeQuestions = useCallback(
    async (payload: GenerateQuestionsPayload) => {
      if (!nodeRef) return null;
      const result = await run('questions', () => generateQuestions(nodeRef, payload, layoutId ?? undefined));
      if (result) setQuestions(ready(result.items));
      return result;
    },
    [nodeRef, run, layoutId],
  );

  const answer = useCallback(
    async (input: {
      questionId: string;
      answer: string;
      durationMs: number;
      confidence?: number;
    }): Promise<AttemptResultDTO | null> => {
      if (!nodeRef) return null;
      // 同一题同一作答复用同一个 attemptId：网络重试不会重复计分（§三 H）。
      if (!attemptIdRef.current) attemptIdRef.current = newAttemptId();
      const result = await run('attempt', () =>
        submitAttempt(
          {
            attemptId: attemptIdRef.current,
            nodeRef,
            questionId: input.questionId,
            answer: input.answer,
            durationMs: input.durationMs,
            confidence: input.confidence,
          },
          layoutId ?? undefined,
        ),
      );
      if (result) {
        setProgress(ready(result.progress));
        // 下一题要用新 ID，否则会被当成同一次提交重放。
        attemptIdRef.current = '';
      }
      return result;
    },
    [nodeRef, run, layoutId],
  );

  /** 切题时重置幂等键：换题必然是新的提交。 */
  const resetAttempt = useCallback(() => {
    attemptIdRef.current = '';
  }, []);

  return useMemo(
    () => ({
      progress,
      cue,
      questions,
      busy,
      actionError,
      reloadProgress,
      regenerateCue,
      saveCue,
      makeQuestions,
      answer,
      resetAttempt,
    }),
    [
      progress,
      cue,
      questions,
      busy,
      actionError,
      reloadProgress,
      regenerateCue,
      saveCue,
      makeQuestions,
      answer,
      resetAttempt,
    ],
  );
}
