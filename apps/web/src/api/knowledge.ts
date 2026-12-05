/** 知识节点 API：路径参数用 encodeURIComponent。 */
import { apiGet, type RequestOptions } from './client';
import type { KnowledgeNodeDTO, KnowledgeRelationDTO } from './types';

export function getKnowledge(
  knowledgeId: string,
  options?: RequestOptions,
): Promise<KnowledgeNodeDTO> {
  return apiGet<KnowledgeNodeDTO>(
    `/api/v1/knowledge/${encodeURIComponent(knowledgeId)}`,
    options,
  );
}

/**
 * 某节点的全部关联边（出边 + 入边）。
 *
 * 注意入边方向：如果只渲染出边，用户看不到「哪些知识点以我为前置」，
 * 而这恰恰是面试复习时最该优先巩固的部分。
 */
export function getKnowledgeRelations(
  knowledgeId: string,
  options?: RequestOptions,
): Promise<KnowledgeRelationDTO[]> {
  return apiGet<KnowledgeRelationDTO[]>(
    `/api/v1/knowledge/${encodeURIComponent(knowledgeId)}/relations`,
    options,
  );
}
