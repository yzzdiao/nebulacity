"""GraphValidator（§2.7）：9 项结构化校验。

结果不是字符串，而是 ValidationIssue{code, object_id, message, severity}。
DAG 只管 prerequisite/contains/depends_on；related_to 允许环。
"""
from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

from app.knowledge_graph.schemas import (
    DAG_RELATION_TYPES,
    ConflictRecord,
    EvidenceBindingSuggestion,
    GraphDraftContent,
    GraphRelationSuggestion,
    GraphRelationType,
    Severity,
    ValidationIssue,
    ValidationReport,
)


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dag_cycles(relations: list[GraphRelationSuggestion]) -> list[list[str]]:
    """Kahn 拓扑；返回无法消解的环（残留入度节点）。"""
    refs = {r.source_ref for r in relations} | {r.target_ref for r in relations}
    indeg: dict[str, int] = {r: 0 for r in refs}
    adj: dict[str, list[str]] = defaultdict(list)
    for rel in relations:
        if rel.relation_type not in DAG_RELATION_TYPES:
            continue
        adj[rel.source_ref].append(rel.target_ref)
        indeg[rel.target_ref] += 1
    q = deque([r for r, d in indeg.items() if d == 0])
    while q:
        cur = q.popleft()
        for nxt in adj.get(cur, []):
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                q.append(nxt)
    return [[r for r in refs if indeg[r] > 0]] if any(indeg.values()) else []


def validate_draft(
    content: GraphDraftContent,
    *,
    known_evidence_ids: set[str] | None = None,
    evidence_claims: dict[str, str] | None = None,
    plan_exists: bool = True,
    ownership_ok: bool = True,
) -> ValidationReport:
    issues: list[ValidationIssue] = []
    refs: set[str] = set()
    ref_counts: dict[str, int] = defaultdict(int)

    for node in content.nodes:
        if not node.source_ref or not node.canonical_name:
            issues.append(ValidationIssue(code="NODE_REFERENCE", object_id=node.source_ref,
                                          message="节点引用或名称为空", severity=Severity.ERROR))
        if ref_counts[node.source_ref] > 0:
            issues.append(ValidationIssue(code="DUPLICATE", object_id=node.source_ref,
                                          message="草稿中存在重复节点引用", severity=Severity.ERROR))
        ref_counts[node.source_ref] += 1
        refs.add(node.source_ref)

    # 名称/别名重复
    name_map: dict[str, str] = {}
    for node in content.nodes:
        from app.knowledge_graph.normalizer import name_key
        for key in {name_key(node.canonical_name)} | {name_key(a) for a in node.aliases}:
            if key in name_map and name_map[key] != node.source_ref:
                issues.append(ValidationIssue(
                    code="DUPLICATE", object_id=node.source_ref,
                    message=f"名称/别名与节点 {name_map[key]} 重复", severity=Severity.WARNING,
                ))
            else:
                name_map[key] = node.source_ref

    seen_edges: set[tuple[str, str, str]] = set()
    for rel in content.relations:
        if rel.source_ref not in refs or rel.target_ref not in refs:
            issues.append(ValidationIssue(
                code="NODE_REFERENCE", object_id=f"{rel.source_ref}->{rel.target_ref}",
                message="关系端点在草稿节点中不存在", severity=Severity.ERROR,
            ))
        if rel.source_ref == rel.target_ref:
            issues.append(ValidationIssue(
                code="SELF_LOOP", object_id=rel.source_ref,
                message="不允许自关联", severity=Severity.ERROR,
            ))
        if not isinstance(rel.relation_type, GraphRelationType):
            issues.append(ValidationIssue(
                code="RELATION_TYPE", object_id=f"{rel.source_ref}->{rel.target_ref}",
                message="关系类型非法", severity=Severity.ERROR,
            ))
        edge = (rel.source_ref, rel.target_ref, rel.relation_type.value)
        if edge in seen_edges:
            issues.append(ValidationIssue(
                code="DUPLICATE", object_id=f"{rel.source_ref}->{rel.target_ref}",
                message="重复关系", severity=Severity.ERROR,
            ))
        seen_edges.add(edge)

    for cycle in dag_cycles(content.relations):
        issues.append(ValidationIssue(
            code="DAG", object_id=",".join(sorted(cycle)),
            message="prerequisite/contains/depends_on 关系存在循环依赖", severity=Severity.ERROR,
        ))

    for binding in content.evidence_bindings:
        if binding.node_ref not in refs:
            issues.append(ValidationIssue(
                code="NODE_REFERENCE", object_id=binding.node_ref,
                message="证据绑定指向不存在的节点", severity=Severity.ERROR,
            ))
        if known_evidence_ids is not None and binding.evidence_id not in known_evidence_ids:
            issues.append(ValidationIssue(
                code="EVIDENCE_REFERENCE", object_id=binding.evidence_id,
                message="证据 ID 在 M4.3 中不存在", severity=Severity.ERROR,
            ))
        if evidence_claims is not None:
            actual = evidence_claims.get(binding.evidence_id)
            if actual is not None and actual != binding.claim:
                issues.append(ValidationIssue(
                    code="CLAIM_EVIDENCE_CONSISTENCY", object_id=binding.evidence_id,
                    message="claim 与证据原始 claim 不一致", severity=Severity.ERROR,
                ))

    if not plan_exists:
        issues.append(ValidationIssue(
            code="PLAN_REFERENCE", object_id="plan",
            message="引用的 Knowledge Plan 不存在或不属于当前用户", severity=Severity.ERROR,
        ))
    if not ownership_ok:
        issues.append(ValidationIssue(
            code="OWNERSHIP", object_id="inputs",
            message="输入数据归属与当前 owner 不一致", severity=Severity.ERROR,
        ))

    return ValidationReport(
        valid=not any(i.severity == Severity.ERROR for i in issues),
        issues=issues,
        checked_at=_now(),
    )
