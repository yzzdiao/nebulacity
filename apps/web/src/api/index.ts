/** 前端 API 层统一出口。所有组件只从此处取 API，禁止各自写 fetch。 */
export { API_BASE_URL, ApiError, apiGet, invalidateApiCache } from './client';
export type { RequestOptions } from './client';
export {
  isNetworkError,
  isNotFound,
  isTimeout,
  describeError,
} from './errors';
export { getBuilding, getBuildingKnowledge } from './buildings';
export { getCity, getHealth, listCities } from './cities';
export { getKnowledge, getKnowledgeRelations } from './knowledge';
export { getDistrict, getWorld } from './world';
export type * from './types';
