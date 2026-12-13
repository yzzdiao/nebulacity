"""M5.6.2 学习状态变化检测 + 视觉投影。

**核心原则（M5.6.md §一）**：学习状态变化只驱动**世界表现**（VISUAL_STATE_UPDATE），
绝不写回知识/结构表，也不写回 learning_progress。本模块是纯函数：

- `classify_learning_visual(progress)` —— 单条进度 → 五态视觉语义之一；
- `diff_learning_progress(before, after, *, trace_index)` —— 比较进度快照，
  只为「视觉态真的变了」的节点产出 VISUAL_STATE_UPDATE，且把 node_ref 映射成
  building_id（映射不到就不产，绝不编造建筑）；
- `project_visual_states(records, *, trace_index, version)` —— 全量投影，
  供前端 Visual Adapter 与 `GET /evolution/visual-state` 使用。

五态映射（`M5.6.md` §3 G / §6）：
- not-started → 低亮度（`not-started`）
- learning    → 青色学习中（`learning`）
- mastered     → 稳定高亮（`mastered`）
-  mastery<0.5 且已有尝试 → 薄弱金色（`weak`）
-  next_review_at 已到期 → 待复习动态提示（`due`）

优先级：due > weak > mastered > learning > not-started。原因：待复习是时间驱动
的临时态，覆盖了掌握度稳态；一旦复习完成，投影自动回落到稳态。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

from app.evolution.schemas import VISUAL_LEARNING_STATES, ChangeItem

# 视觉五态优先级（数字越小越优先）
_VISUAL_PRIORITY = {
    "due": 0, "weak": 1, "mastered": 2, "learning": 3, "not-started": 4,
}
_WEAK_THRESHOLD = 0.5


def _is_due(next_review_at: str | None, now: datetime) -> bool:
    if not next_review_at:
        return False
    raw = next_review_at.strip()
    if not raw:
        return False
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        return False
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value <= now


def _progress_value(progress: Any, name: str, default: Any = None) -> Any:
    if isinstance(progress, dict):
        return progress.get(name, default)
    return getattr(progress, name, default)


def classify_learning_visual(
    progress: Any, *, now: datetime | None = None
) -> str:
    """单条进度 → 五态视觉语义。不修改输入。"""
    now = now or datetime.now(timezone.utc)
    status = str(_progress_value(progress, "learning_status", "not-started") or "not-started")
    mastery = float(_progress_value(progress, "mastery_score", 0.0) or 0.0)
    attempts = int(_progress_value(progress, "attempt_count", 0) or 0)
    next_review_at = _progress_value(progress, "next_review_at", None)
    importance = float(_progress_value(progress, "importance", 0.5) or 0.5)

    # due 判定：有复习安排且已过期（或今天到期），且不是从未学过。
    if attempts > 0 and _is_due(str(next_review_at) if next_review_at else None, now):
        return "due"
    # weak：学过但掌握度低（阅读时长不参与，见 M5.5 §七）。
    if attempts > 0 and mastery < _WEAK_THRESHOLD:
        return "weak"
    if status == "mastered" or mastery >= 0.8:
        return "mastered"
    if status == "learning" or attempts > 0:
        return "learning"
    # 未学习但重要度高的节点仍投影为 not-started（低亮度），不冒充学习中。
    _ = importance
    return "not-started"


def _index(records: Iterable[Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for record in records:
        ref = str(_progress_value(record, "node_ref", "") or "")
        if ref:
            out[ref] = record
    return out


def project_visual_states(
    records: Iterable[Any], *, trace_index: dict[str, str], version: int,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """全量视觉投影（不写库）。trace_index: node_ref → building_id。"""
    now = now or datetime.now(timezone.utc)
    index = records if isinstance(records, dict) else _index(records)
    result: list[dict[str, Any]] = []
    for node_ref, building_id in sorted(trace_index.items()):
        if not building_id.startswith("sb-"):
            continue
        record = index.get(node_ref)
        if record is None:
            continue
        state = classify_learning_visual(record, now=now)
        result.append({
            "nodeRef": node_ref,
            "buildingId": building_id,
            "learningStatus": str(_progress_value(record, "learning_status", "not-started")),
            "visualState": state,
            "masteryScore": round(float(_progress_value(record, "mastery_score", 0.0) or 0.0), 4),
            "due": state == "due",
        })
    return result


def diff_learning_progress(
    before: Iterable[Any],
    after: Iterable[Any],
    *,
    trace_index: dict[str, str],
    now: datetime | None = None,
    reason: str = "learning state changed",
) -> list[ChangeItem]:
    """比较前后进度，只为视觉态变化产出 VISUAL_STATE_UPDATE。

    `before`/`after` 可以是 dict[node_ref, record] 或可迭代记录；只投影能映射到
    真实建筑（trace_index 且 sb- 前缀）的节点 —— 这是「空间对象必须可追溯」的
    硬约束，映射不到就跳过，绝不凭空建楼。
    """
    now = now or datetime.now(timezone.utc)
    before_index = before if isinstance(before, dict) else _index(before)
    after_index = after if isinstance(after, dict) else _index(after)
    changes: list[ChangeItem] = []

    for ref in sorted(set(before_index) | set(after_index)):
        building_id = trace_index.get(ref, "")
        if not building_id.startswith("sb-"):
            continue
        prior = before_index.get(ref)
        current = after_index.get(ref)
        prior_state = classify_learning_visual(prior, now=now) if prior else "not-started"
        current_state = classify_learning_visual(current, now=now) if current else "not-started"
        if prior_state == current_state and prior is not None and current is not None:
            continue
        changes.append(ChangeItem(
            source="learning", entity_type="visual", entity_id=building_id,
            operation="VISUAL_STATE_UPDATE",
            before={
                "nodeRef": ref, "visualState": prior_state,
                "masteryScore": round(float(_progress_value(prior, "mastery_score", 0.0) or 0.0), 4),
            } if prior else None,
            after={
                "nodeRef": ref, "buildingId": building_id,
                "visualState": current_state,
                "masteryScore": round(float(_progress_value(current, "mastery_score", 0.0) or 0.0), 4),
                "due": current_state == "due",
            },
            reason=reason, evidence=[ref],
        ))
    return changes


def dominant_visual_state(states: Iterable[str]) -> str:
    """聚合多节点的视觉态，取优先级最高者。空集 → not-started。"""
    values = [s for s in states if s in VISUAL_LEARNING_STATES]
    if not values:
        return "not-started"
    return min(values, key=lambda s: _VISUAL_PRIORITY.get(s, 9))


__all__ = [
    "classify_learning_visual", "project_visual_states",
    "diff_learning_progress", "dominant_visual_state",
]
