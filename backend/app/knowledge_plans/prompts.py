"""Prompt 模板与版本号（M4.2 §7「记录 Prompt Version」）。

**为什么模板要独立成文件并带版本号**：知识计划的质量几乎完全由提示词决定，
而提示词会被反复调整。没有版本号时，「上周生成的计划比今天好」这种现象无法
归因——是模型变了、还是提示词变了？把版本号写进 `generation_metadata`，
任何一份草稿都能回溯到当时用的是哪套指令。

**版本号什么时候必须改**：只要改动了会改变输出的内容（措辞、示例、约束、
阶段划分）就必须改。改注释、改函数名不用改版本号。

**为什么每个阶段单独写 system prompt 而不是共用一段**：五个阶段的失败模式
完全不同——领域拆解怕「拆太细/太粗」，节点生成怕「重复造概念」，关系生成
怕「循环依赖」，阶段编排怕「顺序倒置」。针对性约束比一段万能的「你是专家」
有用得多。

**语言策略**：输入是中文目标、输出要中文内容，但提示词本身写英文。原因是
同一套指令在不同 provider 上的遵循度，英文通常更稳；要求输出语言由用户的
goal 决定（`respond in the same language as the goal`），而不是硬编码中文，
这样英文目标也能得到英文计划。
"""
from __future__ import annotations

from app.knowledge_plans.schemas import GeneratePlanRequest, GoalAnalysis

# 只要改变模型可见的任何内容，就改这个字符串。格式 <milestone>.<revision>。
PROMPT_VERSION = "m4.2.v1"

# ---------------------------------------------------------------- 通用片段

_JSON_RULES = (
    "Output a single JSON object only. No prose, no markdown fences, no comments. "
    "Use exactly the property names defined by the schema."
)

_SHARED_EXPERT = (
    "You are a curriculum designer who builds technically precise, non-redundant "
    "learning plans for software engineers. You favour concrete, testable outcomes "
    "over vague aspirations, and you never invent tools or papers that do not exist."
)


def _context_block(
    request: GeneratePlanRequest,
    *,
    goal_analysis: GoalAnalysis | None = None,
) -> str:
    """把用户输入整理成一段稳定格式的上下文。

    有 goal_analysis 时优先用它（阶段 1 已经把它规范化了），否则回落到原始请求。
    这样后续四个阶段看到的是同一份「已理解的目标」，而不是各自重新读用户原话
    ——后者是「阶段之间理解漂移」的常见来源。
    """
    lines: list[str] = []
    if goal_analysis is not None:
        lines.append(f"GOAL: {goal_analysis.goal}")
        lines.append(f"TARGET OUTCOME: {goal_analysis.target_outcome}")
        lines.append(f"CURRENT LEVEL: {goal_analysis.current_level}")
        if goal_analysis.time_constraint:
            lines.append(f"TIME CONSTRAINT: {goal_analysis.time_constraint}")
        if goal_analysis.constraints:
            lines.append("CONSTRAINTS: " + "; ".join(goal_analysis.constraints))
        if goal_analysis.success_criteria:
            lines.append("SUCCESS CRITERIA: " + "; ".join(goal_analysis.success_criteria))
    else:
        lines.append(f"GOAL: {request.goal}")
        if request.current_level:
            lines.append(f"CURRENT LEVEL: {request.current_level}")
        if request.time_constraint:
            lines.append(f"TIME CONSTRAINT: {request.time_constraint}")
        if request.constraints:
            lines.append("CONSTRAINTS: " + "; ".join(request.constraints))
    if request.preferred_focus:
        lines.append(f"PREFERRED FOCUS: {request.preferred_focus}")
    lines.append(
        "Write all human-readable values (names, descriptions, objectives, reasons, "
        "titles) in the same language as the GOAL."
    )
    return "\n".join(lines)


# --------------------------------------------------------------- 阶段 1：目标分析

GOAL_ANALYSIS_SYSTEM = (
    _SHARED_EXPERT
    + "\n\nYour task: turn a loosely stated learning goal into an executable goal "
    "profile. Be specific about what the learner will be able to DO at the end, "
    "not about what they will 'know'. Provide 2-5 success criteria that a reviewer "
    "could actually check.\n\n"
    + _JSON_RULES
)


def build_goal_analysis_prompt(request: GeneratePlanRequest) -> str:
    return (
        "Analyse this learning goal.\n\n"
        + _context_block(request)
        + "\n\nFill the GoalAnalysis schema. `success_criteria` must list 1-6 "
        "observable outcomes. `constraints` may be empty if none were given."
    )


# --------------------------------------------------------------- 阶段 2：领域拆解

DOMAIN_SYSTEM = (
    _SHARED_EXPERT
    + "\n\nYour task: decompose the goal into 2-5 knowledge domains. A domain is a "
    "coherent slice of the field that could be taught in one sitting per node — not "
    "a course, not a single topic. Avoid overlapping domains: if two domains would "
    "share more than a third of their nodes, merge them.\n\n"
    "Domain ids must be lowercase kebab-case and stable (they are referenced by "
    "later stages). Leave `nodes` empty — nodes are produced in the next stage.\n\n"
    + _JSON_RULES
)


