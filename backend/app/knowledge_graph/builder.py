"""GraphBuilder（§2.3/2.4/2.5）：把 plan + grounded evidence 组装成草稿建议。

关系类型映射（M4.2 三值 → M4.4 六值）：
- prerequisite → prerequisite（语义一致）
- related      → related_to
- extends      → implements
plan 里没有 contains/depends_on/contrasts_with，这三值由 AI/用户后续补充。
"""
from __future__ import annotations

from collections import defaultdict

from app.knowledge_graph.deduplicator import rule_candidates
from app.knowledge_graph.normalizer import canonicalize_all
from app.knowledge_graph.schemas import (
    ConflictRecord,
    ConflictType,
    EvidenceBindingSuggestion,
    EvidenceStatus,
    GraphDraftContent,
    GraphRelationSuggestion,
    GraphRelationType,
    MergeSuggestion,
)
from app.knowledge_plans.schemas import KnowledgePlanDraft

_PLAN_RELATION_MAP = {
    "prerequisite": GraphRelationType.PREREQUISITE,
    "related": GraphRelationType.RELATED_TO,
    "extends": GraphRelationType.IMPLEMENTS,
}


def map_relation(kind: str) -> GraphRelationType:
    return _PLAN_RELATION_MAP.get(kind, GraphRelationType.RELATED_TO)


def build_content(
    plan: KnowledgePlanDraft,
    *,
    grounded_claims: list[dict] | None = None,
) -> GraphDraftContent:
    """从 plan 与 M4.3 grounded 结果组装草稿（全部是建议）。"""
    nodes = canonicalize_all(plan.nodes)
    ref_set = {n.source_ref for n in nodes}

    relations: list[GraphRelationSuggestion] = []
    for rel in plan.relations:
        mapped = map_relation(
            rel.relation_type.value if hasattr(rel.relation_type, "value") else str(rel.relation_type)
        )
        relations.append(
            GraphRelationSuggestion(
                source_ref=rel.source_node_id,
                target_ref=rel.target_node_id,
                relation_type=mapped,
                weight=float(getattr(rel, "weight", 0.5) or 0.5),
                reason=getattr(rel, "reason", "") or "M4.2 计划关系映射",
            )
        )

    bindings: list[EvidenceBindingSuggestion] = []
    conflicts: list[ConflictRecord] = []
    claims = grounded_claims or []
    by_node: dict[str, list[dict]] = defaultdict(list)
    for c in claims:
        node_ref = c.get("node_ref") or c.get("node_id") or ""
        if node_ref in ref_set:
            by_node[node_ref].append(c)

    for node_ref, node_claims in by_node.items():
        by_status: dict[str, list[dict]] = defaultdict(list)
        for c in node_claims:
            status = c.get("evidence_status", "unsupported")
            by_status[status].append(c)
            if c.get("evidence_id"):
                bindings.append(
                    EvidenceBindingSuggestion(
                        node_ref=node_ref,
                        evidence_id=str(c["evidence_id"]),
                        claim=c.get("claim", ""),
                        evidence_status=status,  # type: ignore[arg-type]
                        source_chunk_id=str(c.get("source_chunk_id") or ""),
                        learning_source_id=str(c.get("learning_source_id") or ""),
                    )
                )

        # supported 与 conflicting/unsupported 并存 → 冲突记录，双方证据都保留。
        support = by_status.get("supported", [])
        oppose = by_status.get("conflicting", []) + by_status.get("unsupported", [])
        for a in support[:3]:
            for b in oppose[:3]:
                if a.get("claim") == b.get("claim"):
                    continue
                conflicts.append(
                    ConflictRecord(
                        node_ref=node_ref,
                        conflict_type=ConflictType.FACT,
                        claim_a=a.get("claim", ""),
                        claim_b=b.get("claim", ""),
                        evidence_a=str(a.get("evidence_id") or ""),
                        evidence_b=str(b.get("evidence_id") or ""),
                        reason="同一节点存在相互矛盾的证据状态",
                    )
                )

    merges: list[MergeSuggestion] = rule_candidates(nodes)

    return GraphDraftContent(
        nodes=nodes,
        relations=relations,
        evidence_bindings=bindings,
        merge_suggestions=merges,
        conflicts=conflicts,
    )
