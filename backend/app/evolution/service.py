"""M5.6 World Evolution Engine 编排服务。

**三条不可破的设计前提（用户在 PLAN 门确认）**：
1. 学习状态变化只产出 VISUAL_STATE_UPDATE 投影，**不写回** learning_progress /
   learning_records / 任何图谱结构表。答错一道题永远不会删建筑。
2. 执行器在**单个 UoW 事务**内完成 `pg_advisory_xact_lock` + CAS 版本更新 +
   写 operations + 写 history；验证失败或中途异常整体回滚。
3. 写端点的认证隔离由 `IdentityDep` + `require_authenticated` 保障（见端点层）；
   服务层仍强制 owner 参数，不信任调用方传入的裸 body。

对 Mock（内存）路径：执行器用 `InMemoryEvolutionStore` 的锁模拟 CAS，语义与 PG
一致；真实 PG 的单事务路径由 `EvolutionRepository` 直接承担，不经 store 短事务。
"""
from __future__ import annotations

from dataclasses import asdict, replace
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.core.uow import unit_of_work
from app.evolution.detectors import (
    build_change_set, diff_graph_snapshots, diff_layouts_for_evolution,
)
from app.evolution.exceptions import (
    EvolutionNotFoundError, EvolutionSourceError, EvolutionStateError,
    EvolutionValidationError, EvolutionVersionConflictError,
)
from app.evolution.learning_detector import diff_learning_progress, project_visual_states
from app.evolution.planner import plan_changes, validate_plan
from app.evolution.repository import EvolutionRepository
from app.evolution.schemas import (
    ChangeSet, ExecuteEvolutionResponse, EvolutionCompareItem, EvolutionCompareResponse,
    EvolutionHistoryItem, EvolutionHistoryResponse, EvolutionOperation, EvolutionPlan,
    EvolutionRunDetail, EvolutionRunSummary, PlanValidationReport, RollbackResponse,
    VisualStateItem, VisualStateResponse, idempotency_key_for, rollback_slug_for,
    run_slug_for,
)
from app.evolution.store import EvolutionStore, HistoryRecord, OperationRecord, RunRecord
from app.layout.schemas import SpatialLayoutResult


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat(timespec="seconds")


def _summary(record: RunRecord) -> EvolutionRunSummary:
    return EvolutionRunSummary(
        run_slug=record.slug, owner=record.owner, world_id=record.world_id,
        base_version=record.base_version, target_version=record.target_version,
        status=record.status, idempotency_key=record.idempotency_key,
        error_code=record.error_code, error_message=record.error_message,
        created_at=record.created_at, updated_at=record.updated_at,
    )


