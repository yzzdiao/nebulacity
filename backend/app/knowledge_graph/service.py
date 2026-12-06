"""GraphService：Knowledge Brain 的编排层（M4.4 §2）。

职责边界：
- 这里只做编排与业务规则（取输入 → 标准化 → 去重建议 → 组装 → 校验 → 草稿流转 → commit）；
- LLM 只在 build 阶段被调用一次，产出 merge suggestion 候选，不碰正式表；
- 全部写路径经 GraphStore，PG 与 Mock 走同一套逻辑，差异只在 Store 实现；
- owner 在每个入口显式传入，并贯穿到所有下游查询。

状态机：
  build  → ready_for_review
  patch  → ready_for_review（revision+1）
  validate → 保持原状态，只刷新 validation
  commit → committed（终态，幂等）
  reject → rejected（终态）
"""
from __future__ import annotations

from typing import Any

from app.acquisition.store import AcquisitionStorePort
from app.knowledge_graph.builder import build_content
from app.knowledge_graph.deduplicator import DEDUP_PROMPT_VERSION, semantic_candidates
from app.knowledge_graph.exceptions import (
    GraphNotFoundError,
    GraphStateError,
    GraphValidationError,
    GraphVersionConflictError,
)
from app.knowledge_graph.schemas import (
    TERMINAL_DRAFT_STATUSES,
    BuildGraphRequest,
    BuildGraphResponse,
    CommitRequest,
    ConflictRecord,
    ConflictStatus,
    DraftChangeSummary,
    GenerationTrace,
    GraphDraftContent,
    GraphDraftDetail,
    GraphDraftStatus,
    GraphVersionDetail,
    GraphVersionSummary,
    UpdateDraftRequest,
    ValidationReport,
)
from app.knowledge_graph.store import GraphStore, dedupe_slug_for
from app.knowledge_graph.validator import validate_draft
from app.knowledge_plans.schemas import KnowledgePlanDraft
from app.knowledge_plans.store import PlanDraftStore


def _summary_for(content: GraphDraftContent) -> DraftChangeSummary:
    return DraftChangeSummary(
        added_nodes=len(content.nodes),
        added_relations=len(content.relations),
        added_evidence=len(content.evidence_bindings),
        merged_nodes=sum(1 for m in content.merge_suggestions if m.decision == "accepted"),
        conflicts=len(content.conflicts),
    )


def _grounded_claim_dicts(
    acquisition_store: AcquisitionStorePort,
    owner: str,
    job_ids: list[str],
    *,
    node_hint: str = "",
) -> list[dict[str, Any]]:
    """把 M4.3 job 的 evidence + grounding 摊平成 builder 可消费的 claim 列表。

    grounding 结果本身没有 evidence_id（它是按 claim 文本描述状态的），因此
    用 claim 文本回连 evidence.slug；节点引用优先用 job.knowledge_node_id，
    让「没有显式 node_ref 的 M4.3 证据」也能落到图上。
    """
    claims: list[dict[str, Any]] = []
    for job_id in job_ids:
        try:
            job = acquisition_store.get_job(job_id, owner=owner)
        except Exception:
            continue  # 输入校验阶段已标出无效 job；这里不让它打断 build
        evidences = acquisition_store.list_job_evidence(job_id, owner=owner)
        fallback_node = job.knowledge_node_id or node_hint or ""
        for ev in evidences:
            claims.append(
                {
                    "node_ref": fallback_node,
                    "evidence_id": ev.slug,
                    "claim": ev.claim,
                    "evidence_status": ev.evidence_status,
                    "source_chunk_id": ev.chunk_id,
                    "learning_source_id": ev.source_id,
                }
            )
    return claims


