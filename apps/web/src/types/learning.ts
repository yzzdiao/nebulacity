/**
 * M5.5 Learning Loop 的前端类型契约（Module G 消费）。
 *
 * **权威来源**：`backend/app/learning/dto.py`。字段名已用后端
 * `model_fields.keys()` 实测导出（2026-12-10），不是凭记忆写的。
 * 后端 DTO 全部继承 `CamelModel`（`alias_generator=to_camel`），
 * 所以出站 JSON 一律 camelCase —— 这里也照 camelCase 声明。
 *
 * **不引入后端 dataclass 概念**：`RubricEvaluation` / `MasteryResult` /
 * `ReviewPlan` 是 Python dataclass，前端只消费它们被 DTO 包装后的形状。
 *
 * **视觉语义与业务状态严格对应**（§三 G）：`LearningStatus` 三值驱动颜色，
 * `Weak` / `Due` 是**派生标记**而不是第四、第五种状态 —— 见 `learningVisual()`。
 */

/** 后端 `LEARNING_SCHEMA_VERSION`。主版本不同即拒绝渲染学习面板。 */
export const LEARNING_SCHEMA_VERSION = 'm5.5.0';

/** 掌握度分档（§三 E 九项指标之一，0–5）。 */
export type LearningStatus = 'not-started' | 'learning' | 'mastered';

/** §三 D 七题型。 */
export type QuestionType =
  | 'multiple-choice'
  | 'short-answer'
  | 'explain-principle'
  | 'recount-flow'
  | 'compare-tech'
  | 'apply-scenario'
  | 'design-architecture';

export const QUESTION_TYPES: readonly QuestionType[] = [
  'multiple-choice',
  'short-answer',
  'explain-principle',
  'recount-flow',
  'compare-tech',
  'apply-scenario',
  'design-architecture',
];

export const QUESTION_TYPE_LABEL: Record<QuestionType, string> = {
  'multiple-choice': '单项选择',
  'short-answer': '简答',
  'explain-principle': '原理解释',
  'recount-flow': '流程复述',
  'compare-tech': '技术对比',
  'apply-scenario': '场景应用',
  'design-architecture': '架构设计',
};

/** 评分维度判定（§三 D：AI 只给维度，总分由后端按权重算）。 */
export type RubricVerdict = 'met' | 'partial' | 'missed';

/** 遗忘风险四档（§三 F）。`unknown` = 还没答过题，不是「低风险」。 */
export type ReviewRisk = 'unknown' | 'high' | 'medium' | 'low';

export type GradingStatus = 'graded' | 'failed' | 'pending';

/** 空间单元三层：学科→城市、领域→城区、主题→建筑、概念→房间（§三 B）。 */
export type SpaceUnitType = 'district' | 'building' | 'room';

/**
 * 一个可定位的空间单元。`nodeRef` 恒为 `nodeRefs` 中字典序最小者，
 * 因此**用 `nodeRef` 当 key 是安全的**；`nodeRefs` 才是完整节点集合。
 */
export interface SpaceUnit {
  unitId: string;
  unitType: SpaceUnitType;
  nodeRef: string;
  nodeRefs: string[];
  label: string;
  districtId: string | null;
  buildingId: string | null;
  roomName: string | null;
  parentUnitId: string | null;
  importance: number;
  learnable: boolean;
}

/** §三 E 九项指标 + 派生读数的完整快照。 */
export interface ProgressDTO {
  owner: string;
  nodeRef: string;
  learningStatus: LearningStatus;
  masteryScore: number;
  masteryLevel: number;
  confidenceLevel: number;
  attemptCount: number;
  correctCount: number;
  incorrectCount: number;
  correctStreak: number;
  reviewCount: number;
  onTimeReviews: number;
  /** `correctCount / attemptCount`，后端已 round(4)。 */
  accuracy: number;
  /** 只统计，**不参与掌握度计算**（§七 第 1 条）。 */
  learningDurationMs: number;
  importance: number;
  intervalDays: number;
  ease: number;
  lastReviewedAt: string | null;
  nextReviewAt: string | null;
  masteryReasons: string[];
  reviewReasons: string[];
  masteryAlgorithm: string;
  schedulerVersion: string;
  updatedAt: string;
}

export interface LearningStatsDTO {
  totalNodes: number;
  notStarted: number;
  learning: number;
  mastered: number;
  dueToday: number;
  overdue: number;
  averageMastery: number;
  averageConfidence: number;
  totalAttempts: number;
  totalDurationMs: number;
}

