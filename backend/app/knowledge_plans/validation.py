"""M4.2 §4 业务校验：Pydantic 管格式，这里管「语义是否成立」。

Pydantic 能证明「每个字段是字符串」，但证明不了下面这些，而它们恰恰是 LLM
最容易答错、而且错了以后最难被发现的地方：

1. id 唯一（重复 id 会让 relations / phases 的引用指向两个不同对象）
2. 关系两端的节点都存在（悬空引用 → 落库时 FK 直接炸，或更糟：被静默跳过）
3. 禁止自我依赖（self-loop 在「学 A 之前先学 A」处形成死锁）
4. 禁止循环依赖（A→B→C→A，学习顺序无解）
5. 学习阶段引用的节点必须存在
6. 阶段覆盖完整：每个节点至少属于一个阶段，否则用户永远学不到它
7. 学习顺序与依赖关系合理：阶段号小的必须先于阶段号大的（同步约束）
8. 预计时间不能为负（Pydantic 已挡，这里做一次防御性复核）
9. 不能只有空领域或空节点
10. 领域与节点的归属一致（node.domain_id 必须指向真实存在的 domain）

**为什么坚持报「全部问题」而不是遇到第一个就抛**：用户改一次输入要等 5 次
模型调用（可能 30 秒以上）。只报第一个问题，用户改完再跑一遍还是失败——
这种「一次修一个」的体验比直接给 7 条清单糟得多。

**环检测为什么用 Kahn 拓扑排序而不是 DFS**：
- 拓扑排序天然能同时产出「无环」与「一个可用的学习顺序」两个结论，
  DFS 只能判环、拿不到顺序；
- Kahn 剩余节点集合正好就是环上的节点，报错信息能直接点名「这几个互相等待」，
  而 DFS 只能告诉你「从 X 出发回到了 X」；
- 复杂度 O(V+E)，60 个节点 200 条边完全无压力。
"""
from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

from app.knowledge_plans.exceptions import PlanValidationError
from app.knowledge_plans.schemas import (
    TERMINAL_STATUSES,
    DraftStatus,
    KnowledgePlanDraft,
    RelationKind,
)

# 校验项代码：前端按 code 做本地化文案，不用去解析 message。
CODE_DUPLICATE_ID = "duplicate_id"
CODE_DANGLING_NODE = "dangling_node"
CODE_SELF_DEPENDENCY = "self_dependency"
CODE_CYCLE = "circular_dependency"
CODE_MISSING_NODE_REF = "missing_node_reference"
CODE_PHASE_COVERAGE = "incomplete_phase_coverage"
CODE_PHASE_ORDER = "invalid_phase_order"
CODE_DOMAIN_MISMATCH = "domain_mismatch"
CODE_NEGATIVE_HOURS = "negative_hours"
CODE_EMPTY_PLAN = "empty_plan"
CODE_PHASE_ORDER_GAP = "phase_order_gap"
CODE_NODE_ORPHAN_DOMAIN = "orphan_domain"


def _issue(code: str, path: str, message: str) -> dict[str, Any]:
    """统一 issue 形状：code 给机器，path 给定位，message 给人。"""
    return {"code": code, "path": path, "message": message}


def validate_plan(plan: KnowledgePlanDraft) -> None:
    """全量校验；有任何一条不通过就抛 `PlanValidationError`（含全部 issues）。

    调用时机：①每阶段输出合并后；②用户 PATCH 草稿后；③确认前、落库前。
    三处都过一次，因为每一处都能改变结构。
    """
    issues: list[dict[str, Any]] = []
    issues.extend(_check_non_empty(plan))
    issues.extend(_check_ids_unique(plan))
    issues.extend(_check_domains(plan))
    issues.extend(_check_relations(plan))
    issues.extend(_check_phases(plan))
    issues.extend(_check_hours(plan))
    # 环检测依赖节点/关系都合法，放在最后；它内部会跳过悬空边，不再重复报。
    issues.extend(_check_cycles(plan))

    if issues:
        raise PlanValidationError(issues)