class GraphService:
    """知识图谱草稿/版本编排。所有方法强制 owner。"""

    def __init__(
        self,
        store: GraphStore,
        *,
        plan_store: PlanStorePort,
        acquisition_store: AcquisitionStorePort,
        ai_service: Any | None = None,
    ) -> None:
        self.store = store
        self.plan_store = plan_store
        self.acquisition_store = acquisition_store
        self.ai_service = ai_service

    # ------------------------------------------------------------ build

    def _resolve_plan(self, plan_id: str, *, owner: str):
        """按真实草稿 ID 取；取不到再按 M4.2 的 dedupe_key 定位。

        M4.2 对外暴露的 plan_id 既可能是草稿 UUID，也可能是用户建计划时的
        dedupe_key（同一目标的稳定业务键）。两者都接受，且都强制 owner 隔离。
        """
        try:
            return self.plan_store.get(plan_id, owner=owner)
        except Exception:
            pass
        for draft in self.plan_store.list_for_owner(owner=owner, limit=200):
            if draft.dedupe_key == plan_id and draft.plan is not None:
                return draft
        raise GraphNotFoundError(f"plan {plan_id} not found")

    async def build(self, *, owner: str, request: BuildGraphRequest) -> BuildGraphResponse:
        plan_draft = self._resolve_plan(request.plan_id, owner=owner)
        plan: KnowledgePlanDraft | None = plan_draft.plan
        if plan is None:
            raise GraphValidationError(
                f"plan {request.plan_id} has no generated content yet",
                issues=[{"code": "PLAN_REFERENCE", "object_id": request.plan_id,
                         "message": "计划尚未生成完成", "severity": "error"}],
            )

        grounded = _grounded_claim_dicts(
            self.acquisition_store, owner, request.job_ids,
            node_hint=plan.nodes[0].id if plan.nodes else "",
        )
        content = build_content(plan, grounded_claims=grounded)

        trace = GenerationTrace(prompt_version=DEDUP_PROMPT_VERSION)
        if request.use_ai_dedup and self.ai_service is not None and content.nodes:
            pairs = [
                (m.keep_ref, m.merge_ref)
                for m in content.merge_suggestions
                if m.relation_kind == "highly_related_not_mergeable"
            ]
            suggestions, ai_trace = await semantic_candidates(self.ai_service, content.nodes, pairs)
            if suggestions:
                by_pair = {(s.keep_ref, s.merge_ref): s for s in content.merge_suggestions}
                for suggestion in suggestions:
                    by_pair[(suggestion.keep_ref, suggestion.merge_ref)] = suggestion
                content.merge_suggestions = list(by_pair.values())
            trace = GenerationTrace(
                prompt_version=str(ai_trace.get("prompt_version", DEDUP_PROMPT_VERSION)),
                provider=str(ai_trace.get("provider", "")),
                model=str(ai_trace.get("model", "")),
                input_tokens=ai_trace.get("input_tokens"),
                output_tokens=ai_trace.get("output_tokens"),
                latency_ms=ai_trace.get("latency_ms"),
            )

        # 证据真源是 M4.3 acquisition store，不是草稿自己生成的 binding 列表。
        real_evidence = [ev for job in request.job_ids
                         for ev in self.acquisition_store.list_job_evidence(job, owner=owner)]
        validation = self._validate(
            content,
            known_evidence_ids={ev.slug for ev in real_evidence},
            evidence_claims={ev.slug: ev.claim for ev in real_evidence},
        )

        graph_id = request.graph_id.strip() or f"graph-{owner}"
        dedupe_slug = dedupe_slug_for(request.plan_id, request.job_ids)
        record = self.store.create_draft(
            owner=owner, graph_id=graph_id, plan_id=request.plan_id,
            job_ids=list(request.job_ids), content=content,
            changes=_summary_for(content), trace=trace, dedupe_slug=dedupe_slug,
        )
        record = self.store.update_draft(
            record,
            status=GraphDraftStatus.READY_FOR_REVIEW,
            validation=validation,
        )
        return BuildGraphResponse(draft=record.detail(), validation=validation)

    # ------------------------------------------------------------ read

    def _validate(
        self,
        content: GraphDraftContent,
        *,
        known_evidence_ids: set[str] | None = None,
        evidence_claims: dict[str, str] | None = None,
    ) -> ValidationReport:
        return validate_draft(
            content,
            known_evidence_ids=known_evidence_ids,
            evidence_claims=evidence_claims,
            plan_exists=True,
            ownership_ok=True,
        )

    def get_draft(self, draft_id: str, *, owner: str) -> GraphDraftDetail:
        return self.store.get_draft(draft_id, owner=owner).detail()

    def get_changes(self, draft_id: str, *, owner: str) -> DraftChangeSummary:
        return self.store.get_draft(draft_id, owner=owner).changes

    def get_conflicts(self, draft_id: str, *, owner: str) -> list[ConflictRecord]:
        return list(self.store.get_draft(draft_id, owner=owner).content.conflicts)

    def validate(self, draft_id: str, *, owner: str) -> ValidationReport:
        record = self.store.get_draft(draft_id, owner=owner)
        real_evidence = [ev for job in record.job_ids
                         for ev in self.acquisition_store.list_job_evidence(job, owner=owner)]
        evidence_ids = {ev.slug for ev in real_evidence}
        evidence_claims = {ev.slug: ev.claim for ev in real_evidence}
        report = self._validate(
            record.content,
            known_evidence_ids=evidence_ids,
            evidence_claims=evidence_claims or None,
        )
        self.store.update_draft(record, validation=report)
        return report

    # ------------------------------------------------------------ patch

    def update_draft(self, draft_id: str, *, owner: str, request: UpdateDraftRequest) -> GraphDraftDetail:
        record = self.store.get_draft(draft_id, owner=owner)
        if record.status in TERMINAL_DRAFT_STATUSES:
            raise GraphStateError(
                f"draft in status '{record.status.value}' can no longer be modified",
                details={"currentStatus": record.status.value},
            )
        if request.expected_revision is not None and request.expected_revision != record.revision:
            raise GraphVersionConflictError(
                f"revision conflict: expected {request.expected_revision}, current {record.revision}"
            )

        content = record.content.model_copy(deep=True)
        for field in ("nodes", "relations", "evidence_bindings", "merge_suggestions", "rejections"):
            value = getattr(request, field)
            if value is not None:
                setattr(content, field, value)

        if request.conflict_resolutions:
            existing = {(c.node_ref, c.claim_a, c.claim_b): c for c in content.conflicts}
            for resolution in request.conflict_resolutions:
                key = (resolution.node_ref, resolution.claim_a, resolution.claim_b)
                target = existing.get(key)
                if target is None:
                    # 允许用 conflict_id == node_ref 的简写，只允许一个候选时才套用。
                    candidates = [c for c in content.conflicts if c.node_ref == resolution.conflict_id]
                    target = candidates[0] if len(candidates) == 1 else None
                if target is None:
                    raise GraphNotFoundError(f"conflict {resolution.conflict_id} not found in draft")
                target.status = resolution.status
                target.reason = resolution.reason
                if resolution.status is ConflictStatus.RESOLVED:
                    from datetime import datetime, timezone
                    target.resolved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

        # 证据真源在 M4.3 acquisition store；不能用草稿自己的 binding 当
        # known_evidence_ids —— 那样伪造的 ID 会「自证清白」通过校验。
        # 跨模块读一律带 owner：隔离由读取方自己这一侧保证，不假设上游已过滤。
        real_evidence = [
            ev for job in record.job_ids
            for ev in self.acquisition_store.list_job_evidence(job, owner=owner)
        ]
        report = self._validate(
            content,
            known_evidence_ids={ev.slug for ev in real_evidence},
            evidence_claims={ev.slug: ev.claim for ev in real_evidence},
        )
        self.store.update_draft(
            record,
            content=content,
            changes=_summary_for(content),
            revision=record.revision + 1,
            validation=report,
            status=GraphDraftStatus.READY_FOR_REVIEW,
        )
        return record.detail()

    def reject(self, draft_id: str, *, owner: str) -> GraphDraftDetail:
        record = self.store.get_draft(draft_id, owner=owner)
        if record.status in TERMINAL_DRAFT_STATUSES:
            raise GraphStateError(
                f"draft in status '{record.status.value}' is terminal",
                details={"currentStatus": record.status.value},
            )
        self.store.update_draft(record, status=GraphDraftStatus.REJECTED)
        return record.detail()

    # ------------------------------------------------------------ commit

    def commit(self, draft_id: str, *, owner: str, request: CommitRequest) -> GraphVersionDetail:
        record = self.store.get_draft(draft_id, owner=owner)
        if record.status is GraphDraftStatus.COMMITTED and record.committed_version is not None:
            # 幂等：重复 commit 直接返回已有版本，不再写第二份。
            return self.store.get_version(record.graph_id, record.committed_version, owner=owner).detail()
        if record.status is not GraphDraftStatus.READY_FOR_REVIEW:
            raise GraphStateError(
                f"draft in status '{record.status.value}' cannot be committed",
                details={"currentStatus": record.status.value},
            )
        if request.expected_revision is not None and request.expected_revision != record.revision:
            raise GraphVersionConflictError(
                f"revision conflict: expected {request.expected_revision}, current {record.revision}"
            )

        report = self.validate(draft_id, owner=owner)
        errors = report.errors
        if errors:
            raise GraphValidationError(
                f"draft has {len(errors)} validation error(s); commit blocked",
                issues=[i.model_dump(mode="json") for i in errors],
            )

        snapshot = record.content.model_dump(mode="json")
        decision = self.store.bind_decision(
            record.content, owner=owner, job_ids=list(record.job_ids)
        )
        version, _counts = self.store.commit_draft_atomic(
            record,
            version_no=self.store.next_version_no(record.graph_id),
            snapshot=snapshot,
            decision=decision,
            actor=request.actor.strip() or owner,
        )
        return version.detail()

    # ------------------------------------------------------------ versions

    def list_versions(self, graph_id: str, *, owner: str) -> list[GraphVersionSummary]:
        return [v.summary() for v in self.store.list_versions(graph_id, owner=owner)]

    def get_version(self, graph_id: str, version_no: int, *, owner: str) -> GraphVersionDetail:
        return self.store.get_version(graph_id, version_no, owner=owner).detail()


__all__ = ["GraphService"]
