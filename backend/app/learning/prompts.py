"""提示词构建 + LLM 输出 schema + 本地降级生成器。

**职责边界**：本模块只做三件事 —— 把上下文拼成提示词、声明 LLM 必须返回的形状、
在 LLM 不可用时用确定性模板产出可用内容。它不调 LLM，也不落库。

**降级不是假装成功**：`local_*` 系列产出的内容一律带 `source="ai"` 但调用方
`ai_participated=False`，响应里 `fallbackReason` 说明降级原因（M5.5 §八
「不许把 Mock 伪装成真实 AI 生成」）。
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.learning.schemas import (
    PROMPT_VERSION,
    QUESTION_RUBRIC_PROFILE,
    QUESTION_TYPES,
)

# ---------------------------------------------------------------- 输出 schema


class CueContent(BaseModel):
    """LLM 生成记忆线索时必须返回的形状。四个字段都不可空 —— 缺一个就不算线索。"""

    spatial_anchor: str = Field(description="该知识在记忆宫殿里挂到哪个具体位置")
    visual_metaphor: str = Field(description="可看见的画面，一句话")
    story: str = Field(description="把画面串成 2–4 句的小场景")
    mnemonic: str = Field(description="可背诵的口诀或首字母串")
    items: list[str] = Field(
        default_factory=list, description="需要逐个记住的知识点，3–6 条"
    )


class QuestionDraft(BaseModel):
    question_type: str = Field(description="七种题型之一")
    prompt: str = Field(description="题干，中文，不含答案")
    reference_answer: str = Field(description="参考答案，覆盖全部 keyPoints")
    explanation: str = Field(default="", description="为什么是这个答案")
    key_points: list[str] = Field(
        default_factory=list, description="必须命中的知识点，3–5 条"
    )
    difficulty: int = Field(default=3, ge=1, le=5)
    options: list[str] = Field(
        default_factory=list, description="仅 multiple-choice 需要，恰好 4 个选项文本"
    )
    correct_option: str = Field(
        default="", description="仅 multiple-choice 需要，A/B/C/D 之一"
    )


class QuestionBatch(BaseModel):
    items: list[QuestionDraft] = Field(default_factory=list)


class GradingVerdict(BaseModel):
    key: str = Field(description="维度 key，必须来自给定 rubric")
    verdict: str = Field(description="met / partial / missed 之一")
    evidence: str = Field(default="", description="从考生答案里摘出的证据，≤40 字")


class GradingResult(BaseModel):
    verdicts: list[GradingVerdict] = Field(default_factory=list)
    feedback: str = Field(default="", description="给考生的具体改进建议，≤120 字")
    follow_up: list[str] = Field(
        default_factory=list, description="还需要补学的 1–3 个点"
    )


# ---------------------------------------------------------------- 系统提示词

CUE_SYSTEM = """你是记忆教练，用记忆宫殿法帮用户记住技术知识。

硬规则：
1. 空间锚点必须是用户所在城市里一个**具体可想象**的位置（门、台阶、柜台、屏幕），
   不要写"脑中某个地方"这种空话。
2. 画面必须有动作或对比，静态罗列记不住。
3. 口诀不超过 12 个字，能用中文谐音或首字母。
4. items 是要逐个记住的知识点，3–6 条，每条 ≤20 字。
5. 只输出 JSON，不要解释。"""

QUESTION_SYSTEM = """你是 AI 工程师面试官，为给定知识点出题。

硬规则：
1. 题干必须能独立理解，不得依赖"上文"。
2. 参考答案必须覆盖 key_points 的每一条。
3. key_points 是评分锚点：3–5 条，每条是可判定的具体事实，不要写"理解原理"这种空话。
4. multiple-choice 必须给 4 个选项，correct_option 为 A/B/C/D，干扰项要像真答案。
5. 只输出 JSON，不要解释。"""

GRADING_SYSTEM = """你是严苛但公平的评分员。你**只判定维度，不给总分**。

