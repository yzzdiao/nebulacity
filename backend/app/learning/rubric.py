"""评分 rubric：把「LLM 判定」翻译成「程序分数」。

设计约束来自 M5.5 §三 Module D「不能只让 LLM 随意返回一个分数」与
§七「不让 AI 随意修改学习记录」：

- LLM 的产物只有每个维度的 `met/partial/missed` 三态 + 证据句；
- 权重、上限、`must_hit` 惩罚全部在本地代码里，LLM 看不到也无法影响；
- 任何维度缺失（LLM 漏答）按 `missed` 处理，不按平均分补齐 —— 宁可低分，
  不给「没答也算对」的通路。

七种题型各有维度模板。模板不是装饰：`multiple-choice` 只有一个
`must_hit` 维度，因为选择题没有部分正确。
"""
from __future__ import annotations

from app.learning.schemas import (
    MUST_HIT_CEILING,
    QUESTION_RUBRIC_PROFILE,
    VERDICT_VALUE,
    DimensionVerdict,
    RubricDimension,
    RubricEvaluation,
)

#: 题型 → 维度模板。权重之和不必为 1，`evaluate` 会按实际 `weight_total` 归一。
RUBRIC_TEMPLATES: dict[str, tuple[RubricDimension, ...]] = {
    "objective": (
        RubricDimension(
            key="correctness",
            label="答案正确",
            weight=1.0,
            must_hit=True,
            hint="是否选中唯一正确选项",
        ),
    ),
    "recall": (
        RubricDimension("core_fact", "核心事实", 0.5, True, "关键事实有没有说对"),
        RubricDimension("completeness", "要点完整度", 0.3, False, "是否覆盖主要要点"),
        RubricDimension("precision", "表述准确", 0.2, False, "有无错误或含糊表述"),
    ),
    "principle": (
        RubricDimension("mechanism", "机制正确", 0.45, True, "原理链条是否成立"),
        RubricDimension("causality", "因果清晰", 0.3, False, "是否说清为什么这样工作"),
        RubricDimension("boundary", "边界条件", 0.25, False, "是否提到适用条件与失效场景"),
    ),
    "procedure": (
        RubricDimension("ordering", "步骤顺序", 0.45, True, "关键步骤次序是否正确"),
        RubricDimension("completeness", "步骤完整", 0.35, False, "有无遗漏必要步骤"),
        RubricDimension("state", "状态与数据流", 0.2, False, "是否说清每步的输入输出"),
    ),
    "comparison": (
        RubricDimension("dimension", "比较维度", 0.35, True, "是否在同一维度上比较"),
        RubricDimension("difference", "差异准确", 0.4, False, "差异描述是否正确"),
        RubricDimension("tradeoff", "取舍判断", 0.25, False, "是否给出适用场景的取舍"),
    ),
    "application": (
        RubricDimension("fit", "方案适配", 0.4, True, "方案是否解决给定场景"),
        RubricDimension("constraint", "约束识别", 0.35, False, "是否识别场景的真实约束"),
        RubricDimension("risk", "风险与代价", 0.25, False, "是否说明代价与失败模式"),
    ),
    "architecture": (
        RubricDimension("boundary", "模块边界", 0.3, True, "组件职责是否切清"),
        RubricDimension("dataflow", "数据流完整", 0.3, False, "端到端数据流是否闭合"),
        RubricDimension("failure", "失败与降级", 0.2, False, "是否处理失败路径"),
        RubricDimension("evolve", "演进能力", 0.2, False, "能否增量扩展而不重写"),
    ),
}


def dimensions_for(question_type: str) -> tuple[RubricDimension, ...]:
    """按题型取维度模板。未知题型回落到 `recall`，不抛异常 —— 出题侧已校验。"""
    profile = QUESTION_RUBRIC_PROFILE.get(question_type, "recall")
    return RUBRIC_TEMPLATES[profile]


def dimension_payload(question_type: str) -> list[dict[str, object]]:
    """给 prompt 用的维度说明（不含权重 —— 权重不外泄给模型）。"""
    return [
        {"key": d.key, "label": d.label, "hint": d.hint}
        for d in dimensions_for(question_type)
    ]


def evaluate(
    question_type: str,
    verdicts: list[DimensionVerdict],
    *,
    feedback: str = "",
    follow_up: list[str] | None = None,
) -> RubricEvaluation:
    """把维度判定加权成 0–1 分数。

    规则（全部可测）：
    1. 模板里每个维度都要有值；缺失 → `missed`（0 分）。
    2. `weighted_sum / weight_total` 得原始分。
    3. 任一 `must_hit` 维度判 `missed` → 总分压到 `MUST_HIT_CEILING` 以下。
    4. 结果四舍五入到 4 位小数，保证同输入同输出。
    """
    dims = dimensions_for(question_type)
    by_key = {v.key: v for v in verdicts}

    used: list[DimensionVerdict] = []
    weighted_sum = 0.0
    weight_total = 0.0
    must_hit_missed: list[str] = []

    for dim in dims:
        got = by_key.get(dim.key)
        if got is None or got.verdict not in VERDICT_VALUE:
            # 缺失或非法判定一律按 missed，不给补救通路。
            got = DimensionVerdict(
                key=dim.key, verdict="missed", evidence="未给出该维度判定"
            )
        used.append(got)
        weighted_sum += dim.weight * VERDICT_VALUE[got.verdict]
        weight_total += dim.weight
        if dim.must_hit and got.verdict == "missed":
            must_hit_missed.append(dim.key)

    raw = weighted_sum / weight_total if weight_total > 0 else 0.0
    capped = False
    if must_hit_missed and raw > MUST_HIT_CEILING:
        raw = MUST_HIT_CEILING
        capped = True

    return RubricEvaluation(
        score=round(raw, 4),
        verdicts=used,
        weighted_sum=round(weighted_sum, 4),
        weight_total=round(weight_total, 4),
        must_hit_missed=must_hit_missed,
        capped=capped,
        feedback=feedback.strip(),
        follow_up=[s for s in (follow_up or []) if s.strip()],
    )


def auto_grade_choice(answer: str, correct_option: str) -> RubricEvaluation:
    """选择题程序判分，不经 AI。大小写与前后空白不敏感。"""
    hit = answer.strip().upper() == correct_option.strip().upper()
    return evaluate(
        "multiple-choice",
        [
            DimensionVerdict(
                key="correctness",
                verdict="met" if hit else "missed",
                evidence="选项匹配" if hit else "选项不匹配",
            )
        ],
        feedback="回答正确。" if hit else f"正确答案是 {correct_option}。",
    )


def is_pass(score: float) -> bool:
    """单次答对的门槛。掌握度另有门槛，两者不共用常量。"""
    return score >= 0.7


__all__ = [
    "RUBRIC_TEMPLATES",
    "dimensions_for",
    "dimension_payload",
    "evaluate",
    "auto_grade_choice",
    "is_pass",
]
