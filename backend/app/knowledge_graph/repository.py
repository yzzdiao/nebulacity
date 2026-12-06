"""M4.4 PostgreSQL Repository。

所有查询强制带 owner；Repository 只 flush，事务归 UnitOfWork。
API 只见字符串 slug/id；UUID 只活在 Repository/Model 内。
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.knowledge_graph.exceptions import GraphNotFoundError
from app.knowledge_graph.schemas import (
    GraphDraftContent,
    GraphDraftDetail,
    GraphDraftStatus,
    GraphVersionDetail,
    GraphVersionSummary,
    GenerationTrace,
    DraftChangeSummary,
)
from app.models.knowledge_graph import (
    GraphConflictModel,
    GraphDraftModel,
    GraphEvidenceBindingModel,
    GraphNodeModel,
    GraphRelationModel,
    GraphVersionModel,
)


def _parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


class GraphRepository:
    """知识图谱草稿 / 版本 / 正式节点的 PG 仓储。"""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------ draft

    def create_draft(
        self,
        *,
        owner: str,
        graph_id: str,
        plan_id: str,
        job_ids: list[str],
        content: GraphDraftContent,
        changes: DraftChangeSummary,
        trace: GenerationTrace,
        status: GraphDraftStatus = GraphDraftStatus.PROCESSING,
        dedupe_slug: str = "",
    ) -> GraphDraftModel:
        # 幂等：同 owner + plan + 图 + 去重键已有则复用（避免并发重复 build）。
        slug = f"draft-{graph_id}-{plan_id}-{dedupe_slug}"[:96]
        existing = self.session.scalar(
            select(GraphDraftModel).where(
                GraphDraftModel.owner == owner, GraphDraftModel.slug == slug
            )
        )
        if existing is not None:
            return existing
        model = GraphDraftModel(
            slug=slug,
            owner=owner,
            graph_id=graph_id,
            status=status.value,
            revision=1,
            plan_id=plan_id,
            job_ids=list(job_ids),
            content=content.model_dump(mode="json"),
            changes=changes.model_dump(mode="json"),
            validation=None,
            trace=trace.model_dump(mode="json") if hasattr(trace, "model_dump") else trace,
        )
        self.session.add(model)
        self.session.flush()
        return model

    def get_draft(self, draft_id: str, owner: str) -> GraphDraftModel:
        uid = _parse_uuid(draft_id)
        model = None
        if uid is not None:
            model = self.session.scalar(
                select(GraphDraftModel).where(
                    GraphDraftModel.id == uid, GraphDraftModel.owner == owner
                )
            )
        if model is None:
            # 也允许 slug 定位
            model = self.session.scalar(
                select(GraphDraftModel).where(
                    GraphDraftModel.slug == draft_id, GraphDraftModel.owner == owner
                )
            )
        if model is None:
            raise GraphNotFoundError(f"draft {draft_id} not found")
        return model

    def find_draft_by_slug(self, slug: str, owner: str) -> GraphDraftModel | None:
        return self.session.scalar(
            select(GraphDraftModel).where(
                GraphDraftModel.slug == slug, GraphDraftModel.owner == owner
            )
        )

    def list_drafts(self, owner: str, limit: int = 50) -> list[GraphDraftModel]:
        return list(self.session.scalars(
            select(GraphDraftModel)
            .where(GraphDraftModel.owner == owner)
            .order_by(GraphDraftModel.created_at.desc())
            .limit(limit)
        ))

    def update_draft(self, model: GraphDraftModel, **fields: Any) -> None:
        for key, value in fields.items():
            setattr(model, key, value)
        self.session.flush()

    def draft_detail(self, model: GraphDraftModel) -> GraphDraftDetail:
        return GraphDraftDetail(
            draft_id=str(model.id),
            owner=model.owner,
            graph_id=model.graph_id,
            status=GraphDraftStatus(model.status),
            revision=model.revision,
            plan_id=model.plan_id,
            job_ids=list(model.job_ids or []),
            content=GraphDraftContent.model_validate(model.content or {}),
            changes=DraftChangeSummary.model_validate(model.changes or {}),
            validation=model.validation,
            trace=GenerationTrace.model_validate(model.trace or {}),
            committed_version=model.committed_version,
            created_at=model.created_at.isoformat(),
            updated_at=model.updated_at.isoformat(),
        )

    # ------------------------------------------------------------ version

    def next_version_no(self, graph_id: str) -> int:
        value = self.session.scalar(
            select(func.coalesce(func.max(GraphVersionModel.version_no), 0))
            .where(GraphVersionModel.graph_id == graph_id)
        )
        return int(value or 0) + 1

    def create_version(
        self,
        *,
        graph_id: str,
        owner: str,
        version_no: int,
        summary: DraftChangeSummary,
        snapshot: dict[str, Any],
        created_by: str,
    ) -> GraphVersionModel:
        model = GraphVersionModel(
            slug=f"ver-{graph_id}-{version_no}",
            graph_id=graph_id,
            owner=owner,
            version_no=version_no,
            change_summary=summary.model_dump(mode="json"),
            snapshot=snapshot,
            created_by=created_by,
        )
        self.session.add(model)
        self.session.flush()
        return model

    def list_versions(self, graph_id: str, owner: str) -> list[GraphVersionSummary]:
        rows = self.session.scalars(
            select(GraphVersionModel)
            .where(GraphVersionModel.graph_id == graph_id, GraphVersionModel.owner == owner)
            .order_by(GraphVersionModel.version_no.asc())
        )
        return [
            GraphVersionSummary(
                graph_id=r.graph_id,
                version_no=r.version_no,
                change_summary=DraftChangeSummary.model_validate(r.change_summary or {}),
                created_by=r.created_by,
                created_at=r.created_at.isoformat(),
            )
            for r in rows
        ]

    def get_version(self, graph_id: str, version_no: int, owner: str) -> GraphVersionDetail:
        model = self.session.scalar(
            select(GraphVersionModel).where(
                GraphVersionModel.graph_id == graph_id,
                GraphVersionModel.version_no == version_no,
                GraphVersionModel.owner == owner,
            )
        )
        if model is None:
            raise GraphNotFoundError(f"version {version_no} of graph {graph_id} not found")
        return GraphVersionDetail(
            graph_id=model.graph_id,
            version_no=model.version_no,
            change_summary=DraftChangeSummary.model_validate(model.change_summary or {}),
            snapshot=model.snapshot or {},
            created_by=model.created_by,
            created_at=model.created_at.isoformat(),
        )

    def find_version(self, graph_id: str, version_no: int, owner: str) -> GraphVersionModel | None:
        return self.session.scalar(
            select(GraphVersionModel).where(
                GraphVersionModel.graph_id == graph_id,
                GraphVersionModel.version_no == version_no,
                GraphVersionModel.owner == owner,
            )
        )

    # ------------------------------------------------------------ materialize

    def clear_graph_nodes(self, graph_id: str, owner: str) -> None:
        """Commit 前删除该图的旧版本节点（级联删关系/绑定/冲突）。"""
        nodes = self.session.scalars(
            select(GraphNodeModel).where(
                GraphNodeModel.graph_id == graph_id, GraphNodeModel.owner == owner
            )
        ).all()
        for n in nodes:
            self.session.delete(n)
        self.session.flush()

    def add_node(self, *, graph_id: str, owner: str, node: Any, version_no: int) -> GraphNodeModel:
        model = GraphNodeModel(
            slug=node.source_ref[:128],
            owner=owner,
            graph_id=graph_id,
            canonical_name=node.canonical_name,
            aliases=node.aliases,
            definition=node.definition,
            explanation=node.explanation,
            category=node.category.value,
            difficulty=node.difficulty.value,
            metadata_json=node.metadata,
            version_no=version_no,
        )
        self.session.add(model)
        self.session.flush()
        return model

    def add_relation(
        self, *, graph_id: str, owner: str, source_id: uuid.UUID, target_id: uuid.UUID,
        relation_type: str, weight: float, evidence_status: str,
    ) -> GraphRelationModel:
        model = GraphRelationModel(
            slug=f"rel-{source_id}-{target_id}-{relation_type}"[:160],
            owner=owner,
            graph_id=graph_id,
            source_node_id=source_id,
            target_node_id=target_id,
            relation_type=relation_type,
            weight=weight,
            evidence_status=evidence_status,
        )
        self.session.add(model)
        self.session.flush()
        return model

    def add_binding(
        self, *, graph_id: str, owner: str, node_id: uuid.UUID,
        evidence_id: uuid.UUID, claim: str, status: str,
        chunk_id: uuid.UUID | None, source_id: uuid.UUID | None,
    ) -> None:
        model = GraphEvidenceBindingModel(
            slug=f"bind-{node_id}-{evidence_id}"[:160],
            owner=owner,
            graph_id=graph_id,
            node_id=node_id,
            evidence_id=evidence_id,
            claim=claim,
            evidence_status=status,
            source_chunk_id=chunk_id,
            learning_source_id=source_id,
        )
        self.session.add(model)
        self.session.flush()

    def add_conflict(
        self, *, graph_id: str, owner: str, node_id: uuid.UUID, conflict: Any,
    ) -> None:
        model = GraphConflictModel(
            slug=f"cf-{node_id}-{abs(hash(conflict.claim_a + conflict.claim_b))}"[:160],
            owner=owner,
            graph_id=graph_id,
            node_id=node_id,
            conflict_type=conflict.conflict_type.value,
            claim_a=conflict.claim_a,
            claim_b=conflict.claim_b,
            evidence_a=conflict.evidence_a,
            evidence_b=conflict.evidence_b,
            status=conflict.status.value,
            reason=conflict.reason,
        )
        self.session.add(model)
        self.session.flush()

    def node_map(self, graph_id: str, owner: str) -> dict[str, GraphNodeModel]:
        rows = self.session.scalars(
            select(GraphNodeModel).where(
                GraphNodeModel.graph_id == graph_id, GraphNodeModel.owner == owner
            )
        )
        return {r.slug: r for r in rows}
