/**
 * M5.5 Module C —— 空间记忆线索面板。
 *
 * 三件事：展示 AI 生成的空间锚点/视觉隐喻/记忆故事/口诀，允许用户就地改写，
 * 以及**如实标注这条线索是 AI 生成还是用户改写**。
 *
 * §七 第 3 条「不把记忆故事当知识事实」的落点：
 * - 面板顶部固定一行说明「线索是记忆辅助，不是知识定义」；
 * - 每条线索都带 `source` 徽标（AI / 用户）与 `revision`；
 * - 走了本地兜底时（`fallbackReason` 非空）明确显示原因，不假装是模型产出。
 */
import { useCallback, useEffect, useState } from 'react';
import type { CueDTO, GenerateCueResponse } from '@/types/learning';
import { InlineError, shortTime } from './LearningBits';
import type { AsyncState } from '@/state/useLearning';

export interface CuePanelProps {
  cue: AsyncState<CueDTO | null>;
  busy: string | null;
  actionError: string | null;
  onRegenerate: (hint?: string) => Promise<GenerateCueResponse | null>;
  onSave: (payload: {
    spatialAnchor?: string;
    visualMetaphor?: string;
    story?: string;
    mnemonic?: string;
    items?: string[];
    confirmed?: boolean;
  }) => Promise<CueDTO | null>;
}

/** 可编辑字段：一处定义，渲染与提交共用，避免两边漏字段。 */
const FIELDS = [
  { key: 'spatialAnchor', label: '空间位置', rows: 1 },
  { key: 'visualMetaphor', label: '视觉隐喻', rows: 2 },
  { key: 'story', label: '记忆故事', rows: 3 },
  { key: 'mnemonic', label: '记忆口诀', rows: 1 },
] as const;

type FieldKey = (typeof FIELDS)[number]['key'];

export function CuePanel({ cue, busy, actionError, onRegenerate, onSave }: CuePanelProps) {
  const [draft, setDraft] = useState<Record<FieldKey, string>>({
    spatialAnchor: '',
    visualMetaphor: '',
    story: '',
    mnemonic: '',
  });
  const [itemsText, setItemsText] = useState('');
  const [hint, setHint] = useState('');
  const [dirty, setDirty] = useState(false);
  const [fallback, setFallback] = useState<string>('');

  const data = cue.data;

  // 后端线索到达或被重新生成时同步到本地草稿；用户正在编辑（dirty）时不覆盖。
  useEffect(() => {
    if (!data || dirty) return;
    setDraft({
      spatialAnchor: data.spatialAnchor,
      visualMetaphor: data.visualMetaphor,
      story: data.story,
      mnemonic: data.mnemonic,
    });
    setItemsText(data.items.join('\n'));
  }, [data, dirty]);

  const edit = useCallback((key: FieldKey, value: string) => {
    setDraft((prev) => ({ ...prev, [key]: value }));
    setDirty(true);
  }, []);

  const regenerate = useCallback(async () => {
    const result = await onRegenerate(hint);
    setFallback(result?.fallbackReason ?? '');
    setDirty(false);
  }, [onRegenerate, hint]);

  const save = useCallback(async () => {
    const payload: Record<string, unknown> = {};
    // 只提交真正改过的字段：PATCH 语义，未改的字段不该被写一遍（会白抬 revision）。
    if (data) {
      for (const field of FIELDS) {
        if (draft[field.key] !== data[field.key]) payload[field.key] = draft[field.key];
      }
      const items = itemsText.split('\n').map((s) => s.trim()).filter(Boolean);
      if (items.join('\u0000') !== data.items.join('\u0000')) payload.items = items;
    } else {
      for (const field of FIELDS) payload[field.key] = draft[field.key];
      payload.items = itemsText.split('\n').map((s) => s.trim()).filter(Boolean);
    }
    const saved = await onSave(payload as Parameters<typeof onSave>[0]);
    if (saved) setDirty(false);
  }, [data, draft, itemsText, onSave]);

  const confirm = useCallback(async () => {
    const saved = await onSave({ confirmed: !data?.confirmed });
    if (saved) setDirty(false);
  }, [onSave, data?.confirmed]);

  if (cue.status === 'loading' && !data) {
    return <p className="learn-empty">正在读取记忆线索…</p>;
  }

  return (
    <section className="learn-cue" aria-label="空间记忆线索">
      <p className="learn-cue__disclaimer">
        线索是记忆辅助，不是知识定义。判断对错请以知识点正文与答题反馈为准。
      </p>

      {!data && cue.status !== 'loading' && (
        <div className="learn-cue__empty">
          <p className="learn-empty">这个知识点还没有记忆线索。</p>
          <button className="learn-btn" onClick={regenerate} disabled={busy === 'cue'}>
            {busy === 'cue' ? '生成中…' : '生成线索'}
          </button>
        </div>
      )}

      {data && (
        <>
          <div className="learn-cue__meta">
            <span className="learn-cue__source" data-source={data.source}>
              {data.source === 'ai' ? 'AI 生成' : '用户改写'}
            </span>
            <span className="learn-cue__rev">第 {data.revision} 版</span>
            {data.confirmed && <span className="learn-cue__ok">已确认</span>}
            {data.provider && <span className="learn-cue__prov">{data.provider}/{data.model || '—'}</span>}
            <span className="learn-cue__time">{shortTime(data.updatedAt)}</span>
          </div>

          {fallback && (
            <p className="learn-cue__fallback">本次生成走了本地兜底：{fallback}</p>
          )}

          {FIELDS.map((field) => (
            <label className="learn-field" key={field.key}>
              <span className="learn-field__label">{field.label}</span>
              <textarea
                className="learn-field__input"
                rows={field.rows}
                value={draft[field.key]}
                onChange={(e) => edit(field.key, e.target.value)}
              />
            </label>
          ))}

          <label className="learn-field">
            <span className="learn-field__label">绑定物品（每行一个）</span>
            <textarea
              className="learn-field__input"
              rows={3}
              value={itemsText}
              onChange={(e) => {
                setItemsText(e.target.value);
                setDirty(true);
              }}
            />
          </label>

          <div className="learn-cue__actions">
            <button className="learn-btn" onClick={save} disabled={!dirty || busy === 'cue'}>
              {busy === 'cue' ? '保存中…' : '保存改写'}
            </button>
            <button className="learn-btn learn-btn--ghost" onClick={confirm} disabled={busy === 'cue'}>
              {data.confirmed ? '取消确认' : '确认这条线索'}
            </button>
            <input
              className="learn-input"
              placeholder="重新生成时可给一句提示（可选）"
              value={hint}
              onChange={(e) => setHint(e.target.value)}
            />
            <button className="learn-btn learn-btn--ghost" onClick={regenerate} disabled={busy === 'cue'}>
              重新生成
            </button>
          </div>
        </>
      )}

      <InlineError message={actionError} />
    </section>
  );
}