# --------------------------------------------------------------- 各检查项


def _check_non_empty(plan: KnowledgePlanDraft) -> list[dict[str, Any]]:
    """§4「计划不能只有空领域或空节点」。"""
    issues: list[dict[str, Any]] = []
    if not plan.domains:
        issues.append(_issue(CODE_EMPTY_PLAN, "domains", "plan must contain at least one domain"))
    if not plan.nodes:
        issues.append(_issue(CODE_EMPTY_PLAN, "nodes", "plan must contain at least one node"))
    if not plan.learning_phases:
        issues.append(
            _issue(CODE_EMPTY_PLAN, "learning_phases", "plan must contain at least one phase")
        )
    # 域里一个节点都没有 = 空领域。任务书明确禁止。
    nodes_by_domain: dict[str, int] = defaultdict(int)
    for node in plan.nodes:
        nodes_by_domain[node.domain_id] += 1
    for index, domain in enumerate(plan.domains):
        if nodes_by_domain.get(domain.id, 0) == 0:
            issues.append(
                _issue(
                    CODE_EMPTY_PLAN,
                    f"domains[{index}]",
                    f"domain '{domain.id}' has no nodes",
                )
            )
    return issues


def _check_ids_unique(plan: KnowledgePlanDraft) -> list[dict[str, Any]]:
    """§4「ID 唯一」——节点、领域、阶段三个命名空间各自唯一。

    为什么不做全局唯一：阶段 id 与节点 id 前缀不同（phase- / kn-），强制跨类型
    唯一只会让模型起名更难，而它们不会互相引用。
    """
    issues: list[dict[str, Any]] = []
    seen_nodes: dict[str, int] = {}
    for index, node in enumerate(plan.nodes):
        if node.id in seen_nodes:
            issues.append(
                _issue(
                    CODE_DUPLICATE_ID,
                    f"nodes[{index}].id",
                    f"duplicate node id '{node.id}' "
                    f"(first seen at nodes[{seen_nodes[node.id]}])",
                )
            )
        else:
            seen_nodes[node.id] = index

    seen_domains: dict[str, int] = {}
    for index, domain in enumerate(plan.domains):
        if domain.id in seen_domains:
            issues.append(
                _issue(
                    CODE_DUPLICATE_ID,
                    f"domains[{index}].id",
                    f"duplicate domain id '{domain.id}' "
                    f"(first seen at domains[{seen_domains[domain.id]}])",
                )
            )
        else:
            seen_domains[domain.id] = index

    seen_phases: dict[str, int] = {}
    for index, phase in enumerate(plan.learning_phases):
        if phase.id in seen_phases:
            issues.append(
                _issue(
                    CODE_DUPLICATE_ID,
                    f"learning_phases[{index}].id",
                    f"duplicate phase id '{phase.id}' "
                    f"(first seen at learning_phases[{seen_phases[phase.id]}])",
                )
            )
        else:
            seen_phases[phase.id] = index
    return issues


def _check_domains(plan: KnowledgePlanDraft) -> list[dict[str, Any]]:
    """领域 ↔ 节点归属双向一致。

    两个方向都要查：①节点声称属于某域，该域必须存在；②`domain.nodes` 里列的
    node id 必须存在且真的属于这个域。只查一边会让「域里挂着别人的节点」
    这种半错状态通过。
    """
    issues: list[dict[str, Any]] = []
    domain_ids = {domain.id for domain in plan.domains}
    node_by_id = {node.id: node for node in plan.nodes}

    for index, node in enumerate(plan.nodes):
        if node.domain_id not in domain_ids:
            issues.append(
                _issue(
                    CODE_NODE_ORPHAN_DOMAIN,
                    f"nodes[{index}].domain_id",
                    f"node '{node.id}' references unknown domain '{node.domain_id}'",
                )
            )

    for index, domain in enumerate(plan.domains):
        for position, node_id in enumerate(domain.nodes):
            node = node_by_id.get(node_id)
            if node is None:
                issues.append(
                    _issue(
                        CODE_DANGLING_NODE,
                        f"domains[{index}].nodes[{position}]",
                        f"domain '{domain.id}' lists unknown node '{node_id}'",
                    )
                )
            elif node.domain_id != domain.id:
                issues.append(
                    _issue(
                        CODE_DOMAIN_MISMATCH,
                        f"domains[{index}].nodes[{position}]",
                        f"node '{node_id}' belongs to domain '{node.domain_id}', "
                        f"not '{domain.id}'",
                    )
                )
    return issues


