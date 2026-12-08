"""M5.2 的 Prompt 设计与版本管理（§5）。

**版本约定**（照 M4.2 `app/knowledge_plans/prompts.py` 的先例）

`PROMPT_VERSION` 只改「模型看得见的东西」：指令、示例、字段顺序、给模型的上下文
格式。改注释、改函数名、改 Python 变量不改版本号。理由：版本号要能回答「这份草稿
是按哪一版指令生成的」，如果它跟着代码重构乱跳，历史草稿就无法归因。

**语言策略**（同 M4.2）：提示词本身写英文 —— 主流 provider 对英文长指令的遵循度
更稳，中文指令在少数小模型上容易退化成复述输入。**输出语言由输入决定**，每段
system prompt 都明确要求「human-readable values 用图谱标签的语言」。

**为什么是三个阶段而不是一个**

一个 schema 同时要求「聚类 + 城区 + 建筑 + 房间 + 连接」时，任一字段错整份
作废（`AISchemaValidationError`，`retryable=False`）。拆成三段后每段只错一小块，
而且每段的错误都能按 §4.2/§4.3/§4.4 的确定性规则就地修复 —— 见
`clustering.py` / `districts.py` / `buildings.py` 里的 `_repair` 函数。

**为什么连接不交给模型**（§4.5）

`connection_kind_for()` 是查表（关系类型 × 是否跨区）。让模型选「这条 prerequisite
应该画成桥还是路」既没必要也不可复现 —— 关系类型已经唯一确定了它的空间语义。
模型在建筑阶段可以给「房间怎么组织」提建议，那是它擅长的语义判断。
"""
from __future__ import annotations

from app.world_planning.context import PlanningContext
from app.world_planning.schemas import PROMPT_VERSION, UserPlanningPreferences

#: 与 `PROMPT_VERSION` 保持一致，但单独导出给「按 prompt 版本分组统计」的代码用。
PROMPT_VERSION_LABEL = PROMPT_VERSION

_JSON_RULES = (
    "Output a single JSON object only. No prose, no markdown fences, no comments, "
    "no trailing commas. Every property name must match the schema exactly; do not "
    "invent extra fields."
)

#: 三个阶段的公共人设。刻意不写「你是世界级专家」这类空话 —— 空话占 token 且
#: 不改变行为；写清楚「输出会被程序校验」才能让模型收敛到保守答案。
_SHARED_FRAME = (
    "You are a curriculum cartographer. You convert a knowledge graph into a spatial "
    "plan for a 3D learning city. Your output is machine-validated and then rendered; "
    "anything you invent will be rejected, so prefer the literal content of the graph "
    "over your own creativity. Never output coordinates, identifiers with prefixes, or "
    "geometry — those are derived by deterministic code."
)

_LANGUAGE_RULE = (
    "Write all human-readable values (names, descriptions, themes) in the language used "
    "by the graph's labels. Keep identifiers and enum values exactly as given."
)


# ----------------------------------------------------------------- 阶段一：聚类

CLUSTER_SYSTEM = f"""{_SHARED_FRAME}

TASK: group the knowledge nodes into semantic clusters.

Rules:
1. A cluster is a set of nodes a learner would study together because they answer the
   same question or build the same capability.
2. Every node you were given MUST appear in exactly one cluster. Never drop a node and
   never put one node in two clusters.
3. Do not group by count. A cluster of 1 is correct when a node is genuinely standalone;
   a cluster of 12 is correct when they truly belong together. Splitting evenly is wrong.
4. Prefer domain cohesion: nodes from the same domain usually belong together, but move
   a node out when its content clearly belongs elsewhere.
5. Cluster names must be specific ("Async Execution Primitives"), never generic
   ("Miscellaneous", "Other Topics", "Group 1").
6. `theme` is one short phrase describing the shared idea; `semantic_purpose` explains
   what a learner gains from the cluster (one sentence).
7. `rationale` states which structural signal justified the grouping (shared domain,
   prerequisite chain, contrast pair, high co-degree).

{_LANGUAGE_RULE}

{_JSON_RULES}"""


