/**
 * M5.5 Module D —— 主动回忆面板。
 *
 * 流程：选题型 → 出题 → 作答 → 交卷 → 看维度反馈与下次复习安排。
 *
 * §三 D 的三条硬要求在这里的落点：
 * 1. **AI 评分必须有标准答案、评分维度、关键知识点、证据依据、反馈建议** ——
 *    交卷后五样全部展示，缺哪样后端就不该返回成功（前端也不省略）。
 * 2. **不能只让 LLM 随意返回一个分数** —— 分数由后端按 rubric 权重算，
 *    前端只展示 `verdicts[]` 与 `capped`，不自己算总分。
 * 3. 支持看答案、看解析、追问、错题回顾 —— 「看答案」是交卷后才解锁的按钮，
 *    交卷前 `correctOption` 恒为 null（后端已剥）。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type {
  AttemptResultDTO,
  GenerateQuestionsPayload,
  QuestionDTO,
  QuestionType,
} from '@/types/learning';
import { QUESTION_TYPE_LABEL, VERDICT_LABEL } from '@/types/learning';
import { InlineError, MasteryBar, pct, shortTime } from './LearningBits';
import type { AsyncState } from '@/state/useLearning';

export interface RecallPanelProps {
  questions: AsyncState<QuestionDTO[]>;
  busy: string | null;
  actionError: string | null;
  onGenerate: (payload: GenerateQuestionsPayload) => Promise<unknown>;
  onSubmit: (input: {
    questionId: string;
    answer: string;
    durationMs: number;
    confidence?: number;
  }) => Promise<AttemptResultDTO | null>;
  /** 切题时重置幂等键，避免下一题复用上一次的 attemptId。 */
  onResetAttempt: () => void;
}

/** 默认出题配置：三题型各一题，覆盖「记忆 / 原理 / 应用」三个层次。 */
const DEFAULT_TYPES: QuestionType[] = ['short-answer', 'explain-principle', 'apply-scenario'];

