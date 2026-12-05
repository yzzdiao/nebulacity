/** 建筑 API：路径参数用 encodeURIComponent，避免 ID 注入路径。 */
import { apiGet, type RequestOptions } from './client';
import type { BuildingSpecDTO, KnowledgeNodeDTO } from './types';

export function getBuilding(
  buildingId: string,
  options?: RequestOptions,
): Promise<BuildingSpecDTO> {
  return apiGet<BuildingSpecDTO>(
    `/api/v1/buildings/${encodeURIComponent(buildingId)}`,
    options,
  );
}

/**
 * 建筑承载的知识节点，顺序即后端声明的顺序（不做二次排序）。
 *
 * 与 getBuilding 的区别：这个端点返回「这栋楼教什么」的完整清单，
 * 点楼即列出知识点时用它，省去前端按 knowledgeNodeIds 逐个请求。
 */
export function getBuildingKnowledge(
  buildingId: string,
  options?: RequestOptions,
): Promise<KnowledgeNodeDTO[]> {
  return apiGet<KnowledgeNodeDTO[]>(
    `/api/v1/buildings/${encodeURIComponent(buildingId)}/knowledge`,
    options,
  );
}