def build_domain_prompt(request: GeneratePlanRequest, goal_analysis: GoalAnalysis) -> str:
    return (
        "Decompose this goal into knowledge domains.\n\n"
        + _context_block(request, goal_analysis=goal_analysis)
        + "\n\nProduce 2-5 domains. For each domain give a name, a one-paragraph "
        "description, 2-5 learning objectives, a priority (high/medium/low), and an "
        "estimated_hours budget. Set `nodes` to an empty list."
    )


# --------------------------------------------------------------- 阶段 3：节点生成

NODE_SYSTEM = (
    _SHARED_EXPERT
    + "\n\nYour task: write the individual knowledge nodes for an already-defined "
    "set of domains. Rules:\n"
    "- Each node teaches exactly ONE idea that can be assessed on its own.\n"
    "- `difficulty` must be honest: foundation = learnable with no prior context in "
    "this plan; advanced = requires most of the plan.\n"
    "- `estimated_hours` should reflect realistic focused study time, 1-12 for most "
    "nodes, never 0.\n"
    "- Do not duplicate concepts across nodes; if two nodes would be tested the same "
    "way, merge them.\n"
    "- `prerequisites` may reference node ids you define in this same output, but "
    "must never reference yourself.\n\n"
    "Node ids must be lowercase kebab-case prefixed by their domain id "
    "(e.g. `rag-basics-retrieval-loop`).\n\n"
    + _JSON_RULES
)


def build_node_prompt(
    request: GeneratePlanRequest,
    goal_analysis: GoalAnalysis,
    domain_lines: str,
) -> str:
    return (
        "Write the knowledge nodes for these domains.\n\n"
        + _context_block(request, goal_analysis=goal_analysis)
        + "\n\nDOMAINS:\n"
        + domain_lines
        + "\n\nProduce 6-24 nodes total. Every node must set `domain_id` to one of "
        "the domain ids above."
    )


# --------------------------------------------------------------- 阶段 4：关系生成

RELATION_SYSTEM = (
    _SHARED_EXPERT
    + "\n\nYour task: define dependency edges between existing nodes.\n\n"
    "DIRECTION IS CRITICAL AND MUST NOT BE REVERSED:\n"
    "  source_node_id = the PREREQUISITE  (must be learned FIRST)\n"
    "  target_node_id = the DEPENDENT     (learned AFTER)\n\n"
    "Rules:\n"
    "- `prerequisite` means the target is not learnable without the source.\n"
    "- `related` means the two are conceptually connected but order is free.\n"
    "- `extends` means the target deepens the source.\n"
    "- Never emit an edge whose source equals its target.\n"
    "- Never emit a cycle: prerequisite edges must form a DAG.\n"
    "- Prefer fewer, higher-value edges over a dense mesh; 0.6-1.2 prerequisite "
    "edges per node is a healthy density.\n\n"
    "Every id you reference must appear in the node list you are given.\n\n"
    + _JSON_RULES
)


def build_relation_prompt(
    request: GeneratePlanRequest,
    goal_analysis: GoalAnalysis,
    node_lines: str,
) -> str:
    return (
        "Define dependency relations between these nodes.\n\n"
        + _context_block(request, goal_analysis=goal_analysis)
        + "\n\nNODES (id | name | difficulty):\n"
        + node_lines
        + "\n\nRemember: source = prerequisite (earlier), target = dependent (later)."
    )


# --------------------------------------------------------------- 阶段 5：学习阶段

PHASE_SYSTEM = (
    _SHARED_EXPERT
    + "\n\nYour task: group existing nodes into ordered learning phases, and name the "
    "whole plan.\n\n"
    "Rules:\n"
    "- `order` starts at 1 and must be contiguous (1,2,3,...) with no gaps.\n"
    "- A prerequisite node must be assigned to an order <= the order of every node "
    "that depends on it. Same-phase co-existence is fine for independent nodes.\n"
    "- Every node must appear in exactly one phase. Do not omit nodes.\n"
    "- 1-6 phases is typical; do not create a phase with a single trivial node unless "
    "the node is genuinely a milestone.\n"
    "- `completion_criteria` should describe how the learner knows the phase is done.\n"
    "- `title` should name the concrete capability the learner gains, not the topic "
    "name (\"Ship a retrieval-augmented service\" beats \"Learn RAG\").\n\n"
    + _JSON_RULES
)


def build_phase_prompt(
    request: GeneratePlanRequest,
    goal_analysis: GoalAnalysis,
    node_lines: str,
    prerequisite_lines: str,
) -> str:
    return (
        "Group these nodes into ordered learning phases.\n\n"
        + _context_block(request, goal_analysis=goal_analysis)
        + "\n\nNODES (id | difficulty | estimated_hours):\n"
        + node_lines
        + "\n\nPREREQUISITE EDGES (source -> target):\n"
        + (prerequisite_lines or "(none)")
        + "\n\nEvery node must be assigned to exactly one phase."
    )


__all__ = [
    "DOMAIN_SYSTEM",
    "GOAL_ANALYSIS_SYSTEM",
    "NODE_SYSTEM",
    "PHASE_SYSTEM",
    "PROMPT_VERSION",
    "RELATION_SYSTEM",
    "build_domain_prompt",
    "build_goal_analysis_prompt",
    "build_node_prompt",
    "build_phase_prompt",
    "build_relation_prompt",
]
