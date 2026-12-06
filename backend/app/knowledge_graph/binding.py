"""M4.5.4：证据绑定校验。

### 这个模块存在的理由

M4.4 的 commit 有一个逻辑漏洞：绑定阶段只要 `evidence_id` 出现在 grounded 集合里、
能解析成 UUID、DB 里查得到，就写绑定；否则 `skipped_bindings += 1` 悄悄跳过，
**图谱照样标 committed**。这等于「关键证据找不到就当它不存在」，与 §6
「不许悄悄跳过关键 Evidence 仍标记完整提交」直接冲突。

### 判定分成两层

1. **可选 vs 必要**：`EvidenceBindingSuggestion.is_required`。必要证据校验不过 →
   整次 commit 失败（抛 `GraphValidationError`，事务整体回滚）；可选证据校验不过 →
   跳过但记进报告。
2. **六项校验**（顺序执行，第一条不过就停）：
   - `REF`：`node_ref` 必须在本次提交的节点集合里
   - `EXISTS`：该证据在真源里存在（`resolve` 返回 None 即不存在）
   - `PERSIST`：PG 后端要求解析出来的证据带持久化 UUID（`db_evidence_id`），
     只有 slug 没有 DB id 说明解析器给的不是真身
   - `OWNER`：证据所属任务的 owner 与提交者一致
   - `JOB`：证据所属任务在本次提交的 `job_ids` 里
   - `CHUNK`：`source_chunk_id` / `learning_source_id` 若填了，必须与证据自己的
     chunk/source 一致

### 关于两套 ID

M4.3 对外用 slug（`evd-00000001` / `src-00000001` / chunk slug），PG 里是 UUID。
草稿里的绑定写的是 slug，落 `graph_evidence_bindings` 的外键需要 UUID。所以
`ResolvedEvidence` 同时带 slug 与 db id：slug 用来做一致性校验，db id 用来写
FK。只有 slug、没有 db id 时（内存后端）直接用 slug。

**注意**：判定的是「解析结果有没有 DB id」，不是「输入字符串长得像不像 UUID」。
两者不等价——把「不像 UUID」当成失败，会让所有 M4.3 传来的合法规格 slug 在
M4.4 一律绑不上，最终逼着调用方去猜 UUID。解析器同时接受 slug 与 UUID
（`PgGraphStore.evidence_resolver` 两种都查），校验只认解析出来的结果。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from app.knowledge_graph.schemas import EvidenceBindingSuggestion

BindingReason = str
Resolver = Callable[[str], "ResolvedEvidence | None"]


@dataclass(slots=True)
class ResolvedEvidence:
    """一条已持久化证据的校验相关字段（由存储层查出）。

    slug 字段与草稿里的 binding 对齐；`db_*` 是写外键用的真实 ID（PG 版为 UUID
    字符串，内存版留 None 表示「用 slug 就行」）。
    """

    key: str
    owner: str
    job_id: str | None = None
    chunk_id: str | None = None
    source_id: str | None = None
    db_evidence_id: str | None = None
    db_chunk_id: str | None = None
    db_source_id: str | None = None


@dataclass(slots=True)
class BindingOutcome:
    """单条绑定的判定结果。"""

    binding: EvidenceBindingSuggestion
    accepted: bool
    reason: BindingReason = ""
    resolved: ResolvedEvidence | None = None


@dataclass(slots=True)
class BindingDecision:
    """整批绑定的判定结果 + 完整性报告。"""

    validated: bool = True
    accepted: list[BindingOutcome] = field(default_factory=list)
    rejected: list[BindingOutcome] = field(default_factory=list)
    missing_required: list[BindingOutcome] = field(default_factory=list)

    @property
    def can_commit(self) -> bool:
        """必要证据全部绑上才能提交。可选证据缺失不阻断，但会降级。

        注意这里**不以 `validated` 为前提**：`validated=False` 表示「没有接真源、
        没法核验」（内存后端未挂 resolver 的情形），此时有绑定也照原样收下并在
        报告里明示未核验；真正阻断提交的只有「必要证据被查证后确认不合法」。
        两者混在一起会让「没有任何绑定的正常提交」在 Mock 后端莫名失败。
        """
        return not self.missing_required

    @property
    def complete(self) -> bool:
        """100% 绑定（含可选证据）。`can_commit` 为真而它为假 = 有可选证据被跳过。"""
        return self.can_commit and not self.rejected

    def issues(self) -> list[dict[str, Any]]:
        """转成 ValidationIssue 形状，供 commit 抛 422 时带上明细。"""
        return [
            {
                "code": "EVIDENCE_BINDING",
                "object_id": outcome.binding.node_ref,
                "message": f"{outcome.reason}（evidence={outcome.binding.evidence_id}）",
                "severity": "error",
            }
            for outcome in self.missing_required
        ]

    def report(self) -> dict[str, Any]:
        """对外完整性报告。"""
        items: list[dict[str, Any]] = []
        for outcome in self.accepted:
            items.append(
                {
                    "evidenceId": outcome.binding.evidence_id,
                    "nodeRef": outcome.binding.node_ref,
                    "required": outcome.binding.is_required,
                    "status": "bound",
                    "reason": "",
                }
            )
        for outcome in self.rejected:
            items.append(
                {
                    "evidenceId": outcome.binding.evidence_id,
                    "nodeRef": outcome.binding.node_ref,
                    "required": False,
                    "status": "skipped",
                    "reason": outcome.reason,
                }
            )
        for outcome in self.missing_required:
            items.append(
                {
                    "evidenceId": outcome.binding.evidence_id,
                    "nodeRef": outcome.binding.node_ref,
                    "required": True,
                    "status": "rejected",
                    "reason": outcome.reason,
                }
            )
        return {
            "validated": self.validated,
            "total": len(items),
            "bound": len(self.accepted),
            "skippedOptional": len(self.rejected),
            "missingRequired": len(self.missing_required),
            "complete": self.complete,
            "items": items,
        }


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return False
    return True


def evaluate_bindings(
    bindings: Iterable[EvidenceBindingSuggestion],
    *,
    node_refs: set[str],
    owner: str,
    job_ids: set[str],
    resolve: Resolver | None = None,
    require_persistent_ids: bool = False,
) -> BindingDecision:
    """逐条跑校验，返回判定与报告。

    `resolve` 由存储层提供（PG 版查 `knowledge_evidence`，内存版查自己的表），
    这样校验规则只有一份，两种后端不会跑出两套结论 —— M4.4 的 T6（两种 Store
    行为差异）正是没有这层抽象导致的。
    """
    decision = BindingDecision(validated=resolve is not None)
    for binding in bindings:
        if resolve is None:
            # 没有真源可查：按原样放行，但整份报告标 validated=False。
            decision.accepted.append(
                BindingOutcome(
                    binding=binding,
                    accepted=True,
                    resolved=ResolvedEvidence(
                        key=binding.evidence_id,
                        owner=owner,
                        chunk_id=binding.source_chunk_id or None,
                        source_id=binding.learning_source_id or None,
                    ),
                )
            )
            continue
        outcome = _check(
            binding,
            node_refs=node_refs,
            owner=owner,
            job_ids=job_ids,
            resolve=resolve,
            require_persistent_ids=require_persistent_ids,
        )
        if outcome.accepted:
            decision.accepted.append(outcome)
        elif binding.is_required:
            decision.missing_required.append(outcome)
        else:
            decision.rejected.append(outcome)
    return decision


def _check(
    binding: EvidenceBindingSuggestion,
    *,
    node_refs: set[str],
    owner: str,
    job_ids: set[str],
    resolve: Resolver,
    require_persistent_ids: bool,
) -> BindingOutcome:
    def fail(reason: str) -> BindingOutcome:
        return BindingOutcome(binding=binding, accepted=False, reason=reason)

    if binding.node_ref not in node_refs:
        return fail("REF: node_ref 不在本次提交的节点集合内")

    resolved = resolve(binding.evidence_id)
    if resolved is None:
        return fail("EXISTS: 证据在知识库中不存在")

    if require_persistent_ids and not (resolved.db_evidence_id or "").strip():
        return fail("PERSIST: 解析到的证据没有持久化 ID（草稿里的 slug 找不到对应记录）")

    if resolved.owner != owner:
        return fail("OWNER: 证据属于其他用户")

    if job_ids and str(resolved.job_id or "") not in job_ids:
        return fail("JOB: 证据不属于本次提交的采集任务")

    if binding.source_chunk_id and resolved.chunk_id != binding.source_chunk_id:
        return fail("CHUNK: source_chunk_id 与证据自己的分块不一致")

    if binding.learning_source_id and resolved.source_id != binding.learning_source_id:
        return fail("CHUNK: learning_source_id 与证据自己的来源不一致")

    return BindingOutcome(binding=binding, accepted=True, resolved=resolved)


__all__ = [
    "BindingDecision",
    "BindingOutcome",
    "ResolvedEvidence",
    "Resolver",
    "evaluate_bindings",
]
