/**
 * M5.6 World Evolution Engine 的前端类型契约（Module 5.6.6 消费）。
 *
 * **权威来源**：`backend/app/evolution/schemas.py`。所有字段按后端
 * `CamelModel`（alias_generator=to_camel）的 camelCase 出站形状声明，
 * 不是照 Python 的 snake_case 猜的。
 *
 * **硬边界**（M5.6 §一 / §四）：
 *  - 知识变化驱动**结构**变化；学习状态变化**只驱动视觉态**，答错一道题永不删建筑。
 *  - `entityType` 里 `visual` 只用于学习态投影，绝不进结构装配。
 *  - 所有 `entityId` 是后端稳定 ID（`sd-`/`sb-`/`sr-`/`evo-`），
 *    **不是 Three.js UUID**；渲染层只按它做 key 复用。
 */

export const EVOLUTION_SCHEMA_VERSION = 'm5.6.0';

/** 与后端 `VISUAL_LEARNING_STATES` 五态一致（M5.6 扩展 M5.5 的三态）。 */
export const VISUAL_LEARNING_STATES = [
  'not-started',
  'learning',
  'mastered',
  'weak',
  'due',
] as const;

export type VisualLearningState = (typeof VISUAL_LEARNING_STATES)[number];

export type EvolutionEntityType =
  | 'district'
  | 'building'
  | 'room'
  | 'anchor'
  | 'route'
  | 'visual';

export type EvolutionOperationKind =
  | 'CREATE'
  | 'UPDATE'
  | 'DELETE'
  | 'RELINK'
  | 'REPOSITION'
  | 'VISUAL_STATE_UPDATE';

export type EvolutionRunStatus =
  | 'detected'
  | 'planned'
  | 'validated'
  | 'running'
  | 'applied'
  | 'rolled_back'
  | 'failed';

export type EvolutionHistoryAction = 'evolve' | 'rollback';
export type EvolutionChangeSource = 'knowledge' | 'learning';

/** 一条语义变化（检测产物）。 */
export interface ChangeItem {
  source: EvolutionChangeSource;
  entityType: EvolutionEntityType;
  entityId: string;
  operation: EvolutionOperationKind;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
  reason: string;
  evidence: string[];
}

/** 一次检测的完整变化集。 */
export interface ChangeSet {
  owner: string;
  worldId: string;
  baseVersion: number;
  graphId: string;
  baseGraphVersion: number;
  targetGraphVersion: number;
  changes: ChangeItem[];
  checksum: string;
  detectorVersion: string;
  learningDetectorVersion: string;
  generatedAt: string;
}

/** 演化计划里的一条指令，seq 从 1 连续。 */
export interface EvolutionOperation {
  seq: number;
  entityType: EvolutionEntityType;
  entityId: string;
  operation: EvolutionOperationKind;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
  source: EvolutionChangeSource;
  reason: string;
}

export interface EvolutionPlan {
  owner: string;
  worldId: string;
  baseVersion: number;
  targetVersion: number;
  operations: EvolutionOperation[];
  changeChecksum: string;
  plannerVersion: string;
  generatedAt: string;
}

export interface PlanValidationIssue {
  severity: 'error' | 'warning';
  code: string;
  message: string;
  seq?: number | null;
}

export interface PlanValidationReport {
  valid: boolean;
  issues: PlanValidationIssue[];
}

export interface EvolutionRunSummary {
  runSlug: string;
  owner: string;
  worldId: string;
  baseVersion: number;
  targetVersion: number;
  status: EvolutionRunStatus;
  idempotencyKey: string;
  operationCount: number;
  errorCode?: string | null;
  errorMessage?: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface EvolutionRunDetail {
  run: EvolutionRunSummary;
  changeSet?: ChangeSet | null;
  plan?: EvolutionPlan | null;
  operations: EvolutionOperation[];
}

export interface EvolutionHistoryItem {
  owner: string;
  worldId: string;
  previousVersion: number;
  currentVersion: number;
  runSlug: string;
  action: EvolutionHistoryAction;
  executedOperationCount: number;
  snapshotDigest: string;
  executionStatus: string;
  reason: string;
  createdAt: string;
}

export interface EvolutionHistoryResponse {
  items: EvolutionHistoryItem[];
  total: number;
  worldId: string;
}

export interface EvolutionCompareItem {
  entityType: EvolutionEntityType;
  entityId: string;
  operation: EvolutionOperationKind;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
}

export interface EvolutionCompareResponse {
  owner: string;
  worldId: string;
  fromVersion: number;
  toVersion: number;
  items: EvolutionCompareItem[];
  total: number;
}

export interface EvolutionVersionResponse {
  worldId: string;
  version: number;
  owner: string;
}

/* ------------------------------- 入参 ------------------------------- */

export interface KnowledgeDetectionPayload {
  worldId: string;
  graphId?: string;
  beforeGraph?: Record<string, unknown> | null;
  afterGraph?: Record<string, unknown> | null;
  beforeLayout?: Record<string, unknown> | null;
  afterLayout?: Record<string, unknown> | null;
  baseVersion?: number;
  baseGraphVersion?: number;
  targetGraphVersion?: number;
}

export interface LearningDetectionPayload {
  worldId: string;
  before?: Array<Record<string, unknown>>;
  after?: Array<Record<string, unknown>>;
  traceIndex?: Record<string, string>;
  baseVersion?: number;
  graphId?: string;
}

export interface VisualStatePayload {
  worldId: string;
  traceIndex?: Record<string, string>;
  progress?: Array<Record<string, unknown>>;
}

export interface ExecuteEvolutionPayload {
  runSlug: string;
  baseVersion: number;
}

export interface ExecuteEvolutionResponse {
  run: EvolutionRunSummary;
  appliedOperations: number;
  targetVersion: number;
  replayed: boolean;
}

export interface RollbackPayload {
  targetVersion: number;
  reason?: string;
}

export interface RollbackResponse {
  run: EvolutionRunSummary;
  fromVersion: number;
  toVersion: number;
  restoredOperations: number;
  replayed: boolean;
}

/* --------------------------- 视觉态投影 --------------------------- */

/** 后端只读投影：学习进度 → 建筑视觉态，不写回任何学习/图谱表。 */
export interface VisualStateItem {
  nodeRef: string;
  buildingId: string;
  learningStatus: string;
  visualState: VisualLearningState;
  masteryScore: number;
  due: boolean;
}

export interface VisualStateResponse {
  owner: string;
  worldId: string;
  version: number;
  items: VisualStateItem[];
  schemaVersion: string;
}
