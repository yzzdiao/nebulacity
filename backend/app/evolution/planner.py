"""M5.6.3 演化规划器：ChangeSet → EvolutionPlan + 校验。

规划是纯函数：输入变化集，输出有序指令序列，不碰任何 store。这样「同一变化集必得
同一计划」可单测、可复现、可缓存。排序规则固定：
1. DELETE 先于 CREATE（同名 entity_id 重建时先腾位置）；
2. 同一类型内按 entity_id 字典序；
3. VISUAL_STATE_UPDATE 永远最后（它只是投影，不改结构）。

校验分 error/warning 两级：error 直接拒绝执行，warning 只提示。核心 error：
- CREATE/UPDATE/DELETE 缺 entity_id；
- RELINK 的 before/after 缺 source/target；
- VISUAL_STATE_UPDATE 的 visual_state 不在五态词表；
- 同一 (entity_type, entity_id) 出现互相矛盾的 CREATE+DELETE。
"""
from __future__ import annotations

from app.evolution.schemas import (
    ChangeItem, ChangeSet, EvolutionOperation, EvolutionPlan,
    PlanValidationIssue, PlanValidationReport, PLANNER_VERSION,
    VISUAL_LEARNING_STATES,
)

_KIND_ORDER = {
    "DELETE": 0, "CREATE": 1, "RELINK": 2, "REPOSITION": 3,
    "UPDATE": 4, "VISUAL_STATE_UPDATE": 5,
}


def plan_changes(
    *, change_set: ChangeSet, target_version: int | None = None,
    generated_at: str = "",
) -> EvolutionPlan:
    """把变化集转成有序演化计划。target_version 缺省为 base+1。"""
    ordered = sorted(
        change_set.changes,
        key=lambda c: (
            _KIND_ORDER.get(c.operation, 9), c.entity_type, c.entity_id, c.source,
        ),
    )
    operations = [
        EvolutionOperation(
            seq=index, entity_type=change.entity_type, entity_id=change.entity_id,
            operation=change.operation, before=change.before, after=change.after,
            source=change.source, reason=change.reason,
        )
        for index, change in enumerate(ordered, start=1)
    ]
    return EvolutionPlan(
        owner=change_set.owner, world_id=change_set.world_id,
        base_version=change_set.base_version,
        target_version=target_version if target_version is not None else change_set.base_version + 1,
        operations=operations, change_checksum=change_set.checksum,
        planner_version=PLANNER_VERSION, generated_at=generated_at,
    )


def validate_plan(plan: EvolutionPlan) -> PlanValidationReport:
    issues: list[PlanValidationIssue] = []

    if plan.target_version <= plan.base_version:
        issues.append(PlanValidationIssue(
            severity="error", code="VERSION_NOT_ADVANCING",
            message="target_version must be greater than base_version",
        ))

    seen: dict[tuple[str, str], set[str]] = {}
    for operation in plan.operations:
        key = (operation.entity_type, operation.entity_id)
        seen.setdefault(key, set()).add(operation.operation)

        if not operation.entity_id:
            issues.append(PlanValidationIssue(
                severity="error", code="EMPTY_ENTITY_ID",
                message="entity_id must not be empty", seq=operation.seq,
            ))
        if operation.operation in ("CREATE", "UPDATE") and operation.after is None:
            issues.append(PlanValidationIssue(
                severity="warning", code="MISSING_AFTER",
                message=f"{operation.operation} has no after payload", seq=operation.seq,
            ))
        if operation.operation == "DELETE" and operation.before is None:
            issues.append(PlanValidationIssue(
                severity="warning", code="MISSING_BEFORE",
                message="DELETE has no before payload (rollback loses original state)",
                seq=operation.seq,
            ))
        if operation.operation == "RELINK":
            for field in ("source_object_id", "target_object_id"):
                if not (operation.after or {}).get(field):
                    issues.append(PlanValidationIssue(
                        severity="error", code="RELINK_MISSING_ENDPOINT",
                        message=f"RELINK after.{field} is required", seq=operation.seq,
                    ))
        if operation.operation == "VISUAL_STATE_UPDATE":
            # after 是 dict[str, Any] 不经 CamelModel 别名转换：学习检测器产出
            # camelCase（visualState），手写 ChangeSet 可能用 snake_case。两者都认，
            # 否则学习驱动的世界变化会全部被误判为 INVALID_VISUAL_STATE 而无法执行。
            payload = operation.after or {}
            state = str(payload.get("visualState") or payload.get("visual_state") or "")
            if state not in VISUAL_LEARNING_STATES:
                issues.append(PlanValidationIssue(
                    severity="error", code="INVALID_VISUAL_STATE",
                    message=f"visual_state {state!r} not in {VISUAL_LEARNING_STATES}",
                    seq=operation.seq,
                ))

    for key, kinds in seen.items():
        if "CREATE" in kinds and "DELETE" in kinds:
            issues.append(PlanValidationIssue(
                severity="error", code="CONTRADICTORY_OPERATIONS",
                message=f"{key[0]}:{key[1]} is both CREATE and DELETE in one plan",
            ))

    return PlanValidationReport(
        valid=not any(i.severity == "error" for i in issues), issues=issues,
    )


__all__ = ["plan_changes", "validate_plan"]