export interface SpaceMapResponse {
  layoutId: string;
  worldId: string;
  schemaVersion: string;
  units: SpaceUnit[];
  /** key 是 `nodeRef`。没学过的节点不在这个字典里。 */
  progress: Record<string, ProgressDTO>;
  stats: LearningStatsDTO;
}

export interface ProgressListResponse {
  items: ProgressDTO[];
  total: number;
  dueOnly: boolean;
}

export interface DashboardResponse {
  stats: LearningStatsDTO;
  weakNodes: ProgressDTO[];
  dueNodes: ProgressDTO[];
  recentMastered: ProgressDTO[];
  schemaVersion: string;
}

/** §三 C 空间记忆线索。`source` 区分 AI 生成与用户改写。 */
export interface CueDTO {
  cueId: string;
  owner: string;
  nodeRef: string;
  spatialAnchor: string;
  visualMetaphor: string;
  story: string;
  mnemonic: string;
  items: string[];
  revision: number;
  source: 'ai' | 'user';
  confirmed: boolean;
  provider: string;
  model: string;
  updatedAt: string;
}

export interface GenerateCueResponse {
  cue: CueDTO;
  /** false = 命中已有线索，没花 AI 配额。 */
  generated: boolean;
  aiParticipated: boolean;
  /** 非空说明走了本地兜底，UI 要如实显示。 */
  fallbackReason: string;
}

export interface UpdateCuePayload {
  spatialAnchor?: string;
  visualMetaphor?: string;
  story?: string;
  mnemonic?: string;
  items?: string[];
  confirmed?: boolean;
}

/** 评分维度。`weight` 与 `mustHit` 是后端权威，前端只展示不重算。 */
export interface RubricDimensionDTO {
  key: string;
  label: string;
  hint: string;
  weight: number;
  mustHit: boolean;
}

export interface QuestionOptionDTO {
  key: string;
  text: string;
}

export interface QuestionDTO {
  questionId: string;
  nodeRef: string;
  questionType: QuestionType;
  seq: number;
  difficulty: number;
  prompt: string;
  explanation: string;
  /** `includeAnswer=false` 时为空串。 */
  referenceAnswer: string;
  rubric: RubricDimensionDTO[];
  keyPoints: string[];
  options: QuestionOptionDTO[];
  /** `includeAnswer=false` 时恒为 null —— 防前端提前泄题。 */
  correctOption: string | null;
  source: string;
  promptVersion: string;
}

export interface QuestionListResponse {
  nodeRef: string;
  items: QuestionDTO[];
  total: number;
}

export interface GenerateQuestionsPayload {
  questionTypes?: QuestionType[];
  /** 1–3。 */
  perType?: number;
  regenerate?: boolean;
  /** 1–5。 */
  difficulty?: number;
}

export interface GenerateQuestionsResponse {
  nodeRef: string;
  items: QuestionDTO[];
  generated: number;
  aiParticipated: boolean;
  fallbackReason: string;
}

/** 一次维度判定。`evidence` 是后端从答案里摘的原文，不是模型自述。 */
export interface DimensionResultDTO {
  key: string;
  label: string;
  verdict: RubricVerdict;
  evidence: string;
  weight: number;
  mustHit: boolean;
}

export interface ReviewPlanDTO {
  intervalDays: number;
  nextReviewAt: string;
  ease: number;
  priority: number;
  risk: ReviewRisk;
  reasons: string[];
  schedulerVersion: string;
}

export interface SubmitAttemptPayload {
  /** 客户端生成，4–128 字符；同 owner 内唯一，重复提交返回首次结果。 */
  attemptId: string;
  nodeRef: string;
  questionId: string;
  answer: string;
  durationMs?: number;
  /** 0–1，用户自评信心。 */
  confidence?: number;
}

/** 交卷结果：评分 + 掌握度变化 + 下次复习安排，一次拿全。 */
export interface AttemptResultDTO {
  attemptSlug: string;
  attemptId: string;
  nodeRef: string;
  questionId: string;
  gradingStatus: GradingStatus;
  score: number;
  passed: boolean;
  verdicts: DimensionResultDTO[];
  mustHitMissed: string[];
  /** true = 必中维度缺失导致封顶（最高 0.4）。 */
  capped: boolean;
  feedback: string;
  followUp: string[];
  referenceAnswer: string;
  explanation: string;
  masteryBefore: number;
  masteryAfter: number;
  statusBefore: LearningStatus | string;
  statusAfter: LearningStatus | string;
  progress: ProgressDTO;
  review: ReviewPlanDTO;
  /** true = 命中幂等，这是首次提交的结果，未重新计分。 */
  replayed: boolean;
}

