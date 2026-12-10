"""掌握度算法：只用答题证据，不看阅读时长。

M5.5 §三 Module E 的三条硬约束，这里是逐条落地：

- 「掌握度需要综合答题、主动回忆和复习表现」→ `evidence`（答题得分加权）
  + `consistency`（复习按时率）+ `confidence`（样本置信度）三项合成；
- 「不能只依据阅读时长计算」→ 输入类型里根本没有时长字段。`learning_duration_ms`
  只被记录、不被读取（`ProgressSnapshot` 里有，`MasteryInput` 里没有）；
- 「不用单次答题决定长期掌握度」（§七）→ 两道闸：单次最高影响被
  `RECENCY_DECAY` 的归一化权重限住（8 样本时约 0.318），且样本量不足时向
  先验收缩（`volume` 因子）。

同输入同输出：无随机、无 `now()` 内部调用，`now` 由调用方传入。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.learning.schemas import (
    MASTERED_THRESHOLD,
    RECENCY_DECAY,
    VOLUME_FULL,
    WEAK_THRESHOLD,
    LearningStatus,
    MasteryResult,
)

#: 未按时复习的最大扣减比例。超过这个量级就变成「惩罚」而非「修正」。
OVERDUE_PENALTY_CAP = 0.15


@dataclass(slots=True)
class MasteryInput:
    """掌握度计算的全部输入。字段可空，缺省即「还没有证据」。"""

    attempt_scores: list[float] = field(default_factory=list)
    previous_score: float = 0.0
    correct_streak: int = 0
    review_count: int = 0
    on_time_reviews: int = 0
    overdue_days: float = 0.0
    importance: float = 0.5
    now: datetime | None = None


def _aware(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def recency_weights(count: int, decay: float = RECENCY_DECAY) -> list[float]:
    """越新的样本权重越大。返回从旧到新的权重列表，最大项恒为 1.0。"""
    if count <= 0:
        return []
    return [round(decay ** (count - 1 - i), 6) for i in range(count)]


def weighted_accuracy(scores: list[float], decay: float = RECENCY_DECAY) -> float:
    """近期加权正确率。空样本返回 0.0。"""
    if not scores:
        return 0.0
    weights = recency_weights(len(scores), decay)
    total = sum(weights)
    if total <= 0:
        return 0.0
    return sum(w * max(0.0, min(1.0, s)) for w, s in zip(weights, scores)) / total


def single_attempt_influence(count: int, decay: float = RECENCY_DECAY) -> float:
    """单次答题对 `weighted_accuracy` 的最大影响比例。测试用它验证「单次不定生死」。"""
    weights = recency_weights(max(1, count), decay)
    total = sum(weights)
    return round(1.0 / total, 4) if total > 0 else 1.0


def volume_factor(attempt_count: int) -> float:
    """样本量饱和因子：0 次 → 0，`VOLUME_FULL` 次及以上 → 1。"""
    if attempt_count <= 0:
        return 0.0
    return min(1.0, attempt_count / VOLUME_FULL)


def review_consistency(
    review_count: int, on_time_reviews: int, overdue_days: float
) -> tuple[float, list[str]]:
    """复习表现修正项，范围 `[1-OVERDUE_PENALTY_CAP, 1.0]`。

    只用「是否按时」这一个可观测事实，不猜遗忘曲线。
    """
    reasons: list[str] = []
    if review_count <= 0:
        return 1.0, reasons
    ratio = max(0.0, min(1.0, on_time_reviews / review_count))
    penalty = (1.0 - ratio) * OVERDUE_PENALTY_CAP
    if overdue_days > 0:
        # 逾期越久扣得越多，但总扣减不超过上限。
        extra = min(OVERDUE_PENALTY_CAP - penalty, overdue_days / 30.0 * 0.05)
        if extra > 0:
            penalty += extra
    penalty = min(OVERDUE_PENALTY_CAP, penalty)
    if penalty > 0:
        reasons.append(f"复习按时率 {ratio:.0%}，掌握度修正 -{penalty:.2f}")
    return round(1.0 - penalty, 4), reasons


def compute_mastery(data: MasteryInput) -> MasteryResult:
    """主入口。返回带 `reasons` 的可解释结果。

    算法（六步，每步都可单测）：

    1. `evidence` = 近期加权正确率（衰减 0.7，最新样本权重 1.0）；
    2. `volume` = min(1, 次数/8) —— 样本少时向先验收缩；
    3. `base` = evidence * volume + 先验 * (1 - volume)；
    4. `consistency` = 复习按时率修正，最多 -15%；
    5. `score` = base * consistency，钳在 [0, 1]；
    6. `status` = score ≥ 0.8 → mastered；> 0 或 有答题但未达标 → learning；
       完全无证据 → not-started。
    """
    reasons: list[str] = []
    scores = [max(0.0, min(1.0, float(s))) for s in data.attempt_scores]
    attempt_count = len(scores)
    prior = max(0.0, min(1.0, data.previous_score))

    evidence = weighted_accuracy(scores)
    volume = volume_factor(attempt_count)
    base = evidence * volume + prior * (1.0 - volume)
    consistency, consistency_reasons = review_consistency(
        data.review_count, data.on_time_reviews, data.overdue_days
    )
    reasons.extend(consistency_reasons)

    score = max(0.0, min(1.0, base * consistency))

    if attempt_count:
        reasons.insert(
            0,
            f"近期加权正确率 {evidence:.2f}（{attempt_count} 次样本，"
            f"样本饱和 {volume:.2f}）",
        )

    if attempt_count <= 0 and prior <= 0:
        status: LearningStatus = "not-started"
        reasons.append("尚无任何答题记录")
        score = 0.0
    elif score >= MASTERED_THRESHOLD:
        status = "mastered"
        reasons.append(f"掌握度 {score:.2f} 已达阈值 {MASTERED_THRESHOLD}")
    else:
        status = "learning"
        if score < WEAK_THRESHOLD:
            reasons.append(f"掌握度 {score:.2f} 低于薄弱线 {WEAK_THRESHOLD}")

    # 置信度：样本量 * 一致性，只用于展示与复习优先级，不进分数公式。
    confidence = round(min(1.0, volume * consistency), 4)
    if attempt_count and attempt_count < VOLUME_FULL:
        reasons.append(f"样本仅 {attempt_count} 次，置信度 {confidence:.2f}")

    _ = _aware(data.now)  # now 保留给未来时间衰减项；当前算法不消费，显式忽略。

    return MasteryResult(
        score=round(score, 4),
        status=status,
        confidence=confidence,
        recent_accuracy=round(evidence, 4),
        reasons=reasons,
    )


def mastery_level(score: float) -> int:
    """0–5 的展示档位，与 `status` 不冲突：status 是三态粗粒度，level 是细粒度。"""
    if score <= 0:
        return 0
    if score < 0.2:
        return 1
    if score < 0.4:
        return 2
    if score < 0.6:
        return 3
    if score < MASTERED_THRESHOLD:
        return 4
    return 5


__all__ = [
    "OVERDUE_PENALTY_CAP",
    "MasteryInput",
    "recency_weights",
    "weighted_accuracy",
    "single_attempt_influence",
    "volume_factor",
    "review_consistency",
    "compute_mastery",
    "mastery_level",
]