class EvolutionService:
    def __init__(
        self, store: EvolutionStore, *, layout_store: Any = None,
        graph_store: Any = None, learning_store: Any = None,
        session_factory: sessionmaker | None = None,
    ) -> None:
        self.store = store
        self.layouts = layout_store
        self.graphs = graph_store
        self.learning = learning_store
        self.session_factory = session_factory
        self._use_pg = session_factory is not None

    # --------------------------------------------------------- 变化检测
    def detect_knowledge(
        self, *, owner: str, world_id: str, graph_id: str = "",
        before_graph: dict | None = None, after_graph: dict | None = None,
        before_layout: SpatialLayoutResult | dict | None = None,
        after_layout: SpatialLayoutResult | dict | None = None,
        base_version: int = 0, base_graph_version: int = 0,
        target_graph_version: int = 0, generated_at: str = "",
    ) -> ChangeSet:
        """纯检测：只比较快照，不写任何表。before/after 都是调用方取好的快照。"""
        changes = diff_graph_snapshots(before=before_graph, after=after_graph)
        if after_layout is not None:
            changes += diff_layouts_for_evolution(
                before=self._layout(before_layout), after=self._layout(after_layout),
            )
        return build_change_set(
            owner=owner, world_id=world_id, base_version=base_version,
            graph_id=graph_id, base_graph_version=base_graph_version,
            target_graph_version=target_graph_version, changes=changes,
            generated_at=generated_at or _iso(_now()),
        )

    def detect_learning(
        self, *, owner: str, world_id: str, before: Any, after: Any,
        trace_index: dict[str, str], base_version: int = 0,
        graph_id: str = "", generated_at: str = "",
    ) -> ChangeSet:
        """学习状态变化 → 只产 VISUAL_STATE_UPDATE 的 ChangeSet。"""
        changes = diff_learning_progress(
            before, after, trace_index=trace_index, now=_now(),
            reason="learning visual state changed",
        )
        return build_change_set(
            owner=owner, world_id=world_id, base_version=base_version,
            graph_id=graph_id, changes=changes,
            generated_at=generated_at or _iso(_now()),
        )

    @staticmethod
    def _layout(value: SpatialLayoutResult | dict | None) -> SpatialLayoutResult | None:
        if value is None:
            return None
        if isinstance(value, SpatialLayoutResult):
            return value
        try:
            return SpatialLayoutResult.model_validate(value)
        except Exception:
            return None

    # ------------------------------------------------------- 规划 / 校验
    def plan(
        self, change_set: ChangeSet, *, target_version: int | None = None
    ) -> EvolutionPlan:
        return plan_changes(
            change_set=change_set, target_version=target_version, generated_at=_iso(_now()),
        )

    def validate(self, plan: EvolutionPlan) -> PlanValidationReport:
        return validate_plan(plan)

    def prepare(
        self, change_set: ChangeSet, *, target_version: int | None = None,
    ) -> EvolutionRunDetail:
        """检测完成后：生成计划 → 校验 → 落 detect 态 run（幂等）。"""
        plan = self.plan(change_set, target_version=target_version)
        report = self.validate(plan)
        if not report.valid:
            issues = [f"{i.code}: {i.message}" for i in report.issues if i.severity == "error"]
            raise EvolutionValidationError("evolution plan validation failed", issues=issues)
        idem = idempotency_key_for(
            owner=change_set.owner, world_id=change_set.world_id,
            base_version=change_set.base_version,
            change_checksum=change_set.checksum,
        )
        slug = run_slug_for(
            owner=change_set.owner, world_id=change_set.world_id, idempotency_key=idem,
        )
        record, reused = self.store.ensure_run(
            slug=slug, owner=change_set.owner, world_id=change_set.world_id,
            base_version=change_set.base_version, target_version=plan.target_version,
            idempotency_key=idem, change_set=change_set.model_dump(mode="json"),
            plan=plan.model_dump(mode="json"), checksum=change_set.checksum,
        )
        if not reused:
            ops = [
                OperationRecord(
                    run_slug=slug, owner=change_set.owner, world_id=change_set.world_id,
                    seq=op.seq, source=op.source, entity_type=op.entity_type,
                    entity_id=op.entity_id, operation=op.operation,
                    before=op.before, after=op.after, version=0,
                )
                for op in plan.operations
            ]
            if ops:
                self.store.add_operations(ops)
        return self.get_detail(slug, owner=change_set.owner)

    # ------------------------------------------------------------- 执行
    def execute(
        self, run_slug: str, *, owner: str, base_version: int,
    ) -> ExecuteEvolutionResponse:
        record = self.store.get_run(run_slug, owner=owner)
        if record.status == "applied":
            return ExecuteEvolutionResponse(
                run=_summary(record), applied_operations=0,
                target_version=record.target_version, replayed=True,
            )
        if record.status not in ("detected", "planned", "validated"):
            raise EvolutionStateError(
                f"run {run_slug} cannot execute from status {record.status}"
            )
        if record.base_version != base_version:
            raise EvolutionVersionConflictError(
                f"run base_version {record.base_version} != request {base_version}"
            )
        plan = EvolutionPlan.model_validate(record.plan or {})
        report = self.validate(plan)
        if not report.valid:
            issues = [f"{i.code}: {i.message}" for i in report.issues if i.severity == "error"]
            raise EvolutionValidationError("stored plan is invalid", issues=issues)

        current = self.current_version(owner=owner, world_id=record.world_id)
        if current != base_version:
            raise EvolutionVersionConflictError(
                f"world {record.world_id} version conflict: expected {base_version}, "
                f"actual {current}"
            )
        target = current + 1
        if self._use_pg:
            return self._execute_pg(record, plan, target=target)
        return self._execute_memory(record, plan, target=target)

    def _execute_memory(
        self, record: RunRecord, plan: EvolutionPlan, *, target: int,
    ) -> ExecuteEvolutionResponse:
        applied = 0
        for op in plan.operations:
            self.store.add_operations([OperationRecord(
                run_slug=record.slug, owner=record.owner, world_id=record.world_id,
                seq=op.seq, source=op.source, entity_type=op.entity_type,
                entity_id=op.entity_id, operation=op.operation,
                before=op.before, after=op.after, version=target, status="applied",
            )])
            applied += 1
        saved = self.store.save_run(replace(
            record, status="applied", target_version=target,
            applied_at=_iso(_now()), error_code=None, error_message=None,
        ))
        self.store.append_history(HistoryRecord(
            owner=record.owner, world_id=record.world_id,
            previous_version=record.base_version, current_version=target,
            run_slug=record.slug, action="evolve",
            executed_operations=[op.model_dump(mode="json") for op in plan.operations],
            snapshot_digest=plan.change_checksum, execution_status="success",
            reason="incremental evolution applied", created_at=_iso(_now()),
        ))
        return ExecuteEvolutionResponse(
            run=_summary(saved), applied_operations=applied,
            target_version=target, replayed=False,
        )

    def _execute_pg(
        self, record: RunRecord, plan: EvolutionPlan, *, target: int,
    ) -> ExecuteEvolutionResponse:
        """PG 单事务：咨询锁 + CAS（WHERE current_version=base）+ 写流水 + 写历史。"""
        from app.models.world import WorldModel

        with unit_of_work(self.session_factory()) as uow:
            session: Session = uow.session
            repo = EvolutionRepository(session)
            repo.acquire_lock(record.owner, record.world_id)
            world = repo.get_world(slug=record.world_id, owner=record.owner)
            if world is None:
                raise EvolutionSourceError(f"world {record.world_id} not found")
            result = session.execute(
                update(WorldModel)
                .where(WorldModel.id == world.id)
                .where(WorldModel.current_evolution_version == record.base_version)
                .values(current_evolution_version=target)
            )
            if result.rowcount != 1:
                raise EvolutionVersionConflictError(
                    f"world {record.world_id} CAS failed at base_version {record.base_version}"
                )
            repo.delete_operations_for_run(record.slug, owner=record.owner)
            repo.add_operations([
                {
                    "run_id": record.slug, "owner": record.owner,
                    "world_id": record.world_id, "seq": op.seq,
                    "entity_type": op.entity_type, "entity_id": op.entity_id,
                    "operation": op.operation, "source": op.source,
                    "before": op.before, "after": op.after, "version": target,
                    "status": "applied", "error_message": "",
                }
                for op in plan.operations
            ])
            repo.add_history(
                owner=record.owner, world_id=record.world_id,
                previous_version=record.base_version, current_version=target,
                run_slug=record.slug, action="evolve",
                executed_operations=[op.model_dump(mode="json") for op in plan.operations],
                snapshot_digest=plan.change_checksum, execution_status="success",
                reason="incremental evolution applied",
            )
            row = repo.find_run(record.slug, owner=record.owner)
            repo.update_run(
                row, status="applied", target_version=target,
                applied_at=_now(), error_code=None, error_message=None,
            )
        saved = self.store.get_run(record.slug, owner=record.owner)
        return ExecuteEvolutionResponse(
            run=_summary(saved), applied_operations=len(plan.operations),
            target_version=target, replayed=False,
        )

    # ------------------------------------------------------- 查询 / 历史
    def get_run(self, run_slug: str, *, owner: str) -> EvolutionRunSummary:
        return _summary(self.store.get_run(run_slug, owner=owner))

    def get_detail(self, run_slug: str, *, owner: str) -> EvolutionRunDetail:
        record = self.store.get_run(run_slug, owner=owner)
        ops = self.store.list_operations(run_slug, owner=owner)
        return EvolutionRunDetail(
            run=_summary(record),
            change_set=ChangeSet.model_validate(record.change_set) if record.change_set else None,
            plan=EvolutionPlan.model_validate(record.plan) if record.plan else None,
            operations=[
                EvolutionOperation(
                    seq=o.seq, entity_type=o.entity_type, entity_id=o.entity_id,
                    operation=o.operation, before=o.before, after=o.after,
                    source=o.source, reason="",
                )
                for o in ops
            ],
        )

    def list_runs(
        self, *, owner: str, world_id: str | None = None, limit: int = 50,
    ) -> list[EvolutionRunSummary]:
        return [_summary(r) for r in self.store.list_runs(
            owner=owner, world_id=world_id, limit=limit
        )]

    def current_version(self, *, owner: str, world_id: str) -> int:
        version = self.store.current_version(owner=owner, world_id=world_id)
        if self._use_pg and version == 0:
            with unit_of_work(self.session_factory()) as uow:
                world = EvolutionRepository(uow.session).get_world(
                    slug=world_id, owner=owner
                )
                if world is not None:
                    version = int(getattr(world, "current_evolution_version", 0) or 0)
        return version

    def history(self, *, owner: str, world_id: str) -> EvolutionHistoryResponse:
        items = [
            EvolutionHistoryItem(
                owner=h.owner, world_id=h.world_id,
                previous_version=h.previous_version,
                current_version=h.current_version, run_slug=h.run_slug,
                action=h.action,
                executed_operation_count=(
                    len(h.executed_operations) if isinstance(h.executed_operations, list) else 0
                ),
                snapshot_digest=h.snapshot_digest,
                execution_status=h.execution_status, reason=h.reason,
                created_at=h.created_at,
            )
            for h in self.store.list_history(owner=owner, world_id=world_id)
        ]
        return EvolutionHistoryResponse(items=items, total=len(items), world_id=world_id)

    def compare(
        self, *, owner: str, world_id: str, from_version: int, to_version: int,
    ) -> EvolutionCompareResponse:
        if to_version < from_version or from_version < 0:
            raise EvolutionValidationError(
                f"invalid version range {from_version}->{to_version}"
            )
        ops = self.store.list_operations_for_world(
            owner=owner, world_id=world_id,
            from_version=from_version, to_version=to_version,
        )
        items = [
            EvolutionCompareItem(
                entity_type=o.entity_type, entity_id=o.entity_id,
                operation=o.operation, before=o.before, after=o.after,
            )
            for o in ops
        ]
        return EvolutionCompareResponse(
            owner=owner, world_id=world_id, from_version=from_version,
            to_version=to_version, items=items, total=len(items),
        )

    # ------------------------------------------------------------- 回滚
    def rollback(
        self, *, owner: str, world_id: str, target_version: int, reason: str = "",
    ) -> RollbackResponse:
        current = self.current_version(owner=owner, world_id=world_id)
        if target_version < 0 or target_version >= current:
            raise EvolutionValidationError(
                f"rollback target {target_version} must be in [0, {current})"
            )
        target = current + 1  # 回滚作为新版本，不删历史
        slug = rollback_slug_for(
            owner=owner, world_id=world_id, target_version=target_version
        )
        existing = self.store.find_by_idempotency(
            f"rollback:{owner}:{world_id}:{target_version}:{current}", owner=owner
        )
        if existing is not None:
            return RollbackResponse(
                run=_summary(existing), from_version=current, to_version=target_version,
                restored_operations=0, replayed=True,
            )
        restored = self.store.list_operations_for_world(
            owner=owner, world_id=world_id,
            from_version=target_version, to_version=current,
        )
        idem = f"rollback:{owner}:{world_id}:{target_version}:{current}"
        record, _ = self.store.ensure_run(
            slug=slug, owner=owner, world_id=world_id,
            base_version=current, target_version=target, idempotency_key=idem,
            change_set={"action": "rollback", "targetVersion": target_version},
            plan={"action": "rollback", "restoredOperations": len(restored)},
            checksum=idem,
        )
        if self._use_pg:
            self._rollback_pg(
                record, restored, current=current, target=target,
                target_version=target_version, reason=reason,
            )
        else:
            self.store.save_run(replace(
                record, status="rolled_back", applied_at=_iso(_now())
            ))
            self.store.append_history(HistoryRecord(
                owner=owner, world_id=world_id,
                previous_version=current, current_version=target,
                run_slug=slug, action="rollback",
                executed_operations=[asdict(o) for o in restored],
                snapshot_digest=f"rollback-to-{target_version}",
                execution_status="rolled_back", reason=reason,
                created_at=_iso(_now()),
            ))
        saved = self.store.get_run(slug, owner=owner)
        return RollbackResponse(
            run=_summary(saved), from_version=current, to_version=target_version,
            restored_operations=len(restored), replayed=False,
        )

    def _rollback_pg(
        self, record: RunRecord, restored: list[OperationRecord], *,
        current: int, target: int, target_version: int, reason: str,
    ) -> None:
        from app.models.world import WorldModel

        with unit_of_work(self.session_factory()) as uow:
            session: Session = uow.session
            repo = EvolutionRepository(session)
            repo.acquire_lock(record.owner, record.world_id)
            world = repo.get_world(slug=record.world_id, owner=record.owner)
            if world is None:
                raise EvolutionSourceError(f"world {record.world_id} not found")
            result = session.execute(
                update(WorldModel)
                .where(WorldModel.id == world.id)
                .where(WorldModel.current_evolution_version == current)
                .values(current_evolution_version=target)
            )
            if result.rowcount != 1:
                raise EvolutionVersionConflictError("rollback CAS failed")
            repo.add_history(
                owner=record.owner, world_id=record.world_id,
                previous_version=current, current_version=target,
                run_slug=record.slug, action="rollback",
                executed_operations=[asdict(o) for o in restored],
                snapshot_digest=f"rollback-to-{target_version}",
                execution_status="rolled_back", reason=reason,
            )
            row = repo.find_run(record.slug, owner=record.owner)
            repo.update_run(row, status="rolled_back", applied_at=_now())

    # --------------------------------------------------------- 视觉投影
    def visual_state(
        self, *, owner: str, world_id: str, progress: Any,
        trace_index: dict[str, str],
    ) -> VisualStateResponse:
        """学习状态 → 建筑视觉态，全量投影、只读、不写回学习表。"""
        version = self.current_version(owner=owner, world_id=world_id)
        states = project_visual_states(
            progress, trace_index=trace_index, version=version, now=_now(),
        )
        return VisualStateResponse(
            owner=owner, world_id=world_id, version=version,
            items=[VisualStateItem(**state) for state in states],
        )


__all__ = ["EvolutionService"]