def build_cluster_prompt(
    context: PlanningContext, *, preferences: UserPlanningPreferences | None = None
) -> str:
    """阶段一 prompt：结构摘要 + 分组要求。

    只给结构（ref / 名字 / 领域 / 类型 / 难度 / 度数），不给正文 —— 正文是 token
    杀手，而「谁和谁一组」由结构信号就能判断。
    """
    lines: list[str] = [
        f"Graph: {context.graph_id} @ version {context.graph_version}",
        f"Nodes: {context.node_count} (baseline to plan: {len(context.baseline_refs)})",
        f"Relations: {context.relation_count}",
        "",
        "NODES (ref | name | domain | category | difficulty | degree):",
    ]
    for bucket, nodes in context.prompt_domains():
        lines.append(f"\n## domain: {bucket.domain_id} ({bucket.size} nodes)")
        for node in nodes:
            lines.append(
                f"- {node.ref} | {_short(node.display_name)} | {bucket.domain_id} "
                f"| {node.category} | {node.difficulty} | {context.degree_of(node.ref)}"
            )

    relation_lines, _omitted = context.prompt_relation_lines(limit=300)
    if relation_lines:
        lines.append("\nRELATIONS (source -> target [type]):")
        lines.extend(relation_lines)

    if context.excluded:
        lines.append(
            "\nEXCLUDED BY USER (do not include these in any cluster): "
            + ", ".join(sorted(context.excluded))
        )

    if preferences is not None:
        lines.append("\nUSER PREFERENCES:")
        lines.append(f"- granularity: {preferences.cluster_granularity.value}")
        if preferences.notes:
            lines.append(f"- notes: {preferences.notes}")
        if preferences.excluded_node_refs:
            lines.append(
                "- the user asked to leave these out: "
                + ", ".join(preferences.excluded_node_refs)
            )

    lines.append(
        "\nReturn {\"clusters\": [{\"name\", \"theme\", \"semantic_purpose\", "
        "\"node_refs\", \"rationale\"}]}. Use node refs exactly as listed above."
    )
    return "\n".join(lines)


# ----------------------------------------------------------------- 阶段二：城区

DISTRICT_SYSTEM = f"""{_SHARED_FRAME}

TASK: assign the clusters you receive to city districts.

Rules:
1. A district is a themed area of the city. It should be larger than a cluster: usually
   2 or more clusters share a district, because a district with one cluster is a
   corridor, not an area.
2. Districts MUST NOT be structurally identical. Vary how many clusters each holds and
   write a distinct theme per district. If two districts would carry the same theme,
   merge them instead.
3. `name` names the area as a place ("Retrieval Quarter"), `theme` is the shared
   intellectual thread, `semantic_purpose` says what the city gains from this area.
4. Every cluster id you were given MUST appear in exactly one district. Do not invent
   cluster ids and do not drop any.
5. If the graph is small (fewer than 4 clusters), prefer 1 or 2 districts over forcing an
   even split — a city with two equal halves is more artificial than one organic center.
6. Order districts from most foundational to most advanced; the first district is where a
   newcomer starts.

{_LANGUAGE_RULE}

{_JSON_RULES}"""


def build_district_prompt(
    context: PlanningContext,
    *,
    clusters: list[dict[str, str]],
    preferences: UserPlanningPreferences | None = None,
) -> str:
    """阶段二 prompt：只给聚类结果（id / 名字 / 主题 / 成员数），不给成员明细。

    不给成员明细的理由：城区划分看的是「这几簇是什么关系」，成员明细会诱导模型
    重新做一次聚类（它会在 district 里重新分组成员，与阶段一冲突）。
    """
    lines: list[str] = [
        f"Graph: {context.graph_id} @ version {context.graph_version}",
        f"Clusters to place: {len(clusters)}",
        "",
        "CLUSTERS (id | name | theme | node count):",
    ]
    for cluster in clusters:
        lines.append(
            f"- {cluster['cluster_id']} | {cluster['name']} | "
            f"{cluster.get('theme', '')} | {cluster.get('node_count', '?')}"
        )

    if preferences is not None and preferences.district_count_hint:
        lines.append(
            f"\nThe user suggested about {preferences.district_count_hint} district(s); "
            "treat it as a soft hint, not a requirement."
        )
    if preferences is not None and preferences.preferred_district_names:
        lines.append(
            "Preferred district names (use them if they fit, rename otherwise): "
            + ", ".join(preferences.preferred_district_names)
        )

    lines.append(
        "\nReturn {\"districts\": [{\"name\", \"theme\", \"semantic_purpose\", "
        "\"description\", \"cluster_ids\"}]}."
    )
    return "\n".join(lines)