export interface AttemptSummaryDTO {
  attemptSlug: string;
  attemptId: string;
  nodeRef: string;
  questionId: string;
  gradingStatus: GradingStatus;
  score: number;
  masteryBefore: number;
  masteryAfter: number;
  durationMs: number;
  createdAt: string;
}

export interface AttemptListResponse {
  items: AttemptSummaryDTO[];
  total: number;
}

export interface ReviewQueueItemDTO {
  nodeRef: string;
  priority: number;
  risk: ReviewRisk;
  /** 负数 = 已逾期天数。 */
  daysUntil: number;
  nextReviewAt: string | null;
  masteryScore: number;
  importance: number;
  learningStatus: LearningStatus;
  reasons: string[];
}

export interface ReviewQueueResponse {
  items: ReviewQueueItemDTO[];
  total: number;
  generatedAt: string;
}

/**
 * §三 G 视觉语义五态。
 *
 * **三态来自真实业务状态，两态是派生提醒**：
 * - `not-started` / `learning` / `mastered` ← `LearningStatus` 直接映射；
 * - `weak` ← 学习中且 `masteryScore < 0.5`；
 * - `due` ← 已到复习时间（优先于前三者显示）。
 *
 * 优先级：`due` > `weak` > `mastered` > `learning` > `not-started`。
 * 这样「待复习」不会被「已掌握」的高亮盖掉 —— 已掌握的也会到期。
 */
export type LearningVisual = 'not-started' | 'learning' | 'mastered' | 'weak' | 'due';

/** 后端 `WEAK_THRESHOLD`，两边必须一致，所以在这里复述一次并注释来源。 */
export const WEAK_THRESHOLD = 0.5;

/** 判断是否已到复习时间。与后端 `scheduler.is_due` 同语义：空值算到期。 */
export function isDue(nextReviewAt: string | null, now: Date = new Date()): boolean {
  if (!nextReviewAt) return true;
  const parsed = new Date(nextReviewAt);
  if (Number.isNaN(parsed.getTime())) return true;
  return parsed.getTime() <= now.getTime();
}

/**
 * 把一个真实学习记录映射成视觉语义。
 *
 * **这是唯一的映射入口** —— 三个面板都调它，不允许各自 `if (status === ...)`
 * 各写一套，否则「视觉状态必须与真实学习状态对应」（§三 G）就没有保证了。
 *
 * **`nextReviewAt === null` 不算「待复习」**：后端 `scheduler.is_due()` 把空值
 * 当作「该复习了」（队列要收从未排过复习的节点），但视觉上那是「还没排过」，
 * 不是「已逾期」。两者混用会让每个刚答完题的节点都闪成待复习 —— 这里显式只认
 * 真实存在的、已经过期的时刻。
 */
export function learningVisual(
  progress: Pick<ProgressDTO, 'learningStatus' | 'masteryScore' | 'nextReviewAt'> | undefined,
  now: Date = new Date(),
): LearningVisual {
  if (!progress || progress.learningStatus === 'not-started') return 'not-started';
  if (progress.nextReviewAt && isDue(progress.nextReviewAt, now)) return 'due';
  if (progress.masteryScore < WEAK_THRESHOLD) return 'weak';
  return progress.learningStatus === 'mastered' ? 'mastered' : 'learning';
}

/** 视觉语义 → 中文标签。UI 上必须能读出来，不靠颜色单独承载信息。 */
export const LEARNING_VISUAL_LABEL: Record<LearningVisual, string> = {
  'not-started': '未学习',
  learning: '学习中',
  mastered: '已掌握',
  weak: '薄弱',
  due: '待复习',
};

export const RISK_LABEL: Record<ReviewRisk, string> = {
  unknown: '数据不足',
  high: '高风险',
  medium: '中风险',
  low: '低风险',
};

export const VERDICT_LABEL: Record<RubricVerdict, string> = {
  met: '已达成',
  partial: '部分达成',
  missed: '未达成',
};
