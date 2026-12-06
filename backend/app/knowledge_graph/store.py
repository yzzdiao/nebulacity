"""GraphStore：草稿/版本/正式图的存储边界（M4.4）。

为什么又要一层 Store 而不是 Service 直接调 Repository：
- M4.4 的编排逻辑（build → validate → patch → commit）在 Mock 与 PG 下必须一致；
- M4.2/M4.3 的内存模块没有 PG 真值，API 在 REPOSITORY_BACKEND=mock 时仍要能跑；
- 把差异压到 Store 这一个边界，Service 里就不会长出 `if pg else mock` 的岔路。

PG 实现走 UnitOfWork，Repository 只 flush；内存实现用 RLock（M4.2 并发教训）。
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Protocol

from app.knowledge_graph.exceptions import GraphNotFoundError, GraphVersionConflictError
from app.knowledge_graph.schemas import (
    ConflictRecord,
    DraftChangeSummary,
    EvidenceBindingSuggestion,
    GenerationTrace,
    GraphDraftContent,
    GraphDraftDetail,
    GraphDraftStatus,
    GraphDraftSummary,
    GraphRelationSuggestion,
    GraphVersionDetail,
    GraphVersionSummary,
    ValidationReport,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dedupe_slug_for(plan_id: str, job_ids: list[str]) -> str:
    raw = plan_id + "|" + "|".join(sorted(job_ids))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@dataclass(slots=True)
class DraftRecord:
    draft_id: str
    owner: str
    graph_id: str
    plan_id: str
    job_ids: list[str]
    status: GraphDraftStatus
    revision: int
    content: GraphDraftContent
    changes: DraftChangeSummary
    validation: ValidationReport | None
    trace: GenerationTrace
    error_code: str | None = None
    error_message: str | None = None
    committed_version: int | None = None
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def detail(self) -> GraphDraftDetail:
        return GraphDraftDetail(
            draft_id=self.draft_id,
            owner=self.owner,
            graph_id=self.graph_id,
            status=self.status,
            revision=self.revision,
            plan_id=self.plan_id,
            job_ids=list(self.job_ids),
            content=self.content,
            changes=self.changes,
            validation=self.validation,
            trace=self.trace,
            committed_version=self.committed_version,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    def summary(self) -> GraphDraftSummary:
        return GraphDraftSummary(
            draft_id=self.draft_id,
            owner=self.owner,
            graph_id=self.graph_id,
            status=self.status,
            revision=self.revision,
            plan_id=self.plan_id,
            changes=self.changes,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )


@dataclass(slots=True)
class VersionRecord:
    graph_id: str
    version_no: int
    change_summary: DraftChangeSummary
    snapshot: dict[str, Any]
    created_by: str
    created_at: str
    binding_report: dict[str, Any] | None = None

    def detail(self) -> GraphVersionDetail:
        return GraphVersionDetail(
            graph_id=self.graph_id,
            version_no=self.version_no,
            change_summary=self.change_summary,
            snapshot=self.snapshot,
            created_by=self.created_by,
            created_at=self.created_at,
            binding_report=self.binding_report,
        )

    def summary(self) -> GraphVersionSummary:
        return GraphVersionSummary(
            graph_id=self.graph_id,
            version_no=self.version_no,
            change_summary=self.change_summary,
            created_by=self.created_by,
            created_at=self.created_at,
        )


class GraphStore(Protocol):
    """Service 依赖的存储端口。所有方法强制 owner。"""

    def create_draft(
        self, *, owner: str, graph_id: str, plan_id: str, job_ids: list[str],
        content: GraphDraftContent, changes: DraftChangeSummary,
        trace: GenerationTrace, dedupe_slug: str,
    ) -> DraftRecord: ...

    def get_draft(self, draft_id: str, *, owner: str) -> DraftRecord: ...

    def list_drafts(self, *, owner: str, limit: int) -> list[DraftRecord]: ...

    def update_draft(self, record: DraftRecord, **fields: Any) -> DraftRecord: ...

    def next_version_no(self, graph_id: str) -> int: ...

    def create_version(
        self, *, graph_id: str, owner: str, version_no: int,
        summary: DraftChangeSummary, snapshot: dict[str, Any], created_by: str,
    ) -> VersionRecord: ...

    def list_versions(self, graph_id: str, *, owner: str) -> list[VersionRecord]: ...

    def get_version(self, graph_id: str, version_no: int, *, owner: str) -> VersionRecord: ...

    def commit_draft_atomic(
        self, record: DraftRecord, *, version_no: int,
        snapshot: dict[str, Any], actor: str,
        decision: Any | None = None,
    ) -> tuple[VersionRecord, dict[str, Any]]: ...

    def bind_decision(
        self, content: GraphDraftContent, *, owner: str, job_ids: list[str]
    ) -> Any: ...


class InMemoryGraphStore:
    """进程级存储：Mock 后端与单测用。跨请求存活（与 M4.2/M4.3 同款）。"""

    def __init__(self) -> None:
        self._lock = RLock()
        self._drafts: dict[str, DraftRecord] = {}
        self._versions: dict[tuple[str, str, int], VersionRecord] = {}
        self._slug_index: dict[tuple[str, str], str] = {}
        self._seq = 0
        self._nodes: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._relations: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._bindings: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._conflicts: dict[tuple[str, str], list[dict[str, Any]]] = {}
        # 由装配层注入：`(slug, owner) -> ResolvedEvidence | None`。None = 没接真源。
        self.evidence_lookup: Any | None = None

    def set_evidence_lookup(self, lookup: Any | None) -> None:
        """装配期注入证据查证器（deps_graph 在 Mock 后端挂内存版）。"""
        self.evidence_lookup = lookup

    def _next(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq:06d}"

    def create_draft(
        self, *, owner: str, graph_id: str, plan_id: str, job_ids: list[str],
        content: GraphDraftContent, changes: DraftChangeSummary,
        trace: GenerationTrace, dedupe_slug: str,
    ) -> DraftRecord:
        with self._lock:
            key = (owner, dedupe_slug)
            if key in self._slug_index:
                return self._drafts[self._slug_index[key]]
            draft_id = self._next("graph-draft")
            record = DraftRecord(
                draft_id=draft_id, owner=owner, graph_id=graph_id,
                plan_id=plan_id, job_ids=list(job_ids),
                status=GraphDraftStatus.PROCESSING, revision=1,
                content=content, changes=changes, validation=None, trace=trace,
            )
            self._drafts[draft_id] = record
            self._slug_index[key] = draft_id
            return record

    def get_draft(self, draft_id: str, *, owner: str) -> DraftRecord:
        with self._lock:
            record = self._drafts.get(draft_id)
            if record is None or record.owner != owner:
                # 跨 owner 与不存在同 404，不泄漏存在性。
                raise GraphNotFoundError(f"draft {draft_id} not found")
            return record

    def list_drafts(self, *, owner: str, limit: int) -> list[DraftRecord]:
        with self._lock:
            rows = [r for r in self._drafts.values() if r.owner == owner]
            rows.sort(key=lambda r: r.created_at, reverse=True)
            return rows[:limit]

    def update_draft(self, record: DraftRecord, **fields: Any) -> DraftRecord:
        with self._lock:
            for key, value in fields.items():
                setattr(record, key, value)
            record.updated_at = _now()
            return record

    def next_version_no(self, graph_id: str) -> int:
        with self._lock:
            return max(
                (v for (g, _o, v) in self._versions if g == graph_id), default=0
            ) + 1

    def create_version(
        self, *, graph_id: str, owner: str, version_no: int,
        summary: DraftChangeSummary, snapshot: dict[str, Any], created_by: str,
    ) -> VersionRecord:
        with self._lock:
            existing = self._versions.get((graph_id, owner, version_no))
            if existing is not None:
                raise GraphVersionConflictError(
                    f"version {version_no} of graph {graph_id} already exists"
                )
            record = VersionRecord(
                graph_id=graph_id, version_no=version_no,
                change_summary=summary, snapshot=snapshot,
                created_by=created_by, created_at=_now(),
            )
            self._versions[(graph_id, owner, version_no)] = record
            return record

    def list_versions(self, graph_id: str, *, owner: str) -> list[VersionRecord]:
        with self._lock:
            rows = [v for (g, o, _n), v in self._versions.items() if g == graph_id and o == owner]
            return sorted(rows, key=lambda v: v.version_no)

    def get_version(self, graph_id: str, version_no: int, *, owner: str) -> VersionRecord:
        with self._lock:
            record = self._versions.get((graph_id, owner, version_no))
            if record is None:
                raise GraphNotFoundError(
                    f"version {version_no} of graph {graph_id} not found"
                )
            return record

    def bind_decision(
        self, content: GraphDraftContent, *, owner: str, job_ids: list[str]
    ) -> Any:
        """内存后端的绑定判定。

        `self.evidence_lookup` 由装配层注入，签名 `(slug, owner) -> ResolvedEvidence|None`。
        没注入时退化成「按原样接受 + 报告标 validated=False」—— 不假装校验过，
        也不假装证据不存在。
        """
        from app.knowledge_graph.binding import evaluate_bindings

        lookup = self.evidence_lookup
        resolve = (lambda key: lookup(key, owner)) if lookup is not None else None
        return evaluate_bindings(
            content.evidence_bindings,
            node_refs={n.source_ref for n in content.nodes},
            owner=owner,
            job_ids=set(job_ids),
            resolve=resolve,
        )

    def commit_draft_atomic(
        self, record: DraftRecord, *, version_no: int,
        snapshot: dict[str, Any], actor: str,
        decision: Any | None = None,
    ) -> tuple[VersionRecord, dict[str, Any]]:
        """内存版：版本 + 正式图 + 草稿状态在同一把锁下更新（模拟事务原子性）。"""
        with self._lock:
            existing = self._versions.get((record.graph_id, record.owner, version_no))
            if existing is not None:
                raise GraphVersionConflictError(
                    f"version {version_no} of graph {record.graph_id} already exists"
                )
            content = record.content
            if decision is None:
                decision = self.bind_decision(
                    content, owner=record.owner, job_ids=list(record.job_ids)
                )
            if not decision.can_commit:
                from app.knowledge_graph.exceptions import GraphValidationError

                raise GraphValidationError(
                    f"{len(decision.missing_required)} required evidence binding(s) could not be verified",
                    issues=decision.issues(),
                )

            key = (record.owner, record.graph_id)
            bindings = [
                {
                    **outcome.binding.model_dump(mode="json"),
                    "resolvedEvidenceId": (
                        outcome.resolved.db_evidence_id if outcome.resolved else outcome.binding.evidence_id
                    ),
                }
                for outcome in decision.accepted
            ]
            version = VersionRecord(
                graph_id=record.graph_id, version_no=version_no,
                change_summary=record.changes, snapshot=snapshot,
                created_by=actor, created_at=_now(),
                binding_report=decision.report(),
            )
            self._versions[(record.graph_id, record.owner, version_no)] = version
            self._nodes[key] = [n.model_dump(mode="json") for n in content.nodes]
            self._relations[key] = [r.model_dump(mode="json") for r in content.relations]
            self._bindings[key] = bindings
            self._conflicts[key] = [c.model_dump(mode="json") for c in content.conflicts]
            record.status = GraphDraftStatus.COMMITTED
            record.committed_version = version_no
            record.updated_at = _now()
            return version, {
                "nodes": len(self._nodes[key]),
                "relations": len(self._relations[key]),
                "bindings": len(bindings),
                "conflicts": len(self._conflicts[key]),
                "skippedBindings": len(decision.rejected),
                "bindingReport": decision.report(),
            }

    def clear(self) -> None:
        with self._lock:
            self._drafts.clear()
            self._versions.clear()
            self._slug_index.clear()
            self._nodes.clear()
            self._relations.clear()
            self._bindings.clear()
            self._conflicts.clear()
            self._seq = 0


__all__ = [
    "DraftRecord",
    "GraphStore",
    "InMemoryGraphStore",
    "VersionRecord",
    "dedupe_slug_for",
]