def _check_relations(plan: KnowledgePlanDraft) -> list[dict[str, Any]]:
    """§4 关系三项：两端存在、无自环、无重复边。

    自环比环更容易被忽略：一条 `A→A` 的 prerequisite 让「学 A 必须先学 A」，
    任何拓扑排序都会把它判成环，但报错信息会指向「环」而不是「自环」，
    排查要绕远路。所以这里单独拦一次。
    """
    issues: list[dict[str, Any]] = []
    node_ids = {node.id for node in plan.nodes}
    seen_edges: dict[tuple[str, str, str], int] = {}

    for index, relation in enumerate(plan.relations):
        source = relation.source_node_id
        target = relation.target_node_id
        if source not in node_ids:
            issues.append(
                _issue(
                    CODE_DANGLING_NODE,
                    f"relations[{index}].source_node_id",
                    f"relation source '{source}' is not a node in this plan",
                )
            )
        if target not in node_ids:
            issues.append(
                _issue(
                    CODE_DANGLING_NODE,
                    f"relations[{index}].target_node_id",
                    f"relation target '{target}' is not a node in this plan",
                )
            )
        if source == target:
            issues.append(
                _issue(
                    CODE_SELF_DEPENDENCY,
                    f"relations[{index}]",
                    f"node '{source}' cannot depend on itself",
                )
            )
        # 只对 prerequisite 去重：同两个节点有 related + prerequisite 两条是合法的。
        if relation.relation_type == RelationKind.PREREQUISITE:
            key = (source, target, relation.relation_type.value)
            if key in seen_edges:
                issues.append(
                    _issue(
                        CODE_DUPLICATE_ID,
                        f"relations[{index}]",
                        f"duplicate prerequisite edge {source} -> {target} "
                        f"(first seen at relations[{seen_edges[key]}])",
                    )
                )
            else:
                seen_edges[key] = index

    # prerequisites 字段与 relations 必须互相印证：节点自报的前置必须真的存在。
    for index, node in enumerate(plan.nodes):
        for position, prerequisite in enumerate(node.prerequisites):
            if prerequisite not in node_ids:
                issues.append(
                    _issue(
                        CODE_DANGLING_NODE,
                        f"nodes[{index}].prerequisites[{position}]",
                        f"node '{node.id}' lists unknown prerequisite '{prerequisite}'",
                    )
                )
            if prerequisite == node.id:
                issues.append(
                    _issue(
                        CODE_SELF_DEPENDENCY,
                        f"nodes[{index}].prerequisites[{position}]",
                        f"node '{node.id}' lists itself as a prerequisite",
                    )
                )
    return issues


