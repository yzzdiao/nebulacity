/** 前端 API 层统一出口。所有组件只从此处取 API，禁止各自写 fetch。 */
export { API_BASE_URL, ApiError, apiGet, apiWrite, invalidateApiCache } from './client';
export type { RequestOptions, WriteMethod } from './client';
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
export { getLayout, getLayoutValidation, listLayouts } from './layouts';
export {
  compareEvolutionVersions,
  detectKnowledgeChanges,
  detectLearningChanges,
  executeEvolution,
  getEvolutionHistory,
  getEvolutionRun,
  getEvolutionVersion,
  listEvolutionRuns,
  prepareEvolution,
  projectVisualStates,
  rollbackEvolution,
} from './evolution';
export {
  generateCue,
  generateQuestions,
  getCue,
  getLearningDashboard,
  getLearningSpace,
  getProgress,
  getReviewQueue,
  listAttempts,
  listProgress,
  listQuestions,
  newAttemptId,
  submitAttempt,
  updateCue,
} from './learning';
export type * from './types';
