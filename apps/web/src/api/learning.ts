/**
 * 学习闭环 API（M5.5 后端 12 条 `/api/v1/learning/*` 端点，Module G 消费）。
 *
 * **写请求一律走 `apiWrite`**（POST/PATCH），读请求走 `apiGet`：
 * - 读有 TTL 缓存与并发去重（切换节点时不重复打后端）；
 * - 写不缓存、不去重，且成功后清掉 `/api/v1/learning` 前缀的 GET 缓存，
 *   保证「交卷 → 立刻看进度」不会读到旧快照。
 *
 * **`attemptId` 由前端生成**（§三 H 幂等）：同 owner 内重复提交返回首次结果，
 * 所以重试是安全的。生成逻辑在 `newAttemptId()`，不用随机数而是
 * `crypto.randomUUID` 的截断 —— 避免同一毫秒内连点两次撞同一个 ID。
 */
import { apiGet, apiWrite, type RequestOptions } from './client';
import type {
  AttemptListResponse,
  AttemptResultDTO,
  CueDTO,
  DashboardResponse,
  GenerateCueResponse,
  GenerateQuestionsPayload,
  GenerateQuestionsResponse,
  ProgressDTO,
  ProgressListResponse,
  QuestionListResponse,
  ReviewQueueResponse,
  SpaceMapResponse,
  SubmitAttemptPayload,
  UpdateCuePayload,
} from '@/types/learning';

const BASE = '/api/v1/learning';

/** 交卷幂等键：36 字符 UUID 满足后端 4–128 的长度要求。 */
export function newAttemptId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  // 老浏览器兜底：时间戳 + 随机，仍然唯一到「同一用户不会重复」的程度。
  return `att-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * 城市知识空间：三层单元 + 已有进度 + 统计。
 *
 * `layoutId` 必须是 store slug（`lay-xxxxxxxxxxxx`），不是几何哈希 ——
 * 传错会 404 `layout_not_found`（M5.3 交接硬约束）。
 */
export function getLearningSpace(
  layoutId: string,
  options?: RequestOptions,
): Promise<SpaceMapResponse> {
  return apiGet<SpaceMapResponse>(
    `${BASE}/space?layoutId=${encodeURIComponent(layoutId)}`,
    options,
  );
}

/** 学习总览：统计 + 薄弱 + 待复习 + 近期掌握。 */
export function getLearningDashboard(
  layoutId: string,
  options?: RequestOptions,
): Promise<DashboardResponse> {
  return apiGet<DashboardResponse>(
    `${BASE}/dashboard?layoutId=${encodeURIComponent(layoutId)}`,
    options,
  );
}

export function listProgress(
  options?: RequestOptions & { dueOnly?: boolean; limit?: number; offset?: number },
): Promise<ProgressListResponse> {
  const query = new URLSearchParams();
  if (options?.dueOnly) query.set('dueOnly', 'true');
  if (options?.limit !== undefined) query.set('limit', String(options.limit));
  if (options?.offset !== undefined) query.set('offset', String(options.offset));
  const suffix = query.toString();
  return apiGet<ProgressListResponse>(`${BASE}/progress${suffix ? `?${suffix}` : ''}`, options);
}

/** 单节点进度。没学过返回零值快照，**不是 404**。 */
export function getProgress(nodeRef: string, options?: RequestOptions): Promise<ProgressDTO> {
  return apiGet<ProgressDTO>(`${BASE}/progress/${encodeURIComponent(nodeRef)}`, options);
}

/** 记忆线索。没生成过返回 `null`（后端 `data=null`）。 */
export function getCue(nodeRef: string, options?: RequestOptions): Promise<CueDTO | null> {
  return apiGet<CueDTO | null>(`${BASE}/cues/${encodeURIComponent(nodeRef)}`, options);
}

/**
 * 生成/重新生成线索。
 * `regenerate=false` 且已有线索时后端直接返回旧的（`generated:false`），不花配额。
 */
export function generateCue(
  nodeRef: string,
  body: { regenerate?: boolean; hint?: string } = {},
): Promise<GenerateCueResponse> {
  return apiWrite<GenerateCueResponse>(
    `${BASE}/cues/${encodeURIComponent(nodeRef)}`,
    'POST',
    body,
  );
}

/** 用户改写线索。只传要改的字段（PATCH 语义，后端用 `exclude_unset`）。 */
export function updateCue(nodeRef: string, body: UpdateCuePayload): Promise<CueDTO> {
  return apiWrite<CueDTO>(`${BASE}/cues/${encodeURIComponent(nodeRef)}`, 'PATCH', body);
}

/** 题目列表。`includeAnswer=false` 时不返回标准答案与正确选项。 */
export function listQuestions(
  nodeRef: string,
  options?: RequestOptions & { includeAnswer?: boolean },
): Promise<QuestionListResponse> {
  const query = options?.includeAnswer ? '?includeAnswer=true' : '';
  return apiGet<QuestionListResponse>(
    `${BASE}/questions/${encodeURIComponent(nodeRef)}${query}`,
    options,
  );
}

/** 出题。已有题目且 `regenerate=false` 时后端返回旧题（`generated:0`）。 */
export function generateQuestions(
  nodeRef: string,
  body: GenerateQuestionsPayload = {},
  layoutId?: string,
): Promise<GenerateQuestionsResponse> {
  const query = layoutId ? `?layoutId=${encodeURIComponent(layoutId)}` : '';
  return apiWrite<GenerateQuestionsResponse>(
    `${BASE}/questions/${encodeURIComponent(nodeRef)}${query}`,
    'POST',
    body,
  );
}

/**
 * 交卷。返回评分、掌握度变化与下次复习安排。
 *
 * 幂等：同 `attemptId` 重复调用返回首次结果（`replayed:true`），不重复计分。
 * 所以网络超时后**可以直接重试同一个 payload**，不必先生成新 ID。
 */
export function submitAttempt(
  body: SubmitAttemptPayload,
  layoutId?: string,
): Promise<AttemptResultDTO> {
  const query = layoutId ? `?layoutId=${encodeURIComponent(layoutId)}` : '';
  return apiWrite<AttemptResultDTO>(`${BASE}/attempts${query}`, 'POST', body);
}

export function listAttempts(
  options?: RequestOptions & { nodeRef?: string; limit?: number },
): Promise<AttemptListResponse> {
  const query = new URLSearchParams();
  if (options?.nodeRef) query.set('nodeRef', options.nodeRef);
  if (options?.limit !== undefined) query.set('limit', String(options.limit));
  const suffix = query.toString();
  return apiGet<AttemptListResponse>(`${BASE}/attempts${suffix ? `?${suffix}` : ''}`, options);
}

/** 复习队列：按优先级降序，附风险与入队理由。 */
export function getReviewQueue(
  options?: RequestOptions & { layoutId?: string; limit?: number },
): Promise<ReviewQueueResponse> {
  const query = new URLSearchParams();
  if (options?.layoutId) query.set('layoutId', options.layoutId);
  if (options?.limit !== undefined) query.set('limit', String(options.limit));
  const suffix = query.toString();
  return apiGet<ReviewQueueResponse>(`${BASE}/review-queue${suffix ? `?${suffix}` : ''}`, options);
}