硬规则：
1. 必须对给定 rubric 的**每一个 key** 给出 met / partial / missed，不得遗漏、不得新增。
2. met = 该维度完全达成；partial = 部分达成或表述含糊；missed = 没提到或说错。
3. evidence 从考生答案里**原文摘录**，不能自己编。
4. feedback 指出具体缺什么，不要写"继续努力"。
5. 只输出 JSON，不要解释。"""


# ---------------------------------------------------------------- 提示词构建


def cue_user_prompt(
    *,
    node_label: str,
    node_definition: str,
    node_category: str,
    difficulty: str,
    anchor_hint: str,
    sibling_labels: list[str] | None = None,
    user_hint: str = "",
) -> str:
    lines = [
        f"知识点：{node_label}",
        f"定义：{node_definition or '（无）'}",
        f"分类：{node_category or '未分类'}　难度：{difficulty or '未标注'}",
        f"空间位置：{anchor_hint or '未指定'}",
    ]
    if sibling_labels:
        lines.append("同一空间里的相邻知识点：" + "、".join(sibling_labels[:6]))
    if user_hint:
        lines.append(f"用户偏好：{user_hint}")
    lines.append("请生成记忆线索。")
    return "\n".join(lines)


def question_user_prompt(
    *,
    node_label: str,
    node_definition: str,
    node_category: str,
    difficulty: int,
    question_types: list[str],
    per_type: int,
) -> str:
    wanted = []
    for qtype in question_types:
        wanted.append(f"- {qtype} × {per_type}（rubric 模板：{QUESTION_RUBRIC_PROFILE[qtype]}）")
    return "\n".join(
        [
            f"知识点：{node_label}",
            f"定义：{node_definition or '（无）'}",
            f"分类：{node_category or '未分类'}",
            f"目标难度：{difficulty}/5",
            "需要生成的题型：",
            *wanted,
            f"共 {len(question_types) * per_type} 题。",
        ]
    )


def grading_user_prompt(
    *,
    question_prompt: str,
    reference_answer: str,
    key_points: list[str],
    dimensions: list[dict[str, Any]],
    answer: str,
) -> str:
    rubric_lines = [
        f"- {d['key']}（{d['label']}{'，必答' if d.get('must_hit') else ''}）：{d.get('hint', '')}"
        for d in dimensions
    ]
    points = "\n".join(f"- {p}" for p in key_points) or "- （无）"
    return "\n".join(
        [
            f"题目：{question_prompt}",
            f"参考答案：{reference_answer or '（无）'}",
            "必须命中的知识点：",
            points,
            "评分维度：",
            *rubric_lines,
            "考生答案：",
            answer.strip() or "（考生提交了空答案）",
            "请对每个维度给出 met/partial/missed。",
        ]
    )


# ---------------------------------------------------------------- 本地降级

#: 题型 → 本地模板的提问句式。降级时用它生成「结构正确但内容通用」的题。
_LOCAL_PROMPT_TEMPLATES: dict[str, str] = {
    "multiple-choice": "关于「{label}」，下列说法正确的是？",
    "short-answer": "用自己的话说明「{label}」是什么，以及它解决什么问题。",
    "explain-principle": "解释「{label}」的工作原理，并说明为什么需要它。",
    "recount-flow": "按顺序描述「{label}」的完整流程，标出每一步的输入与输出。",
    "compare-tech": "把「{label}」与一个相近技术对比，说明取舍。",
    "apply-scenario": "给出一个真实场景，说明你会怎么用「{label}」解决它。",
    "design-architecture": "设计一个用到「{label}」的系统，说明边界、数据流与失败处理。",
}


def local_cue(
    *, node_label: str, anchor_hint: str, key_points: list[str] | None = None
) -> CueContent:
    """确定性记忆线索。**不调 LLM**，用知识点名 + 空间锚点拼出一个可用的画面。

    质量低于 LLM 生成，但满足 `CueContent` 的全部约束（有锚点、有画面、有口诀、
    有 items），因此前端不必为空状态写第二套渲染。
    """
    anchor = anchor_hint or f"城市广场「{node_label}」铭牌旁"
    metaphor = f"把「{node_label}」想成一块立在{anchor}的发光铭牌，字会随你走近而亮起"
    story = (
        f"你走进{anchor}，先看到一块铭牌上写着「{node_label}」。"
        f"伸手碰它，铭牌裂成几块碎片浮起来，每块碎片就是它的一条要点。"
        f"你按顺序把它们按回原位，铭牌重新亮起 —— 这就是记住它的过程。"
    )
    # 口诀用名字里的首字，保证确定性且可复述。
    chars = [c for c in node_label if c.strip()][:4]
    mnemonic = "·".join(chars) if chars else node_label[:6]
    items = list(key_points or [])[:6]
    if not items:
        items = [f"{node_label} 的定义", f"{node_label} 的用途"]
    return CueContent(
        spatial_anchor=anchor,
        visual_metaphor=metaphor,
        story=story,
        mnemonic=mnemonic,
        items=items,
    )


def local_questions(
    *,
    node_label: str,
    node_definition: str,
    question_types: list[str],
    per_type: int,
    difficulty: int,
    key_points: list[str] | None = None,
) -> list[QuestionDraft]:
    """确定性兜底题。**只保证结构与 rubric 可用，不保证题目有区分度。**

    这是刻意的：宁可给用户一道「能答、能评分、能进复习队列」的通用题，
    也不要因为 LLM 挂了而让整个学习闭环停摆。
    """
    points = [p for p in (key_points or []) if p.strip()]
    if not points:
        points = [
            f"{node_label} 的定义",
            f"{node_label} 的适用场景",
            f"{node_label} 的常见误区",
        ]
    drafts: list[QuestionDraft] = []
    for qtype in question_types:
        template = _LOCAL_PROMPT_TEMPLATES.get(qtype, "请说明「{label}」。")
        for seq in range(per_type):
            prompt = template.format(label=node_label)
            if seq > 0:
                prompt = f"{prompt}（第 {seq + 1} 问：换个角度）"
            draft = QuestionDraft(
                question_type=qtype,
                prompt=prompt,
                reference_answer=(node_definition or f"{node_label} 的核心定义") + "；"
                + "；".join(points),
                explanation="本地兜底题：参考答案由知识点定义与要点拼成，未经模型改写。",
                key_points=list(points),
                difficulty=difficulty,
            )
            if qtype == "multiple-choice":
                draft.options = [
                    f"{node_label}：{points[0]}",
                    f"{node_label}：{points[-1]}",
                    "以上都不对",
                    "以上都对",
                ]
                draft.correct_option = "A"
            drafts.append(draft)
    return drafts


def local_grading(
    *, dimensions: list[dict[str, Any]], answer: str, key_points: list[str]
) -> GradingResult:
    """确定性兜底评分：按「答案里是否出现关键点原文」判 met/partial/missed。

    这是词面匹配，会误判同义改写 —— 但它是**可复现、可解释、可申诉**的：
    判 missed 时 `evidence` 会写「答案未出现该要点」。比返回 0 分或抛错好。
    """
    text = (answer or "").strip()
    verdicts: list[GradingVerdict] = []
    if not text:
        return GradingResult(
            verdicts=[
                GradingVerdict(key=d["key"], verdict="missed", evidence="答案为空")
                for d in dimensions
            ],
            feedback="没有作答。先说出你知道的部分，空白无法评分。",
            follow_up=list(key_points[:2]),
        )

    for index, dim in enumerate(dimensions):
        # 维度与关键点按序对齐（题库里两者数量可能不同，取交集）。
        anchor = key_points[index] if index < len(key_points) else ""
        if anchor and anchor in text:
            verdicts.append(
                GradingVerdict(key=dim["key"], verdict="met", evidence=anchor[:40])
            )
        elif anchor and any(tok in text for tok in anchor.split()[:2] if tok):
            verdicts.append(
                GradingVerdict(
                    key=dim["key"],
                    verdict="partial",
                    evidence=f"部分提到「{anchor[:20]}」",
                )
            )
        else:
            verdicts.append(
                GradingVerdict(
                    key=dim["key"],
                    verdict="missed",
                    evidence=f"未出现要点「{anchor[:20]}」" if anchor else "无对应要点",
                )
            )
    missed = [v.key for v in verdicts if v.verdict == "missed"]
    return GradingResult(
        verdicts=verdicts,
        feedback=(
            "本地兜底评分（模型不可用）：按关键点词面匹配判定。"
            + ("缺失：" + "、".join(missed) if missed else "全部要点均出现。")
        ),
        follow_up=list(key_points[:3]),
    )


# ---------------------------------------------------------------- 题型挑选


def default_question_types(category: str, difficulty: str = "") -> list[str]:
    """按领域与难度挑三种题型。确定性查表，不用 LLM 决策。"""
    cat = (category or "").lower()
    if any(k in cat for k in ("algorithm", "structure", "算法", "数据结构")):
        return ["short-answer", "explain-principle", "design-architecture"]
    if any(k in cat for k in ("architecture", "system", "架构", "系统")):
        return ["compare-tech", "apply-scenario", "design-architecture"]
    if any(k in cat for k in ("tool", "process", "流程", "工具", "操作")):
        return ["recount-flow", "short-answer", "apply-scenario"]
    if difficulty.lower() in ("beginner", "easy", "初级"):
        return ["multiple-choice", "short-answer", "explain-principle"]
    return ["short-answer", "explain-principle", "apply-scenario"]


def normalise_question_types(requested: list[str] | None, category: str) -> list[str]:
    """校验并收敛题型列表。非法值静默丢弃（端点层已用 Pydantic 拦过一轮）。"""
    if not requested:
        return default_question_types(category)
    cleaned = [t for t in requested if t in QUESTION_TYPES]
    return cleaned or default_question_types(category)


__all__ = [
    "CueContent",
    "QuestionDraft",
    "QuestionBatch",
    "GradingVerdict",
    "GradingResult",
    "CUE_SYSTEM",
    "QUESTION_SYSTEM",
    "GRADING_SYSTEM",
    "cue_user_prompt",
    "question_user_prompt",
    "grading_user_prompt",
    "local_cue",
    "local_questions",
    "local_grading",
    "default_question_types",
    "normalise_question_types",
    "PROMPT_VERSION",
]