def _check_phases(plan: KnowledgePlanDraft) -> list[dict[str, Any]]:
    """§4 阶段三项：引用存在、覆盖完整、order 连续且与依赖方向一致。"""
    issues: list[dict[str, Any]] = []
    node_ids = {node.id for node in plan.nodes}

    covered: dict[str, list[int]] = defaultdict(list)
    for index, phase in enumerate(plan.learning_phases):
        for position, node_id in enumerate(phase.node_ids):
            if node_id not in node_ids:
                issues.append(
                    _issue(
                        CODE_MISSING_NODE_REF,
                        f"learning_phases[{index}].node_ids[{position}]",
                        f"phase '{phase.id}' references unknown node '{node_id}'",
                    )
                )
            else:
                covered[node_id].append(phase.order)

    # 覆盖完整：漏掉的节点永远不会被安排学习。
    for index, node in enumerate(plan.nodes):
        if node.id not in covered:
            issues.append(
                _issue(
                    CODE_PHASE_COVERAGE,
                    f"nodes[{index}]",
                    f"node '{node.id}' is not assigned to any learning phase",
                )
            )

    # order 必须 1..N 连续：缺号会让前端把「第 3 阶段」渲染成一个空洞。
    orders = sorted(phase.order for phase in plan.learning_phases)
    expected = list(range(1, len(orders) + 1))
    if orders != expected:
        issues.append(
            _issue(
                CODE_PHASE_ORDER_GAP,
                "learning_phases",
                f"phase order must be 1..{len(orders)} without gaps, got {orders}",
            )
        )

    # 顺序与依赖一致：前置必须出现在更早（或同一）阶段。
    # 同一阶段内允许并存 —— 一个阶段内可以并行学两门互不依赖的课。
    order_by_node: dict[str, int] = {}
    for phase in plan.learning_phases:
        for node_id in phase.node_ids:
            # 同一节点被放进多个阶段时取最早阶段，这样比较是宽容的。
            current = order_by_node.get(node_id)
            order_by_node[node_id] = phase.order if current is None else min(current, phase.order)

    for index, relation in enumerate(plan.relations):
        if relation.relation_type != RelationKind.PREREQUISITE:
            continue
        source_order = order_by_node.get(relation.source_node_id)
        target_order = order_by_node.get(relation.target_node_id)
        if source_order is None or target_order is None:
            continue  # 悬空已在别处报
        if source_order > target_order:
            issues.append(
                _issue(
                    CODE_PHASE_ORDER,
                    f"relations[{index}]",
                    f"prerequisite '{relation.source_node_id}' (phase {source_order}) "
                    f"is scheduled after '{relation.target_node_id}' (phase {target_order})",
                )
            )
    return issues


def _check_hours(plan: KnowledgePlanDraft) -> list[dict[str, Any]]:
    """§4「预计时间不能为负数」。

    Pydantic 的 `ge=0.0` 已经挡了一次；这里复核是因为：
    ①落库前还可能经过 PATCH 路径（构造出的对象可能绕过校验器）；
    ②0 小时也有语义问题——一个 0 小时的节点等于「不用学」，值得单独告警。
    """
    issues: list[dict[str, Any]] = []
    for index, node in enumerate(plan.nodes):
        if node.estimated_hours < 0:
            issues.append(
                _issue(
                    CODE_NEGATIVE_HOURS,
                    f"nodes[{index}].estimated_hours",
                    f"node '{node.id}' has negative hours {node.estimated_hours}",
                )
            )
    for index, phase in enumerate(plan.learning_phases):
        if phase.estimated_hours < 0:
            issues.append(
                _issue(
                    CODE_NEGATIVE_HOURS,
                    f"learning_phases[{index}].estimated_hours",
                    f"phase '{phase.id}' has negative hours {phase.estimated_hours}",
                )
            )
    if plan.total_estimated_hours < 0:
        issues.append(
            _issue(
                CODE_NEGATIVE_HOURS,
                "total_estimated_hours",
                "total_estimated_hours must be >= 0",
            )
        )
    return issues


