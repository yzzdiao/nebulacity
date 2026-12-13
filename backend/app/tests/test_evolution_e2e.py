"""M5.6 §六 两个端到端场景测试。

任务书 §六 要求两条贯穿全链路的场景验证，本文件专门覆盖，不重复
`test_evolution.py` 的单元级断言：

- **场景 A（知识演化全链路）**：城市已有 LangGraph 相关知识 → 上游图谱新增
  「LangGraph Checkpointer」节点与一条依赖关系 → 变化检测 → 规划 → 校验 →
  执行 → 历史账本 → compare → 回滚 → 回滚幂等重放。全程断言版本单调递增、
  回滚不删历史、重放不产生第二个版本。
- **场景 B（学习演化不改结构）**：同一建筑在「连续答错 → 待复习 → 掌握度
  提升」三阶段只产出 VISUAL_STATE_UPDATE；断言**没有任何一次演化产出
  CREATE/DELETE/UPDATE/RELINK/REPOSITION**，即答错题永远不会拆楼，且视觉态
  随掌握度单调回到 mastered。

两个场景都在内存 store 上跑完整个 service 链路（真实 PG 路径由
`test_evolution.py::test_e09` 覆盖），因此不需要外部依赖。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.evolution.learning_detector import (
    classify_learning_visual, diff_learning_progress,
)
from app.evolution.schemas import (
    ChangeItem, EvolutionPlan, VISUAL_LEARNING_STATES,
)
from app.evolution.service import EvolutionService
from app.evolution.store import InMemoryEvolutionStore

OWNER = "m56-e2e-owner"
OTHER = "m56-e2e-other"
WORLD = "world-langgraph"

# 场景 A 的上游图谱：城市已建成，LangGraph 相关三条知识 + 一条依赖关系。
_GRAPH_BEFORE = {
    "nodes": [
        {"source_ref": "lg-state", "canonical_name": "LangGraph State",
         "category": "concept", "difficulty": "intermediate",
         "definition": "图内共享的可变状态字典"},
        {"source_ref": "lg-node", "canonical_name": "LangGraph Node",
         "category": "concept", "difficulty": "intermediate",
         "definition": "接收 state 并返回增量更新的函数"},
        {"source_ref": "lg-edge", "canonical_name": "LangGraph Edge",
         "category": "concept", "difficulty": "basic",
         "definition": "决定下一个执行节点的路由"},
    ],
    "relations": [
        {"relation_slug": "lg-state->lg-node", "relation_type": "prerequisite",
         "source_ref": "lg-state", "target_ref": "lg-node",
         "evidence_status": "supported"},
    ],
}

# 上游新增 Checkpointer + 一条新的依赖关系（Checkpointer 依赖 State）。
_GRAPH_AFTER = {
    "nodes": [
        *_GRAPH_BEFORE["nodes"],
        {"source_ref": "lg-checkpointer", "canonical_name": "LangGraph Checkpointer",
         "category": "concept", "difficulty": "advanced",
         "definition": "按 thread_id 持久化图状态的组件"},
    ],
    "relations": [
        *_GRAPH_BEFORE["relations"],
        {"relation_slug": "lg-state->lg-checkpointer", "relation_type": "prerequisite",
         "source_ref": "lg-state", "target_ref": "lg-checkpointer",
         "evidence_status": "supported"},
    ],
}

_STRUCTURAL_OPS = {"CREATE", "UPDATE", "DELETE", "RELINK", "REPOSITION"}


def _service() -> tuple[EvolutionService, InMemoryEvolutionStore]:
    store = InMemoryEvolutionStore()
    return EvolutionService(store), store


def _iso(offset_days: int = 0) -> str:
    return (
        datetime.now(timezone.utc) + timedelta(days=offset_days)
    ).isoformat(timespec="seconds")


def _progress(
    node_ref: str, *, mastery: float, attempts: int,
    status: str = "learning", next_review_at: str | None = None,
) -> dict:
    return {
        "node_ref": node_ref,
        "learning_status": status,
        "mastery_score": mastery,
        "attempt_count": attempts,
        "next_review_at": next_review_at,
    }


# ============================================ 场景 A：知识演化全链路
def test_s06a_knowledge_evolution_full_chain():
    service, store = _service()

    # --- 1. 检测：上游新增 1 个节点 + 1 条关系，产出 2 个结构变化
    change_set = service.detect_knowledge(
        owner=OWNER, world_id=WORLD, graph_id="graph-langgraph",
        before_graph=_GRAPH_BEFORE, after_graph=_GRAPH_AFTER,
        base_version=0, base_graph_version=3, target_graph_version=4,
    )
    assert change_set.owner == OWNER
    assert change_set.world_id == WORLD
    assert change_set.base_version == 0
    assert change_set.target_graph_version == 4
    assert change_set.checksum, "checksum 必须自动计算"
    ops = sorted((c.operation, c.entity_id) for c in change_set.changes)
    assert ops == [
        ("CREATE", "node:lg-checkpointer"),
        ("CREATE", "rel:lg-state->lg-checkpointer"),
    ]
    # 检测是纯函数：不落 run、不落历史。
    assert service.list_runs(owner=OWNER) == []
    assert service.history(owner=OWNER, world_id=WORLD).total == 0

    # checksum 与快照键序无关（重复检测得到同一个 checksum）。
    reordered = {
        "nodes": list(reversed(_GRAPH_AFTER["nodes"])),
        "relations": list(reversed(_GRAPH_AFTER["relations"])),
    }
    again = service.detect_knowledge(
        owner=OWNER, world_id=WORLD, graph_id="graph-langgraph",
        before_graph=_GRAPH_BEFORE, after_graph=reordered,
        base_version=0, base_graph_version=3, target_graph_version=4,
    )
    assert again.checksum == change_set.checksum

    # --- 2. 规划：结构操作按 CREATE→UPDATE→REPOSITION→... 排序，seq 从 1 连续
    plan = service.plan(change_set)
    assert plan.base_version == 0
    assert plan.target_version == 1
    assert plan.change_checksum == change_set.checksum
    assert [op.seq for op in plan.operations] == [1, 2]
    assert all(op.operation == "CREATE" for op in plan.operations)
    assert all(op.source == "knowledge" for op in plan.operations)

    # --- 3. 校验通过
    report = service.validate(plan)
    assert report.valid is True
    assert [i for i in report.issues if i.severity == "error"] == []

    # --- 4. prepare：落 detected run（幂等）
    detail = service.prepare(change_set)
    run_slug = detail.run.run_slug
    assert detail.run.status == "detected"
    assert detail.run.base_version == 0
    assert detail.run.target_version == 1
    assert len(detail.operations) == 2
    # 同一 change_set 再 prepare 一次 → 复用同一个 run，不产生第二个。
    replay = service.prepare(change_set)
    assert replay.run.run_slug == run_slug
    assert len(service.list_runs(owner=OWNER)) == 1

    # --- 5. 执行：版本 0 → 1，写流水 + 历史
    executed = service.execute(run_slug, owner=OWNER, base_version=0)
    assert executed.replayed is False
    assert executed.target_version == 1
    assert executed.applied_operations == 2
    assert executed.run.status == "applied"
    assert service.current_version(owner=OWNER, world_id=WORLD) == 1

    # --- 6. 重复执行 → 幂等重放，版本不再前进
    replayed = service.execute(run_slug, owner=OWNER, base_version=0)
    assert replayed.replayed is True
    assert replayed.applied_operations == 0
    assert service.current_version(owner=OWNER, world_id=WORLD) == 1

    # --- 7. 历史账本：一条 evolve 记录，跨 owner 不可见
    ledger = service.history(owner=OWNER, world_id=WORLD)
    assert ledger.total == 1
    entry = ledger.items[0]
    assert entry.previous_version == 0
    assert entry.current_version == 1
    assert entry.action == "evolve"
    assert entry.execution_status == "success"
    assert entry.executed_operation_count == 2
    assert entry.run_slug == run_slug
    assert service.history(owner=OTHER, world_id=WORLD).total == 0

    # --- 8. compare：版本 0→1 的操作差就是这两个 CREATE
    diff = service.compare(
        owner=OWNER, world_id=WORLD, from_version=0, to_version=1,
    )
    assert diff.total == 2
    assert {(i.operation, i.entity_id) for i in diff.items} == {
        ("CREATE", "node:lg-checkpointer"),
        ("CREATE", "rel:lg-state->lg-checkpointer"),
    }
    # 空区间合法且为空。
    assert service.compare(
        owner=OWNER, world_id=WORLD, from_version=1, to_version=1,
    ).total == 0

    # --- 9. 回滚到版本 0：作为**新版本 2** 追加，不删历史
    rollback = service.rollback(
        owner=OWNER, world_id=WORLD, target_version=0, reason="回滚上游 schema 变更",
    )
    assert rollback.from_version == 1
    assert rollback.to_version == 0
    assert rollback.replayed is False
    assert rollback.restored_operations == 2
    assert service.current_version(owner=OWNER, world_id=WORLD) == 2

    after_rollback = service.history(owner=OWNER, world_id=WORLD)
    assert after_rollback.total == 2, "回滚必须追加新记录，不能删除原记录"
    assert [h.action for h in after_rollback.items] == ["evolve", "rollback"]
    assert after_rollback.items[0].current_version == 1, "原 evolve 记录仍在"

    # --- 10. 再次回滚同一目标：幂等键含 current，所以这是**新的一次合法回滚**
    # （版本 2 → 3），而不是重放；语义与 test_evolution.py::e06 一致。
    repeated = service.rollback(
        owner=OWNER, world_id=WORLD, target_version=0, reason="再次回滚同一目标",
    )
    assert repeated.replayed is False
    assert repeated.from_version == 2
    assert repeated.to_version == 0
    assert service.current_version(owner=OWNER, world_id=WORLD) == 3
    assert service.history(owner=OWNER, world_id=WORLD).total == 3
    assert [
        (h.previous_version, h.current_version, h.action)
        for h in service.history(owner=OWNER, world_id=WORLD).items
    ] == [(0, 1, "evolve"), (1, 2, "rollback"), (2, 3, "rollback")]

    # --- 11. 回滚后仍可在新基线继续演化（版本 3 → 4）
    follow_up = service.detect_knowledge(
        owner=OWNER, world_id=WORLD, graph_id="graph-langgraph",
        before_graph=_GRAPH_AFTER, after_graph=_GRAPH_BEFORE,
        base_version=3, base_graph_version=4, target_graph_version=5,
    )
    follow_detail = service.prepare(follow_up)
    follow_exec = service.execute(
        follow_detail.run.run_slug, owner=OWNER, base_version=3,
    )
    assert follow_exec.target_version == 4
    assert service.current_version(owner=OWNER, world_id=WORLD) == 4
    assert service.history(owner=OWNER, world_id=WORLD).total == 4


def test_s06a_execute_rejects_stale_base_version():
    """场景 A 补充：客户端拿旧 base_version 执行必须被拒（防过期覆盖）。"""
    service, _ = _service()
    change_set = service.detect_knowledge(
        owner=OWNER, world_id=WORLD, graph_id="graph-langgraph",
        before_graph=_GRAPH_BEFORE, after_graph=_GRAPH_AFTER,
        base_version=0, base_graph_version=3, target_graph_version=4,
    )
    detail = service.prepare(change_set)
    from app.evolution.exceptions import EvolutionVersionConflictError

    with pytest.raises(EvolutionVersionConflictError):
        service.execute(
            detail.run.run_slug, owner=OWNER, base_version=9,
        )
    # 版本未被推进，也没有半截历史。
    assert service.current_version(owner=OWNER, world_id=WORLD) == 0
    assert service.history(owner=OWNER, world_id=WORLD).total == 0


# ================================== 场景 B：学习演化不改图谱结构
_TRACE = {
    "lg-state": "sb-000000000001",
    "lg-node": "sb-000000000002",
    "lg-checkpointer": "sb-000000000003",
}


def test_s06b_learning_evolution_never_touches_structure():
    """连续答错 → 待复习 → 掌握度提升：只有视觉态变化，零结构操作。"""
    service, store = _service()

    # 阶段 0：三栋楼都还没学。
    stage0 = {
        "lg-state": _progress("lg-state", mastery=0.0, attempts=0, status="not-started"),
        "lg-node": _progress("lg-node", mastery=0.0, attempts=0, status="not-started"),
        "lg-checkpointer": _progress(
            "lg-checkpointer", mastery=0.0, attempts=0, status="not-started"
        ),
    }

    # 阶段 1：连续答错 —— state 与 node 各答 3 次全错，mastery 很低。
    stage1 = {
        "lg-state": _progress("lg-state", mastery=0.2, attempts=3),
        "lg-node": _progress("lg-node", mastery=0.25, attempts=3),
        "lg-checkpointer": _progress(
            "lg-checkpointer", mastery=0.0, attempts=0, status="not-started"
        ),
    }

    change_set1 = service.detect_learning(
        owner=OWNER, world_id=WORLD,
        before=stage0, after=stage1, trace_index=_TRACE, base_version=0,
    )
    # 三栋楼里两个视觉态变了（not-started → weak），第三个没变不产出。
    assert len(change_set1.changes) == 2
    for change in change_set1.changes:
        assert change.operation == "VISUAL_STATE_UPDATE"
        assert change.entity_type == "visual"
        assert change.source == "learning"
        assert change.entity_id.startswith("sb-")
        assert change.after["visualState"] == "weak"
    # **核心断言：答错题不产生任何结构操作**。
    assert not {c.operation for c in change_set1.changes} & _STRUCTURAL_OPS

    plan1 = service.plan(change_set1)
    assert all(op.operation == "VISUAL_STATE_UPDATE" for op in plan1.operations)
    # 视觉操作排序在最后（_KIND_ORDER 里 VISUAL_STATE_UPDATE=5），且 seq 从 1 连续。
    assert [op.seq for op in plan1.operations] == [1, 2]
    assert service.validate(plan1).valid is True

    detail1 = service.prepare(change_set1)
    exec1 = service.execute(
        detail1.run.run_slug, owner=OWNER, base_version=0,
    )
    assert exec1.applied_operations == 2
    assert service.current_version(owner=OWNER, world_id=WORLD) == 1

    # 阶段 2：到期未复习 —— next_review_at 已过期，视觉态 weak → due。
    stage2 = {
        "lg-state": _progress(
            "lg-state", mastery=0.2, attempts=3, next_review_at=_iso(-1)
        ),
        "lg-node": _progress(
            "lg-node", mastery=0.25, attempts=3, next_review_at=_iso(-1)
        ),
        "lg-checkpointer": _progress(
            "lg-checkpointer", mastery=0.0, attempts=0, status="not-started"
        ),
    }
    change_set2 = service.detect_learning(
        owner=OWNER, world_id=WORLD,
        before=stage1, after=stage2, trace_index=_TRACE, base_version=1,
    )
    assert {c.after["visualState"] for c in change_set2.changes} == {"due"}
    assert all(c.after["due"] is True for c in change_set2.changes)
    assert not {c.operation for c in change_set2.changes} & _STRUCTURAL_OPS

    detail2 = service.prepare(change_set2)
    service.execute(detail2.run.run_slug, owner=OWNER, base_version=1)
    assert service.current_version(owner=OWNER, world_id=WORLD) == 2

    # 阶段 3：复习后掌握度提升 —— due → mastered。
    stage3 = {
        "lg-state": _progress(
            "lg-state", mastery=0.9, attempts=5, status="mastered",
            next_review_at=_iso(+7),
        ),
        "lg-node": _progress(
            "lg-node", mastery=0.85, attempts=4, status="mastered",
            next_review_at=_iso(+7),
        ),
        "lg-checkpointer": _progress(
            "lg-checkpointer", mastery=0.0, attempts=0, status="not-started"
        ),
    }
    change_set3 = service.detect_learning(
        owner=OWNER, world_id=WORLD,
        before=stage2, after=stage3, trace_index=_TRACE, base_version=2,
    )
    assert {c.after["visualState"] for c in change_set3.changes} == {"mastered"}
    assert not {c.operation for c in change_set3.changes} & _STRUCTURAL_OPS

    detail3 = service.prepare(change_set3)
    service.execute(detail3.run.run_slug, owner=OWNER, base_version=2)
    assert service.current_version(owner=OWNER, world_id=WORLD) == 3

    # --- 全链路复盘：所有历史版本里，零结构操作
    all_ops = []
    for version in (1, 2, 3):
        diff = service.compare(
            owner=OWNER, world_id=WORLD, from_version=version - 1, to_version=version,
        )
        all_ops.extend(diff.items)
    assert len(all_ops) == 6
    assert {op.operation for op in all_ops} == {"VISUAL_STATE_UPDATE"}
    assert not {op.operation for op in all_ops} & _STRUCTURAL_OPS
    # 建筑从未被删除：所有受影响 entity_id 都是既有 sb- 建筑。
    assert {op.entity_id for op in all_ops} <= set(_TRACE.values())

    # 历史账本三条 evolve，版本单调递增。
    ledger = service.history(owner=OWNER, world_id=WORLD)
    assert ledger.total == 3
    assert [(h.previous_version, h.current_version) for h in ledger.items] == [
        (0, 1), (1, 2), (2, 3),
    ]
    assert {h.execution_status for h in ledger.items} == {"success"}


def test_s06b_visual_state_projection_recovers_to_mastered():
    """场景 B 补充：全量投影在掌握度回升后稳定回到 mastered，且不写回进度。"""
    service, _ = _service()

    progress = [
        _progress("lg-state", mastery=0.9, attempts=5, status="mastered",
                  next_review_at=_iso(+7)),
        _progress("lg-node", mastery=0.2, attempts=3, next_review_at=_iso(-1)),
        _progress("lg-checkpointer", mastery=0.0, attempts=0, status="not-started"),
    ]
    snapshot_before = [dict(item) for item in progress]

    response = service.visual_state(
        owner=OWNER, world_id=WORLD, progress=progress, trace_index=_TRACE,
    )
    by_node = {item.node_ref: item for item in response.items}
    assert by_node["lg-state"].visual_state == "mastered"
    assert by_node["lg-node"].visual_state == "due"       # 到期覆盖低掌握度
    assert by_node["lg-checkpointer"].visual_state == "not-started"
    assert by_node["lg-node"].due is True
    assert by_node["lg-state"].due is False
    # 五态取值必须在契约枚举内。
    assert {item.visual_state for item in response.items} <= set(VISUAL_LEARNING_STATES)

    # 投影是只读的：输入进度对象没被改写，也没有产生 run / 历史。
    assert progress == snapshot_before
    assert service.list_runs(owner=OWNER) == []
    assert service.history(owner=OWNER, world_id=WORLD).total == 0

    # 恢复：复习完成后 due → mastered。
    recovered = [
        replace_progress(item, mastery=0.9, attempts=6, status="mastered",
                         next_review_at=_iso(+7))
        for item in progress
        if item["node_ref"] == "lg-node"
    ]
    after = service.visual_state(
        owner=OWNER, world_id=WORLD, progress=recovered, trace_index=_TRACE,
    )
    assert after.items[0].visual_state == "mastered"


def replace_progress(
    record: dict, *, mastery: float, attempts: int,
    status: str, next_review_at: str,
) -> dict:
    return {**record, "mastery_score": mastery, "attempt_count": attempts,
            "learning_status": status, "next_review_at": next_review_at}


def test_s06b_unmapped_nodes_never_create_buildings():
    """场景 B 边界：映射不到建筑的节点不产变化，绝不凭空建楼。"""
    sparse_trace = {"lg-state": "sb-000000000001"}
    before = {
        "lg-state": _progress("lg-state", mastery=0.2, attempts=2),
        "lg-orphan": _progress("lg-orphan", mastery=0.9, attempts=5, status="mastered"),
    }
    after = {
        "lg-state": _progress("lg-state", mastery=0.9, attempts=5, status="mastered"),
        "lg-orphan": _progress("lg-orphan", mastery=0.95, attempts=6, status="mastered"),
    }
    changes = diff_learning_progress(
        before, after, trace_index=sparse_trace, now=datetime.now(timezone.utc),
    )
    assert len(changes) == 1
    assert changes[0].entity_id == "sb-000000000001"
    assert changes[0].after["visualState"] == "mastered"
    # 孤儿节点（无建筑映射）一次都没出现在变化里。
    assert all("lg-orphan" not in (c.evidence or []) for c in changes)


def test_s06b_classify_states_are_monotonic():
    """场景 B 契约：五态优先级 due > weak > mastered > learning > not-started。"""
    now = datetime.now(timezone.utc)
    assert classify_learning_visual(
        _progress("n", mastery=0.2, attempts=3, next_review_at=_iso(-1)), now=now
    ) == "due"
    assert classify_learning_visual(
        _progress("n", mastery=0.2, attempts=3), now=now
    ) == "weak"
    assert classify_learning_visual(
        _progress("n", mastery=0.9, attempts=5, status="mastered"), now=now
    ) == "mastered"
    assert classify_learning_visual(
        _progress("n", mastery=0.6, attempts=2), now=now
    ) == "learning"
    assert classify_learning_visual(
        _progress("n", mastery=0.0, attempts=0, status="not-started"), now=now
    ) == "not-started"


__all__: list[str] = []