# ----------------------------------------------------------------- 阶段三：建筑

BUILDING_SYSTEM = f"""{_SHARED_FRAME}

TASK: for each district, decide which buildings it contains and which nodes each building
organizes internally.

Rules:
1. A building is a hub: it is anchored on ONE hub node (the node that represents the
   building's theme) and organizes OTHER nodes inside it as rooms. A single node is never
   its own building unless it is truly standalone.
2. `hub_ref` MUST be a node ref you were given, and it MUST NOT also appear in
   `node_refs` — the hub is the building, not a room inside it.
3. `node_refs` are the nodes this building organizes. Put them in `room_names` order:
   room_names[i] describes the group of nodes you intend to sit together, and the first
   `len(room_names)` nodes of `node_refs` are grouped in that order. Leave room_names empty
   to let the layout engine decide.
4. Every node you were given for a district MUST be assigned to exactly one building in
   that district. Do not drop nodes and do not assign the same node to two buildings.
5. Vary building count per district. A district with 20 nodes should not have the same
   number of buildings as a district with 3 nodes.
6. `building_theme` is the building's subject ("Vector Space Operations"), not its
   material. `semantic_purpose` says what a learner does inside.

{_LANGUAGE_RULE}

{_JSON_RULES}"""


def build_building_prompt(
    context: PlanningContext,
    *,
    districts: list[dict[str, str]],
    node_lines_by_district: dict[str, list[str]],
) -> str:
    """阶段三 prompt：给每区的节点清单（含度数），让模型决定 hub 与楼内组织。

    这是唯一必须看到节点名字的阶段 —— 「哪条概念该当这栋楼的题眼」需要读懂内容，
    阶段一的领域归类无法替代。
    """
    lines: list[str] = [
        f"Graph: {context.graph_id} @ version {context.graph_version}",
        f"Districts: {len(districts)}",
    ]
    for district in districts:
        district_id = district["district_id"]
        lines.append(
            f"\n## district {district_id} | {district['name']} | "
            f"theme: {district.get('theme', '')}"
        )
        members = node_lines_by_district.get(district_id) or []
        if not members:
            lines.append("- (no nodes)")
            continue
        lines.extend(members)
    lines.append(
        "\nReturn {\"districts\": [{\"district_id\", \"buildings\": [{\"name\", "
        "\"description\", \"building_theme\", \"semantic_purpose\", \"hub_ref\", "
        "\"node_refs\", \"room_names\"}]}]}. Include every district you were given."
    )
    return "\n".join(lines)


def _short(name: str, *, limit: int = 48) -> str:
    cleaned = " ".join((name or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1] + "…"


#: 每段的 token 上限。聚类要看全部节点所以最大；城区只看簇表；建筑最多（每区
#: 都要列节点），但输出比输入长，所以给得比聚类小一点。
STAGE_MAX_TOKENS: dict[str, int] = {
    "cluster": 3_200,
    "district": 1_600,
    "building": 3_200,
}

#: 阶段名常量，避免字符串漂移。
STAGE_CLUSTER = "cluster"
STAGE_DISTRICT = "district"
STAGE_BUILDING = "building"

__all__ = [
    "BUILDING_SYSTEM",
    "CLUSTER_SYSTEM",
    "DISTRICT_SYSTEM",
    "PROMPT_VERSION_LABEL",
    "STAGE_BUILDING",
    "STAGE_CLUSTER",
    "STAGE_DISTRICT",
    "STAGE_MAX_TOKENS",
    "build_building_prompt",
    "build_cluster_prompt",
    "build_district_prompt",
]