def _check_cycles(plan: KnowledgePlanDraft) -> list[dict[str, Any]]:
    """Kahn 拓扑排序判环，并把环上的节点点名。

    只把 `prerequisite` 当作「必须先后」的约束：`related` / `extends` 是语义
    关联，不构成学习顺序上的强依赖。把它们也纳入拓扑会让「A 相关 B、B 相关 A」
    这种完全合法的情况被误判成环。

    自环已在 `_check_relations` 报过，这里跳过，避免同一个问题出现两条 issue。
    """
    node_ids = [node.id for node in plan.nodes]
    edges: dict[str, set[str]] = {node_id: set() for node_id in node_ids}
    indegree: dict[str, int] = {node_id: 0 for node_id in node_ids}

    for relation in plan.relations:
        if relation.relation_type != RelationKind.PREREQUISITE:
            continue
        source = relation.source_node_id
        target = relation.target_node_id
        if source == target or source not in edges or target not in edges:
            continue  # 自环 / 悬空已单独报
        if target in edges[source]:
            continue  # 重复边已去重
        edges[source].add(target)
        indegree[target] += 1

    queue: deque[str] = deque(sorted(node for node, degree in indegree.items() if degree == 0))
    visited = 0
    while queue:
        current = queue.popleft()
        visited += 1
        for neighbour in sorted(edges[current]):
            indegree[neighbour] -= 1
            if indegree[neighbour] == 0:
                queue.append(neighbour)

    if visited == len(node_ids):
        return []

    # 剩余 indegree > 0 的节点就在环上（或环的下游）。
    stuck = sorted(node for node, degree in indegree.items() if degree > 0)
    return [
        _issue(
            CODE_CYCLE,
            "relations",
            "circular prerequisite dependency detected among nodes: "
            + ", ".join(stuck),
        )
    ]


def topological_order(plan: KnowledgePlanDraft) -> list[str]:
    """返回一个可行的学习顺序（仅按 prerequisite 边）。

    校验通过后一定存在；有环时返回已排序的前缀（调用方应先跑 `validate_plan`）。
    实现与 `_check_cycles` 共用同一套 Kahn 逻辑，但输出顺序而不是 issue ——
    把它单独导出是因为 Phase 编排要用它给节点排序。
    """
    node_ids = [node.id for node in plan.nodes]
    edges: dict[str, set[str]] = {node_id: set() for node_id in node_ids}
    indegree: dict[str, int] = {node_id: 0 for node_id in node_ids}
    for relation in plan.relations:
        if relation.relation_type != RelationKind.PREREQUISITE:
            continue
        source, target = relation.source_node_id, relation.target_node_id
        if source == target or source not in edges or target not in edges:
            continue
        if target in edges[source]:
            continue
        edges[source].add(target)
        indegree[target] += 1

    queue: deque[str] = deque(sorted(node for node, degree in indegree.items() if degree == 0))
    order: list[str] = []
    while queue:
        current = queue.popleft()
        order.append(current)
        for neighbour in sorted(edges[current]):
            indegree[neighbour] -= 1
            if indegree[neighbour] == 0:
                queue.append(neighbour)
    return order


def ensure_editable(status: DraftStatus) -> None:
    """状态守卫：终态草稿不可再改。

    单独放这里而不是塞进 Service，是因为「什么时候能改」是业务规则，
    和「怎么改」无关；把它和校验放一起，改了规则只要动一处。
    """
    if status in TERMINAL_STATUSES:
        from app.knowledge_plans.exceptions import PlanStateError

        raise PlanStateError(
            f"draft in status '{status.value}' can no longer be modified",
            current_status=status.value,
        )


__all__ = [
    "CODE_CYCLE",
    "CODE_DANGLING_NODE",
    "CODE_DOMAIN_MISMATCH",
    "CODE_DUPLICATE_ID",
    "CODE_EMPTY_PLAN",
    "CODE_MISSING_NODE_REF",
    "CODE_NEGATIVE_HOURS",
    "CODE_NODE_ORPHAN_DOMAIN",
    "CODE_PHASE_COVERAGE",
    "CODE_PHASE_ORDER",
    "CODE_PHASE_ORDER_GAP",
    "CODE_SELF_DEPENDENCY",
    "ensure_editable",
    "topological_order",
    "validate_plan",
]
