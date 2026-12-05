/**
 * 城区与世界聚合 API：对应后端 /districts/{id} 与 /cities/{id}/world。
 *
 * 为什么把两者放同一个文件：它们都是「比单个资源更宽」的读模型，
 * 消费方通常是首屏与概览面板；与 cities.ts（列表/详情）、buildings.ts、
 * knowledge.ts（单资源详情）在职责上区分得开。
 */
import { apiGet, type RequestOptions } from './client';
import type { DistrictBundleDTO, DistrictId, WorldDataDTO } from './types';

/** 城区详情：元信息 + 该区全部建筑。 */
export function getDistrict(
  districtId: DistrictId | string,
  options?: RequestOptions,
): Promise<DistrictBundleDTO> {
  return apiGet<DistrictBundleDTO>(
    `/api/v1/districts/${encodeURIComponent(districtId)}`,
    options,
  );
}

/**
 * 世界聚合快照。
 *
 * 使用建议：首屏或需要「建筑 + 知识 + 关系」三者同时到位的视图才用它；
 * 只要一个区块的数据就用更窄的端点。整包约 33 楼 + 72 节点 + 69 条边，
 * 体积不小，别在每次交互里重复拉。
 */
export function getWorld(
  cityId: string,
  options?: RequestOptions,
): Promise<WorldDataDTO> {
  return apiGet<WorldDataDTO>(
    `/api/v1/cities/${encodeURIComponent(cityId)}/world`,
    options,
  );
}
