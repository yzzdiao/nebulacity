"""M4.4 PostgreSQL GraphStore 实现。

与 InMemoryGraphStore 实现同一个 GraphStore Protocol，差异全部压在这一层：
- 读路径直接用请求级 Session 查询；
- 写路径每个方法用一个 `unit_of_work(self.session)`（session 外部注入，不 close）；
- commit_draft_atomic 在一个 UoW 里完成版本 + 节点 + 关系 + 绑定 + 冲突 + 草稿状态，
  任何一步抛异常整体 rollback —— 这是 §8「原子性 / 失败回滚」的物理保证。

### M4.5 变更：证据绑定不再静默跳过（§6）

M4.4 的做法是「grounded 里没有 / 不是 UUID / DB 查不到 → skipped_bindings += 1，
图谱照样 committed」。这等于关键证据悄悄消失还宣称提交完整。

现在绑定判定收敛到 `app.knowledge_graph.binding`：
- 必要证据（`is_required=True`，默认）任何一项校验不过 → 抛 `GraphValidationError`，
  整个 UoW rollback，一个字节都不写；
- 可选证据校验不过 → 跳过，但逐条记进 `binding_report`，`complete=False`；
- 报告随版本一起返回（`GraphVersionDetail.binding_report`），调用方能看见跳了谁、为什么。

`node_id` 也不再退化成全零 UUID：node_ref 找不到就说明草稿与节点表不一致，
这是程序错误，直接抛错比写脏数据好。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.uow import unit_of_work
from app.knowledge_graph.binding import (
    BindingDecision,
    ResolvedEvidence,
    Resolver,
    evaluate_bindings,
)
from app.knowledge_graph.exceptions import (
    GraphNotFoundError,
    GraphValidationError,
    GraphVersionConflictError,
)
from app.knowledge_graph.repository import GraphRepository
from app.knowledge_graph.schemas import (
    DraftChangeSummary,
    GraphDraftContent,
    GraphDraftStatus,
    ValidationReport,
)
from app.knowledge_graph.store import DraftRecord, VersionRecord
from app.models.acquisition import (
    AcquisitionJobModel,
    KnowledgeEvidenceModel,
    SourceChunkModel,
)
from app.models.entities import LearningSourceModel
from app.models.knowledge_graph import GraphNodeModel, GraphVersionModel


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

    #: PG 外键指向 knowledge_evidence.id，必须拿到真实 UUID。
    require_persistent_ids = True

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

    # --------------------------------------------------------- M5 只读扩展

    def node_ids_by_ref(self, graph_id: str, *, owner: str) -> dict[str, uuid.UUID]:
        """`source_ref`（= `graph_nodes.slug`）→ `graph_nodes.id`。

        M5 世界生成要把建筑/房间挂到真节点外键上，而 M4.4 的 `VersionRecord.
        snapshot` 只带 `source_ref` 不带 UUID。这里补一条只读查询面：**只读
        已提交版本的节点表，不碰草稿**。解析不到就是 NULL 外键，不伪造。
        """
        rows = self.session.scalars(
            select(GraphNodeModel).where(
                GraphNodeModel.graph_id == graph_id, GraphNodeModel.owner == owner
            )
        ).all()
        return {row.slug: row.id for row in rows}

    # ------------------------------------------------------------ resolver

    def evidence_resolver(self) -> Resolver:
        """按 slug（或 UUID）查证据真身：owner 来自 job，chunk/source 同时给出 slug 与 UUID。

        草稿里存的是 slug，外键要 UUID；两边都返回，校验用 slug、写库用 UUID，
        避免「校验用一套 ID、落库用另一套」这种经典错位。

        **同时接受 slug 与 UUID**：M4.3 的公开 ID 是 slug，M4.4 的旧草稿里可能
        已经写了 UUID。两种都认，调用方不必知道自己手里是哪种。
        """

        session = self.session

        def _lookup(key: str) -> KnowledgeEvidenceModel | None:
            by_slug = session.scalars(
                select(KnowledgeEvidenceModel).where(KnowledgeEvidenceModel.slug == key)
            ).first()
            if by_slug is not None:
                return by_slug
            pk = _parse_uuid(key)
            if pk is None:
                return None
            return session.get(KnowledgeEvidenceModel, pk)

        def resolve(key: str) -> ResolvedEvidence | None:
            evidence = _lookup(key)
            if evidence is None:
                return None
            job = (
                session.get(AcquisitionJobModel, evidence.job_id)
                if evidence.job_id
                else None
            )
            chunk = (
                session.get(SourceChunkModel, evidence.chunk_id)
                if evidence.chunk_id
                else None
            )
            source = (
                session.get(LearningSourceModel, evidence.source_id)
                if evidence.source_id
                else None
            )
            return ResolvedEvidence(
                key=evidence.slug,
                owner=job.owner if job is not None else "",
                job_id=job.slug if job is not None else None,
                chunk_id=chunk.slug if chunk is not None else None,
                source_id=source.slug if source is not None else None,
                db_evidence_id=str(evidence.id),
                db_chunk_id=str(evidence.chunk_id) if evidence.chunk_id else None,
                db_source_id=str(evidence.source_id) if evidence.source_id else None,
            )

        return resolve

    def bind_decision(
        self, content: GraphDraftContent, *, owner: str, job_ids: list[str]
    ) -> BindingDecision:
        return evaluate_bindings(
            content.evidence_bindings,
            node_refs={n.source_ref for n in content.nodes},
            owner=owner,
            job_ids=set(job_ids),
            resolve=self.evidence_resolver(),
            require_persistent_ids=True,
        )

    # ------------------------------------------------------------ commit

    def commit_draft_atomic(
        self, record: DraftRecord, *, version_no: int,
        snapshot: dict[str, Any], actor: str,
        decision: BindingDecision | None = None,
    ) -> tuple[VersionRecord, dict[str, Any]]:
        """一个 UoW 内完成全部写入；任何失败整体 rollback。"""
        with unit_of_work(self.session):
            repo = GraphRepository(self.session)
            model = repo.get_draft(record.draft_id, owner=record.owner)

            # 冲突预检：同图同版本号已存在则拒绝（并发版本冲突）
            if repo.find_version(record.graph_id, version_no, record.owner) is not None:
                raise GraphVersionConflictError(
                    f"version {version_no} of graph {record.graph_id} already exists"
                )

            content = record.content
            if decision is None:
                decision = self.bind_decision(
                    content, owner=record.owner, job_ids=list(record.job_ids)
                )
            if not decision.can_commit:
                # 必要证据绑不上：什么都不写，让调用方去补证据或改草稿。
                raise GraphValidationError(
                    f"{len(decision.missing_required)} required evidence binding(s) could not be verified",
                    issues=decision.issues(),
                )

            repo.clear_graph_nodes(record.graph_id, record.owner)

            node_map: dict[str, uuid.UUID] = {}
            for node in content.nodes:
                created = repo.add_node(
                    graph_id=record.graph_id, owner=record.owner,
                    node=node, version_no=version_no,
                )
                node_map[node.source_ref] = created.id

            relation_count = 0
            supported_refs = {
                outcome.binding.node_ref
                for outcome in decision.accepted
                if outcome.binding.evidence_status.value == "supported"
            }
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
                    evidence_status="supported" if rel.source_ref in supported_refs else "unsupported",
                )
                relation_count += 1

            binding_count = 0
            for outcome in decision.accepted:
                binding = outcome.binding
                node_id = node_map.get(binding.node_ref)
                if node_id is None:
                    # 校验阶段已经保证过；到这里不一致说明草稿在提交途中被改过。
                    raise GraphValidationError(
                        f"node_ref {binding.node_ref} is not part of this commit",
                        issues=[{
                            "code": "EVIDENCE_BINDING",
                            "object_id": binding.node_ref,
                            "message": "绑定目标节点不在本次提交范围内",
                            "severity": "error",
                        }],
                    )
                evidence_id = _parse_uuid(
                    (outcome.resolved.db_evidence_id if outcome.resolved else None)
                    or binding.evidence_id
                )
                if evidence_id is None:
                    raise GraphValidationError(
                        f"evidence {binding.evidence_id} has no persistent id",
                        issues=[{
                            "code": "EVIDENCE_BINDING",
                            "object_id": binding.node_ref,
                            "message": "证据没有持久化 ID，无法写入外键",
                            "severity": "error",
                        }],
                    )
                repo.add_binding(
                    graph_id=record.graph_id, owner=record.owner,
                    node_id=node_id,
                    evidence_id=evidence_id,
                    claim=binding.claim,
                    status=binding.evidence_status.value,
                    chunk_id=_parse_uuid(
                        (outcome.resolved.db_chunk_id if outcome.resolved else None)
                        or binding.source_chunk_id
                    ),
                    source_id=_parse_uuid(
                        (outcome.resolved.db_source_id if outcome.resolved else None)
                        or binding.learning_source_id
                    ),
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

        report = decision.report()
        version.binding_report = report
        return version, {
            "nodes": len(node_map),
            "relations": relation_count,
            "bindings": binding_count,
            "conflicts": conflict_count,
            "skippedBindings": len(decision.rejected),
            "bindingReport": report,
        }


__all__ = ["PgGraphStore"]
