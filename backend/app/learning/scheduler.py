"""间隔复习调度：SM-2 变体，可解释、可测试、可配置。

M5.5 §三 Module F「初期采用成熟间隔重复算法或可解释的 SM-2 思路，不要过早训练
复杂的遗忘预测模型」。因此这里**没有**任何训练/拟合：全部是确定性的算术与查表。

六调度因子（任务书原文）逐条对应到函数入参：
    掌握程度          → `MasteryInput.score`（由 `mastery.compute_mastery` 给出）
    最近答题表现      → `last_score`
    连续正确次数      → `correct_streak`
    错误次数          → `incorrect_count`
    上次复习时间      → `last_reviewed_at`
    知识重要程度      → `importance`

输出恒定包含 `reasons`：每个因子只要影响了结果，就留一条字符串说明。
没有影响的因子不写理由 —— 理由列表是「因果证据」，不是日志噪音。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.learning.schemas import SCHEDULER_VERSION, ReviewPlan

#: SM-2 的初始易度。
DEFAULT_EASE = 2.5
#: 易度下限。低于 1.3 时 SM-2 的间隔会退化到 1 天，失去意义。
MIN_EASE = 1.3
#: 易度上限。防止连续满分把间隔推到几年（本项目上限 180 天）。
MAX_EASE = 2.8
#: 单次间隔上限（天）。超过 180 天的复习间隔对面试冲刺没有意义。
MAX_INTERVAL_DAYS = 180
#: 首次答题后的间隔。
FIRST_INTERVAL_DAYS = 1
#: 第二次答对后的间隔。
SECOND_INTERVAL_DAYS = 3
#: 优先级排序用的时间窗：未来 7 天内到期的算「紧急」。
URGENT_WINDOW_DAYS = 7


@dataclass(slots=True)
class SchedulerConfig:
    """可配置项集中一处。签名参与布局/判定复现，改动即换版本。"""

    default_ease: float = DEFAULT_EASE
    min_ease: float = MIN_EASE
    max_ease: float = MAX_EASE
    max_interval_days: int = MAX_INTERVAL_DAYS
    first_interval_days: int = FIRST_INTERVAL_DAYS
    second_interval_days: int = SECOND_INTERVAL_DAYS
    #: 掌握度对间隔的拉伸系数：间隔最终乘以 `(1 + score * stretch)`。
    score_stretch: float = 0.5
    #: 重要度对间隔的拉伸系数。
    importance_stretch: float = 0.3
    version: str = SCHEDULER_VERSION

    def signature(self) -> str:
        return (
            f"{self.version}|ease={self.default_ease}-{self.min_ease}-{self.max_ease}"
            f"|int={self.first_interval_days},{self.second_interval_days}"
            f",{self.max_interval_days}|stretch={self.score_stretch}"
            f",{self.importance_stretch}"
        )


DEFAULT_CONFIG = SchedulerConfig()


@dataclass(slots=True)
class ReviewInput:
    """调度输入。`now` 由调用方注入，保证纯函数性。"""

    mastery_score: float = 0.0
    last_score: float | None = None
    correct_streak: int = 0
    incorrect_count: int = 0
    review_count: int = 0
    ease: float | None = None
    interval_days: int = 0
    importance: float = 0.5
    last_reviewed_at: str | None = None
    now: datetime | None = None


def _aware(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _aware(parsed)


def quality_of(score: float) -> int:
    """把 0–1 分数映射到 SM-2 的 0–5 质量档。阈值即「答对」的边界。"""
    if score >= 0.95:
        return 5
    if score >= 0.8:
        return 4
    if score >= 0.7:
        return 3
    if score >= 0.5:
        return 2
    if score > 0.0:
        return 1
    return 0


def next_ease(current: float, quality: int, config: SchedulerConfig = DEFAULT_CONFIG) -> float:
    """SM-2 的易度更新：`EF' = EF + (0.1 - (5-q)*(0.08 + (5-q)*0.02))`。

    质量 5 → +0.1；4 → 0；3 → -0.14；2 → -0.32；1 → -0.54；0 → -0.8。
    钳在 `[min_ease, max_ease]`。
    """
    delta = 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)
    return round(max(config.min_ease, min(config.max_ease, current + delta)), 4)


def interval_for(
    review_count: int,
    ease: float,
    quality: int,
    config: SchedulerConfig = DEFAULT_CONFIG,
) -> int:
    """间隔序列：1 → 3 → round(prev * ease) → ...，质量 < 3 时回到 1 天。

    这里不复用 SM-2 的「前两次固定」之外的状态，`prev` 由 `review_count` 与
    `ease` 反推 —— 因为本项目的存储只有 `interval_days` 一列，不存历史序列。
    """
    if quality < 3:
        return 1
    if review_count <= 0:
        return config.first_interval_days
    if review_count == 1:
        return config.second_interval_days
    # 反推：第 n 次（n>=2）的间隔近似 ease^(n-1) * 3，但用 ease 连乘更容易解释。
    interval = float(config.second_interval_days)
    for _ in range(review_count - 1):
        interval *= ease
    return max(1, min(config.max_interval_days, int(round(interval))))


def risk_of(
    mastery_score: float, overdue_days: float, incorrect_count: int, attempt_count: int
) -> str:
    """遗忘风险分档。只用已观测事实，不预测。"""
    if attempt_count <= 0 and mastery_score <= 0:
        return "unknown"
    if mastery_score < 0.4 or overdue_days > 14:
        return "high"
    error_rate = incorrect_count / attempt_count if attempt_count else 0.0
    if mastery_score < 0.7 or overdue_days > 7 or error_rate >= 0.4:
        return "medium"
    return "low"


def plan_review(
    data: ReviewInput, config: SchedulerConfig = DEFAULT_CONFIG
) -> ReviewPlan:
    """主入口：算出下一次复习时间、间隔、易度、优先级、风险与理由。"""
    now = _aware(data.now)
    reasons: list[str] = []

    score = max(0.0, min(1.0, data.mastery_score))
    quality = quality_of(data.last_score if data.last_score is not None else score)

    current_ease = data.ease if data.ease and data.ease > 0 else config.default_ease
    ease = next_ease(current_ease, quality, config)
    if ease != current_ease:
        reasons.append(
            f"本次得分 {quality}/5，易度 {current_ease:.2f} → {ease:.2f}"
        )

    base_interval = interval_for(data.review_count, ease, quality, config)
    if quality < 3:
        reasons.append("本次未达及格线，间隔重置为 1 天")
        interval = base_interval
    else:
        stretch = 1.0 + score * config.score_stretch + (
            max(0.0, min(1.0, data.importance)) - 0.5
        ) * config.importance_stretch
        interval = int(round(base_interval * stretch))
        interval = max(1, min(config.max_interval_days, interval))
        if interval != base_interval:
            reasons.append(
                f"掌握度 {score:.2f} 与重要度 {data.importance:.2f} 把间隔"
                f" {base_interval} 天拉伸到 {interval} 天"
            )

    if data.correct_streak >= 3:
        bonus = min(3, data.correct_streak - 2)
        interval = max(1, min(config.max_interval_days, interval + bonus))
        reasons.append(f"连续答对 {data.correct_streak} 次，间隔 +{bonus} 天")

    if data.incorrect_count > 0 and quality < 4:
        shrink = min(interval - 1, data.incorrect_count)
        if shrink > 0:
            interval -= shrink
            reasons.append(f"累计答错 {data.incorrect_count} 次，间隔 -{shrink} 天")

    last = _parse_iso(data.last_reviewed_at)
    overdue_days = 0.0
    if last is not None:
        overdue_days = max(0.0, (now - last).total_seconds() / 86400.0)
        if overdue_days > 1:
            reasons.append(f"距上次复习已 {overdue_days:.1f} 天")

    next_at = now + timedelta(days=interval)
    risk = risk_of(score, overdue_days, data.incorrect_count, data.review_count)
    priority = compute_priority(score, overdue_days, data.importance, risk)
    reasons.append(
        f"复习风险 {risk}，优先级 {priority:.2f}（掌握度 {score:.2f}、"
        f"重要度 {data.importance:.2f}）"
    )

    return ReviewPlan(
        interval_days=interval,
        next_review_at=next_at.astimezone(timezone.utc).isoformat(timespec="seconds"),
        ease=ease,
        priority=priority,
        risk=risk,
        reasons=reasons,
        scheduler_version=config.version,
    )


def compute_priority(
    mastery_score: float, overdue_days: float, importance: float, risk: str
) -> float:
    """复习优先级 `[0, 1]`：越低掌握度、越逾期、越重要 → 越高。

    权重写死在这里，前端只排序不重算。
    """
    risk_bonus = {"high": 0.3, "medium": 0.15, "low": 0.05, "unknown": 0.25}.get(
        risk, 0.1
    )
    overdue_factor = min(1.0, overdue_days / 14.0)
    raw = (
        (1.0 - max(0.0, min(1.0, mastery_score))) * 0.4
        + overdue_factor * 0.25
        + max(0.0, min(1.0, importance)) * 0.2
        + risk_bonus * 0.15
    )
    return round(max(0.0, min(1.0, raw)), 4)


def is_due(next_review_at: str | None, now: datetime | None = None) -> bool:
    """是否已到复习时间。空值视为「从未安排」，算到期。"""
    if not next_review_at:
        return True
    parsed = _parse_iso(next_review_at)
    if parsed is None:
        return True
    return parsed <= _aware(now)


def days_until(next_review_at: str | None, now: datetime | None = None) -> int:
    """距下次复习的天数。已逾期返回负数。"""
    parsed = _parse_iso(next_review_at)
    if parsed is None:
        return 0
    return int((parsed - _aware(now)).total_seconds() // 86400)


__all__ = [
    "DEFAULT_EASE",
    "MIN_EASE",
    "MAX_EASE",
    "MAX_INTERVAL_DAYS",
    "FIRST_INTERVAL_DAYS",
    "SECOND_INTERVAL_DAYS",
    "URGENT_WINDOW_DAYS",
    "SchedulerConfig",
    "DEFAULT_CONFIG",
    "ReviewInput",
    "quality_of",
    "next_ease",
    "interval_for",
    "risk_of",
    "compute_priority",
    "plan_review",
    "is_due",
    "days_until",
]
