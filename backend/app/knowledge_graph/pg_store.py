"""M4.4 PostgreSQL GraphStore 实现。

与 InMemoryGraphStore 实现同一个 GraphStore Protocol，差异全部压在这一层：
- 读路径直接用请求级 Session 查询；
- 写路径每个方法用一个 `unit_of_work(self.session)`（session 外部注入，不 close）；
- commit_draft_atomic 在一个 UoW 里完成版本 + 节点 + 关系 + 绑定 + 冲突 + 草稿状态，
  任何一步抛异常整体 rollback —— 这是 §8「原子性 / 失败回滚」的物理保证。

关于证据引用：M4.3 的证据是进程内 slug（如 ev-00000001），而 graph_evidence_bindings
的 evidence_id 是 UUID FK 指向 knowledge_evidence 表。因此只有「grounded 集合里出现、
且是合法 UUID、且 DB 中真实存在」的证据才会物化成绑定；其余计入 skippedBindings，
原始 claim/evidence 仍完整保留在草稿与版本快照里。这样既不伪造 FK，也不丢溯源信息。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.uow import unit_of_work
from app.knowledge_graph.exceptions import GraphNotFoundError, GraphVersionConflictError
from app.knowledge_graph.repository import GraphRepository
from app.knowledge_graph.schemas import (
    DraftChangeSummary,
    GraphDraftContent,
    GraphDraftStatus,
    ValidationReport,
)
from app.knowledge_graph.store import DraftRecord, VersionRecord
from app.models.acquisition import KnowledgeEvidenceModel
from app.models.knowledge_graph import GraphVersionModel


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def _to_record(model: Any) -> DraftRecord:
    return DraftRecord(
        draft_id=str(model.id),
        owner=model.owner,
        graph_id=model.graph_id,
        plan_id=model.plan_id,
        job_ids=list(model.job_ids or []),
        status=GraphDraftStatus(model.status),
        revision=model.revision,
        content=GraphDraftContent.model_validate(model.content or {}),
        changes=DraftChangeSummary.model_validate(model.changes or {}),
        validation=(
            ValidationReport.model_validate(model.validation) if model.validation else None
        ),
        trace=model.trace or {},
        error_code=model.error_code,
        error_message=model.error_message,
        committed_version=model.committed_version,
        created_at=model.created_at.isoformat(),
        updated_at=model.updated_at.isoformat(),
    )


def _to_version(model: GraphVersionModel) -> VersionRecord:
    return VersionRecord(
        graph_id=model.graph_id,
        version_no=model.version_no,
        change_summary=DraftChangeSummary.model_validate(model.change_summary or {}),
        snapshot=model.snapshot or {},
        created_by=model.created_by,
        created_at=model.created_at.isoformat(),
    )


def _serializable(value: Any) -> Any:
    """把 DTO / DTO 列表转成可写 JSONB 的原生结构。"""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, (list, tuple)):
        return [
            item.model_dump(mode="json") if hasattr(item, "model_dump") else item
            for item in value
        ]
    return value


class PgGraphStore:
    """GraphStore 的 PostgreSQL 实现。Session 由 deps 注入，生命周期不属于本类。"""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------ draft

    def create_draft(
        self, *, owner: str, graph_id: str, plan_id: str, job_ids: list[str],
        content: GraphDraftContent, changes: DraftChangeSummary,
        trace: Any, dedupe_slug: str,
    ) -> DraftRecord:
        with unit_of_work(self.session):
            trace_data = _serializable(trace)
            model = GraphRepository(self.session).create_draft(
                owner=owner,
                graph_id=graph_id,
                plan_id=plan_id,
                job_ids=job_ids,
                content=content,
                changes=changes,
                trace=trace_data,
                dedupe_slug=dedupe_slug,
            )
            return _to_record(model)

    def get_draft(self, draft_id: str, *, owner: str) -> DraftRecord:
        return _to_record(GraphRepository(self.session).get_draft(draft_id, owner))

    def list_drafts(self, *, owner: str, limit: int) -> list[DraftRecord]:
        return [
            _to_record(m) for m in GraphRepository(self.session).list_drafts(owner, limit)
        ]

    def update_draft(self, record: DraftRecord, **fields: Any) -> DraftRecord:
        with unit_of_work(self.session):
            repo = GraphRepository(self.session)
            model = repo.get_draft(record.draft_id, owner=record.owner)
            repo.update_draft(model, **{k: _serializable(v) for k, v in fields.items()})
            for key, value in fields.items():
                setattr(record, key, value)
            record.updated_at = _now()
        return record

    # ------------------------------------------------------------ version

    def next_version_no(self, graph_id: str) -> int:
        return GraphRepository(self.session).next_version_no(graph_id)

    def create_version(
        self, *, graph_id: str, owner: str, version_no: int,
        summary: DraftChangeSummary, snapshot: dict[str, Any], created_by: str,
    ) -> VersionRecord:
        with unit_of_work(self.session):
            model = GraphRepository(self.session).create_version(
                graph_id=graph_id, owner=owner, version_no=version_no,
                summary=summary, snapshot=snapshot, created_by=created_by,
            )
            return _to_version(model)

    def list_versions(self, graph_id: str, *, owner: str) -> list[VersionRecord]:
        models = self.session.scalars(
            select(GraphVersionModel)
            .where(GraphVersionModel.graph_id == graph_id, GraphVersionModel.owner == owner)
            .order_by(GraphVersionModel.version_no.asc())
        ).all()
        return [_to_version(m) for m in models]

    def get_version(self, graph_id: str, version_no: int, *, owner: str) -> VersionRecord:
        model = GraphRepository(self.session).find_version(graph_id, version_no, owner)
        if model is None:
            raise GraphNotFoundError(
                f"version {version_no} of graph {graph_id} not found"
            )
        return _to_version(model)

    # ------------------------------------------------------------ commit

    def commit_draft_atomic(
        self, record: DraftRecord, *, version_no: int,
        snapshot: dict[str, Any], grounded: list[dict[str, Any]], actor: str,
    ) -> tuple[VersionRecord, dict[str, int]]:
        """一个 UoW 内完成全部写入；任何失败整体 rollback。"""
        with unit_of_work(self.session):
            repo = GraphRepository(self.session)
            model = repo.get_draft(record.draft_id, owner=record.owner)

            # 冲突预检：同图同版本号已存在则拒绝（并发版本冲突）
            if repo.find_version(record.graph_id, version_no, record.owner) is not None:
                raise GraphVersionConflictError(
                    f"version {version_no} of graph {record.graph_id} already exists"
                )

            known = {str(g.get("evidence_id")) for g in grounded if g.get("evidence_id")}
            content = record.content

            # 先算好要写什么，任何一步失败都不落半截数据。
            repo.clear_graph_nodes(record.graph_id, record.owner)

            node_map: dict[str, uuid.UUID] = {}
            for node in content.nodes:
                created = repo.add_node(
                    graph_id=record.graph_id, owner=record.owner,
                    node=node, version_no=version_no,
                )
                node_map[node.source_ref] = created.id

            relation_count = 0
            for rel in content.relations:
                source_id = node_map.get(rel.source_ref)
                target_id = node_map.get(rel.target_ref)
                if source_id is None or target_id is None:
                    continue
                repo.add_relation(
                    graph_id=record.graph_id, owner=record.owner,
                    source_id=source_id, target_id=target_id,
                    relation_type=rel.relation_type.value,
                    weight=rel.weight,
                    evidence_status="supported" if any(
                        b.node_ref == rel.source_ref
                        and b.evidence_status.value == "supported"
                        for b in content.evidence_bindings
                    ) else "unsupported",
                )
                relation_count += 1

            binding_count = 0
            skipped_bindings = 0
            for binding in content.evidence_bindings:
                if binding.evidence_id not in known:
                    skipped_bindings += 1
                    continue
                evidence_id = _parse_uuid(binding.evidence_id)
                # 只物化 DB 真实存在的证据：内存 slug 与未持久化证据留痕不落库。
                if evidence_id is None or self.session.get(KnowledgeEvidenceModel, evidence_id) is None:
                    skipped_bindings += 1
                    continue
                chunk_id = _parse_uuid(binding.source_chunk_id)
                source_id = _parse_uuid(binding.learning_source_id)
                repo.add_binding(
                    graph_id=record.graph_id, owner=record.owner,
                    node_id=node_map.get(binding.node_ref) or uuid.UUID(int=0),
                    evidence_id=evidence_id,
                    claim=binding.claim,
                    status=binding.evidence_status.value,
                    chunk_id=chunk_id,
                    source_id=source_id,
                )
                binding_count += 1

            conflict_count = 0
            for conflict in content.conflicts:
                node_id = node_map.get(conflict.node_ref)
                if node_id is None:
                    continue
                repo.add_conflict(
                    graph_id=record.graph_id, owner=record.owner,
                    node_id=node_id, conflict=conflict,
                )
                conflict_count += 1

            version_model = repo.create_version(
                graph_id=record.graph_id, owner=record.owner,
                version_no=version_no, summary=record.changes,
                snapshot=snapshot, created_by=actor,
            )
            repo.update_draft(
                model,
                status=GraphDraftStatus.COMMITTED.value,
                committed_version=version_no,
                validation=_serializable(record.validation),
            )
            version = _to_version(version_model)

        return version, {
            "nodes": len(node_map),
            "relations": relation_count,
            "bindings": binding_count,
            "conflicts": conflict_count,
            "skippedBindings": skipped_bindings,
        }


__all__ = ["PgGraphStore"]
