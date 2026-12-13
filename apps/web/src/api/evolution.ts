/**
 * 世界演化 API（M5.6 后端 12 条 `/api/v1/evolution/*` 端点）。
 *
 * 与 learning API 同一套约定：读走 `apiGet`（TTL 缓存 + 并发去重），
 * 写走 `apiWrite`（不缓存、成功后清 `/api/v1/evolution` 前缀）。
 *
 * **owner 由认证身份决定**：`/prepare` 会校验 `changeSet.owner === owner`，
 * 其他写端点的 owner 完全来自 header/JWT，前端传的只是数据，不决定归属。
 * 所以变化检测需要先拿到当前 identity 的 owner 填进 `ChangeSet.owner`。
 *
 * **变化快照由调用方传入**：后端不替调用方拉「当前版本」，
 * 端点自作主张拉当前会让版本校验失去意义（与 learning 的 layoutId 同一口径）。
 */
import { apiGet, apiWrite, type RequestOptions } from './client';
import type {
  ChangeSet,
  EvolutionCompareResponse,
  EvolutionHistoryResponse,
  EvolutionRunDetail,
  EvolutionRunSummary,
  EvolutionVersionResponse,
  ExecuteEvolutionPayload,
  ExecuteEvolutionResponse,
  KnowledgeDetectionPayload,
  LearningDetectionPayload,
  RollbackPayload,
  RollbackResponse,
  VisualStatePayload,
  VisualStateResponse,
} from '@/types/evolution';

const BASE = '/api/v1/evolution';

function withQuery(base: string, params: Record<string, string | number | undefined>): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) query.set(key, String(value));
  }
  const suffix = query.toString();
  return suffix ? `${base}?${suffix}` : base;
}

/* -------------------------------- 读 -------------------------------- */

export function listEvolutionRuns(
  options?: RequestOptions & { worldId?: string; limit?: number },
): Promise<EvolutionRunSummary[]> {
  return apiGet<EvolutionRunSummary[]>(
    withQuery(`${BASE}/runs`, { worldId: options?.worldId, limit: options?.limit }),
    options,
  );
}

export function getEvolutionRun(
  runSlug: string,
  options?: RequestOptions,
): Promise<EvolutionRunDetail> {
  return apiGet<EvolutionRunDetail>(
    `${BASE}/runs/${encodeURIComponent(runSlug)}`,
    options,
  );
}

export function getEvolutionHistory(
  worldId: string,
  options?: RequestOptions,
): Promise<EvolutionHistoryResponse> {
  return apiGet<EvolutionHistoryResponse>(
    withQuery(`${BASE}/history`, { worldId }),
    options,
  );
}

export function compareEvolutionVersions(
  worldId: string,
  fromVersion: number,
  toVersion: number,
  options?: RequestOptions,
): Promise<EvolutionCompareResponse> {
  return apiGet<EvolutionCompareResponse>(
    withQuery(`${BASE}/compare`, { worldId, fromVersion, toVersion }),
    options,
  );
}

export function getEvolutionVersion(
  worldId: string,
  options?: RequestOptions,
): Promise<EvolutionVersionResponse> {
  return apiGet<EvolutionVersionResponse>(
    withQuery(`${BASE}/version`, { worldId }),
    options,
  );
}

/* ------------------------------ 变化检测 ------------------------------ */

/** 知识变化检测：纯函数，不写库。before/after 由调用方明确指定。 */
export function detectKnowledgeChanges(
  body: KnowledgeDetectionPayload,
): Promise<ChangeSet> {
  return apiWrite<ChangeSet>(`${BASE}/detect/knowledge`, 'POST', body);
}

/** 学习变化检测：只产视觉态变化，不写回学习表或图谱。 */
export function detectLearningChanges(
  body: LearningDetectionPayload,
): Promise<ChangeSet> {
  return apiWrite<ChangeSet>(`${BASE}/detect/learning`, 'POST', body);
}

/* -------------------------- 规划 / 执行 / 回滚 -------------------------- */

/** 生成计划 + 校验 + 落 detected run（幂等）。 */
export function prepareEvolution(changeSet: ChangeSet): Promise<EvolutionRunDetail> {
  return apiWrite<EvolutionRunDetail>(`${BASE}/prepare`, 'POST', changeSet);
}

/** 执行计划：单事务 CAS，baseVersion 不匹配返回 409。 */
export function executeEvolution(
  body: ExecuteEvolutionPayload,
): Promise<ExecuteEvolutionResponse> {
  return apiWrite<ExecuteEvolutionResponse>(`${BASE}/execute`, 'POST', body);
}

/**
 * 回滚到历史版本：作为新版本追加，不删历史。
 * 后端端点为 `POST /evolution/rollback?worldId=`，body 只含 targetVersion/reason。
 */
export function rollbackEvolution(
  worldId: string,
  body: RollbackPayload,
): Promise<RollbackResponse> {
  return apiWrite<RollbackResponse>(
    withQuery(`${BASE}/rollback`, { worldId }),
    'POST',
    body,
  );
}

/* ---------------------------- 视觉态投影 ---------------------------- */

/**
 * 学习进度 → 建筑视觉态投影（只读）。
 * 后端不回写 learning_progress，答错一道题不会删建筑。
 */
export function projectVisualStates(
  body: VisualStatePayload,
): Promise<VisualStateResponse> {
  return apiWrite<VisualStateResponse>(`${BASE}/visual-state`, 'POST', body);
}