export function RecallPanel({
  questions,
  busy,
  actionError,
  onGenerate,
  onSubmit,
  onResetAttempt,
}: RecallPanelProps) {
  const items = questions.data ?? [];
  const [index, setIndex] = useState(0);
  const [answer, setAnswer] = useState('');
  const [result, setResult] = useState<AttemptResultDTO | null>(null);
  const [showReference, setShowReference] = useState(false);
  const [types, setTypes] = useState<QuestionType[]>(DEFAULT_TYPES);
  const [perType, setPerType] = useState(1);
  const startedAt = useRef<number>(Date.now());

  const current = items[index] ?? null;

  // 换题：清空作答与结果，重置计时与幂等键。
  useEffect(() => {
    setAnswer('');
    setResult(null);
    setShowReference(false);
    startedAt.current = Date.now();
    onResetAttempt();
  }, [current?.questionId, onResetAttempt]);

  // 题目被重新生成后索引可能越界。
  useEffect(() => {
    if (index >= items.length && items.length > 0) setIndex(0);
  }, [items.length, index]);

  const toggleType = useCallback((type: QuestionType) => {
    setTypes((prev) => (prev.includes(type) ? prev.filter((t) => t !== type) : [...prev, type]));
  }, []);

  const generate = useCallback(async () => {
    await onGenerate({
      questionTypes: types.length > 0 ? types : undefined,
      perType,
      regenerate: true,
    });
    setIndex(0);
  }, [onGenerate, types, perType]);

  const submit = useCallback(async () => {
    if (!current) return;
    const payload = {
      questionId: current.questionId,
      answer,
      durationMs: Math.max(0, Date.now() - startedAt.current),
    };
    const r = await onSubmit(payload);
    if (r) {
      setResult(r);
      setShowReference(false);
    }
  }, [current, answer, onSubmit]);

  const isChoice = current?.questionType === 'multiple-choice';
  const canSubmit = useMemo(
    () => Boolean(current) && (isChoice ? answer.trim().length > 0 : answer.trim().length > 0),
    [current, isChoice, answer],
  );

  return (
    <section className="learn-recall" aria-label="主动回忆">
      <div className="learn-recall__toolbar">
        <span className="learn-recall__count">
          {items.length > 0 ? `${index + 1} / ${items.length}` : '暂无题目'}
        </span>
        <button
          className="learn-btn learn-btn--ghost"
          onClick={() => setIndex((i) => Math.max(0, i - 1))}
          disabled={index === 0}
        >
          上一题
        </button>
        <button
          className="learn-btn learn-btn--ghost"
          onClick={() => setIndex((i) => Math.min(items.length - 1, i + 1))}
          disabled={index >= items.length - 1}
        >
          下一题
        </button>
      </div>

      <details className="learn-recall__gen">
        <summary>出题设置</summary>
        <div className="learn-recall__types">
          {(Object.keys(QUESTION_TYPE_LABEL) as QuestionType[]).map((type) => (
            <label className="learn-chip" key={type} data-on={types.includes(type) ? 'true' : undefined}>
              <input type="checkbox" checked={types.includes(type)} onChange={() => toggleType(type)} />
              {QUESTION_TYPE_LABEL[type]}
            </label>
          ))}
        </div>
        <div className="learn-recall__row">
          <label className="learn-field learn-field--inline">
            <span className="learn-field__label">每题型题数</span>
            <input
              className="learn-input learn-input--num"
              type="number"
              min={1}
              max={3}
              value={perType}
              onChange={(e) => setPerType(Math.max(1, Math.min(3, Number(e.target.value) || 1)))}
            />
          </label>
          <button className="learn-btn" onClick={generate} disabled={busy === 'questions'}>
            {busy === 'questions' ? '生成中…' : '生成题目'}
          </button>
        </div>
      </details>

      {!current && questions.status !== 'loading' && (
        <p className="learn-empty">还没有题目。先点「生成题目」。</p>
      )}

      {current && (
        <>
          <div className="learn-recall__prompt">
            <span className="learn-recall__type">{QUESTION_TYPE_LABEL[current.questionType]}</span>
            <span className="learn-recall__diff">难度 {current.difficulty}/5</span>
            <p>{current.prompt}</p>
          </div>

          {isChoice && current.options.length > 0 ? (
            <div className="learn-options">
              {current.options.map((opt) => (
                <label className="learn-option" key={opt.key} data-on={answer === opt.key ? 'true' : undefined}>
                  <input
                    type="radio"
                    name={`q-${current.questionId}`}
                    value={opt.key}
                    checked={answer === opt.key}
                    onChange={() => setAnswer(opt.key)}
                    disabled={Boolean(result)}
                  />
                  <span className="learn-option__key">{opt.key}</span>
                  <span>{opt.text}</span>
                </label>
              ))}
            </div>
          ) : (
            <label className="learn-field">
              <span className="learn-field__label">你的回答</span>
              <textarea
                className="learn-field__input"
                rows={5}
                value={answer}
                placeholder="先不看答案，用自己的话写出来。"
                onChange={(e) => setAnswer(e.target.value)}
                disabled={Boolean(result)}
              />
            </label>
          )}

          <div className="learn-recall__actions">
            <button className="learn-btn" onClick={submit} disabled={!canSubmit || busy === 'attempt'}>
              {busy === 'attempt' ? '评分中…' : result ? '再答一次' : '提交作答'}
            </button>
            {result && (
              <button
                className="learn-btn learn-btn--ghost"
                onClick={() => setShowReference((v) => !v)}
              >
                {showReference ? '收起标准答案' : '查看标准答案'}
              </button>
            )}
            {result && (
              <button
                className="learn-btn learn-btn--ghost"
                onClick={() => {
                  setResult(null);
                  setAnswer('');
                  startedAt.current = Date.now();
                  onResetAttempt();
                }}
              >
                重做本题
              </button>
            )}
          </div>

          {result && (
            <div className="learn-result" data-passed={result.passed ? 'true' : 'false'}>
              <div className="learn-result__head">
                <span className="learn-result__score">{pct(result.score)}</span>
                <span className="learn-result__verdict">{result.passed ? '通过' : '未通过'}</span>
                {result.capped && <span className="learn-result__capped">必中维度缺失 · 已封顶</span>}
                {result.replayed && <span className="learn-result__replay">幂等重放 · 未重复计分</span>}
              </div>

              <ul className="learn-dims">
                {result.verdicts.map((v) => (
                  <li className="learn-dim" key={v.key} data-verdict={v.verdict}>
                    <span className="learn-dim__label">{v.label}</span>
                    <span className="learn-dim__verdict">{VERDICT_LABEL[v.verdict]}</span>
                    <span className="learn-dim__weight">权重 {pct(v.weight)}</span>
                    {v.mustHit && <span className="learn-dim__must">必中</span>}
                    {v.evidence && <span className="learn-dim__evidence">「{v.evidence}」</span>}
                  </li>
                ))}
              </ul>

              {result.mustHitMissed.length > 0 && (
                <p className="learn-result__missed">
                  未达成的必中维度：{result.mustHitMissed.join('、')}
                </p>
              )}

              {result.feedback && <p className="learn-result__feedback">{result.feedback}</p>}
              {result.followUp.length > 0 && (
                <ul className="learn-result__follow">
                  {result.followUp.map((f, i) => (
                    <li key={i}>{f}</li>
                  ))}
                </ul>
              )}

              {showReference && (
                <div className="learn-result__ref">
                  <div className="learn-field__label">标准答案</div>
                  <p>{result.referenceAnswer || '（后端未返回标准答案）'}</p>
                  {result.explanation && (
                    <>
                      <div className="learn-field__label">解析</div>
                      <p>{result.explanation}</p>
                    </>
                  )}
                </div>
              )}

              <div className="learn-result__progress">
                <div className="learn-result__row">
                  <span>掌握度</span>
                  <MasteryBar score={result.masteryAfter} />
                  <span>
                    {pct(result.masteryBefore)} → {pct(result.masteryAfter)}
                  </span>
                </div>
                <div className="learn-result__row">
                  <span>下次复习</span>
                  <span>
                    {shortTime(result.review.nextReviewAt)} · 间隔 {result.review.intervalDays} 天
                  </span>
                </div>
                {result.review.reasons.length > 0 && (
                  <ul className="learn-result__reasons">
                    {result.review.reasons.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}
        </>
      )}

      <InlineError message={actionError} />
    </section>
  );
}
