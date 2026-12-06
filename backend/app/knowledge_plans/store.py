"""草稿存储（M4.2 §6 生命周期 + 版本记录）。

**为什么先用进程内存储而不是立刻建表**：M4.2 的范围是「生成 + 草稿生命周期」，
它的真难点是五阶段编排与业务校验；把持久化一起做会让这一阶段的失败面翻倍
（编排错了 → 数据库里留一堆脏草稿）。因此这里做成一个显式的 Repository 边界：
接口按「未来会换 PG」的形状定义，实现先给内存版。换实现只要替换 `PlanDraftStore`
的实例，Service 一行不改。

**已知限制（会写进交付文档）**：进程内存储在多 worker / 重启后丢失。这不是
「设计取舍」而是「本阶段未做」——`DeploymentConfig` 里单 worker 启动，且草稿是
生成产物、可重新生成，丢了的代价可接受。

**版本记录为什么存快照而不是只存 diff**：一份计划 3-8 KB，存全量快照的成本可以
忽略；而 diff 需要一套重建逻辑，重建错了会让「回看历史版本」这件事本身不可信。

**为什么每个动作都记一个版本**：§6 要求「记录版本」。只在确认时记会让「用户改过
三次才确认」这段过程消失，而这段过程恰恰是评估提示词质量最有用的数据。
"""
from __future__ import annotations

import hashlib
import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol

from app.knowledge_plans.exceptions import PlanNotFoundError, PlanStateError
from app.knowledge_plans.schemas import (
    TERMINAL_STATUSES,
    DraftStatus,
    GenerationMetadata,
    KnowledgePlanDraft,
)


def _now() -> str:
    """统一时间格式：带时区的 ISO8601。

    不用裸 `datetime.utcnow()`：它返回 naive 时间，与前端 `new Date()` 解析出的
    本地时间混在一起会差 8 小时。带偏移量的字符串两边都不会误读。
    """
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class PlanVersion:
    """一次状态变更的不可变快照。"""

    version: int
    status: DraftStatus
    reason: str
    revision: int
    created_at: str
    node_count: int
    plan: KnowledgePlanDraft | None


@dataclass(slots=True)
class PlanDraft:
    """一份草稿的可变状态 + 全部历史版本。"""

    draft_id: str
    owner: str
    status: DraftStatus
    revision: int
    goal: str
    plan: KnowledgePlanDraft | None
    metadata: GenerationMetadata
    dedupe_key: str
    created_at: str
    updated_at: str
    confirmed_at: str | None = None
    idempotency_key: str | None = None
    versions: list[PlanVersion] = field(default_factory=list)

    def add_version(self, *, reason: str) -> None:
        """把当前状态追加为一个版本；版本号 = 已有版本数 + 1。"""
        self.versions.append(
            PlanVersion(
                version=len(self.versions) + 1,
                status=self.status,
                reason=reason,
                revision=self.revision,
                created_at=_now(),
                node_count=len(self.plan.nodes) if self.plan else 0,
                plan=self.plan,
            )
        )


class PlanStorePort(Protocol):
    """草稿存储的跨模块契约（M4.5 §5）。

    只声明**其他模块会用到**的方法。M4.4 的 GraphService 需要按 ID/业务键找
    计划，M4.5 的 deps 需要在 PG 与内存两种实现之间切换 —— 它们都只依赖这个
    协议，不依赖 `PlanDraftStore` 这个具体类。

    方法清单刻意保持最小：契约面越大，换实现时越容易被某个「其实只有一处用」
    的便捷方法绊住。
    """

    def get(self, draft_id: str, *, owner: str) -> PlanDraft: ...

    def list_for_owner(self, *, owner: str, limit: int = 50) -> list[PlanDraft]: ...

    def versions(self, draft_id: str, *, owner: str) -> list[PlanVersion]: ...


class PlanDraftStore:
    """进程内草稿存储。所有公开方法都做 owner 校验（§5 用户隔离）。"""

    def __init__(self) -> None:
        self._drafts: dict[str, PlanDraft] = {}
        # 单一锁足够：操作都是内存里的字典读写 + 列表 append，粒度远小于一个请求。
        # 用 RLock 是因为 confirm() 内部会调用 add_version()，未来若有嵌套调用不会自锁。
        self._lock = threading.RLock()

    # ------------------------------------------------------------ 写入

    def create(
        self,
        *,
        owner: str,
        goal: str,
        dedupe_key: str,
        idempotency_key: str | None = None,
    ) -> PlanDraft:
        """新建一份 generating 状态的草稿，并立即记录版本 1。"""
        with self._lock:
            draft = PlanDraft(
                draft_id=f"plan-{uuid.uuid4().hex[:16]}",
                owner=owner,
                status=DraftStatus.GENERATING,
                revision=1,
                goal=goal,
                plan=None,
                metadata=GenerationMetadata(),
                dedupe_key=dedupe_key,
                created_at=_now(),
                updated_at=_now(),
                idempotency_key=idempotency_key,
            )
            draft.add_version(reason="created")
            self._drafts[draft.draft_id] = draft
            return draft

    def acquire(
        self,
        *,
        owner: str,
        goal: str,
        dedupe_key: str,
        idempotency_key: str | None = None,
    ) -> tuple[PlanDraft, bool]:
        """原子地「查可复用 → 没有才新建」，返回 (草稿, 是否复用)。

        为什么必须是一个方法而不是让 Service 先 find 再 create：两次点击并发
        到达时，两边都可能在自己查完之后、对方写入之前通过检查，于是同一个
        目标建出两份草稿——用户会看到两份互相无关的计划，取消其中一份还以为
        已经取消干净了。查询与写入必须在同一把锁内完成，中间不留窗口。
        """
        with self._lock:
            if idempotency_key:
                existing = self.find_by_idempotency(owner=owner, key=idempotency_key)
                if existing is not None:
                    return existing, True

            active = self.find_active(owner=owner, dedupe_key=dedupe_key)
            if active is not None:
                return active, True

            return (
                self.create(
                    owner=owner,
                    goal=goal,
                    dedupe_key=dedupe_key,
                    idempotency_key=idempotency_key,
                ),
                False,
            )

    def complete_generation(
        self,
        draft_id: str,
        *,
        plan: KnowledgePlanDraft,
        metadata: GenerationMetadata,
    ) -> PlanDraft:
        """生成成功：generating → draft，并记录版本。"""
        with self._lock:
            draft = self._require(draft_id)
            draft.plan = plan
            draft.metadata = metadata
            draft.status = DraftStatus.DRAFT
            draft.updated_at = _now()
            draft.add_version(reason="generated")
            return draft

    def fail_generation(
        self,
        draft_id: str,
        *,
        metadata: GenerationMetadata,
        reason: str,
    ) -> PlanDraft:
        """生成失败：generating → failed（终态，但保留草稿便于排查）。"""
        with self._lock:
            draft = self._require(draft_id)
            draft.metadata = metadata
            draft.status = DraftStatus.FAILED
            draft.updated_at = _now()
            draft.add_version(reason=f"generation_failed: {reason}")
            return draft

    def replace_plan(
        self,
        draft_id: str,
        *,
        owner: str,
        plan: KnowledgePlanDraft,
        reason: str = "user_edit",
    ) -> PlanDraft:
        """用户修改：revision+1，状态保持 draft。终态草稿拒绝修改。"""
        with self._lock:
            draft = self._require_owned(draft_id, owner)
            if draft.status in TERMINAL_STATUSES:
                raise PlanStateError(
                    f"draft in status '{draft.status.value}' can no longer be modified",
                    current_status=draft.status.value,
                )
            draft.plan = plan
            draft.revision += 1
            draft.status = DraftStatus.DRAFT
            draft.updated_at = _now()
            draft.add_version(reason=reason)
            return draft

    def confirm(self, draft_id: str, *, owner: str) -> PlanDraft:
        """draft → confirmed（终态）。"""
        with self._lock:
            draft = self._require_owned(draft_id, owner)
            if draft.status is DraftStatus.CONFIRMED:
                # 幂等：重复确认不报错，也不新增版本（否则版本表会被点击污染）。
                return draft
            if draft.status in TERMINAL_STATUSES:
                raise PlanStateError(
                    f"draft in status '{draft.status.value}' cannot be confirmed",
                    current_status=draft.status.value,
                )
            draft.status = DraftStatus.CONFIRMED
            draft.confirmed_at = _now()
            draft.updated_at = draft.confirmed_at
            draft.add_version(reason="confirmed")
            return draft

    def reject(self, draft_id: str, *, owner: str) -> PlanDraft:
        """draft → rejected（终态）。用于「用户放弃这份草稿」。"""
        with self._lock:
            draft = self._require_owned(draft_id, owner)
            if draft.status is DraftStatus.REJECTED:
                return draft
            if draft.status in TERMINAL_STATUSES:
                raise PlanStateError(
                    f"draft in status '{draft.status.value}' cannot be rejected",
                    current_status=draft.status.value,
                )
            draft.status = DraftStatus.REJECTED
            draft.updated_at = _now()
            draft.add_version(reason="rejected")
            return draft

    def remember_materialization(
        self, draft_id: str, *, node_count: int, relation_count: int
    ) -> None:
        """把落库结果写进版本备注，避免重复 materialize 时重复统计。"""
        with self._lock:
            draft = self._require(draft_id)
            draft.add_version(
                reason=f"materialized nodes={node_count} relations={relation_count}"
            )

    # ------------------------------------------------------------ 读取

    def get(self, draft_id: str, *, owner: str) -> PlanDraft:
        """按 id 取草稿，同时校验归属。

        非本人草稿返回 404 而不是 403：403 会泄漏「这个 id 存在」，
        配合可枚举的 id 就成了探测他人数据量的工具。
        """
        with self._lock:
            return self._require_owned(draft_id, owner)

    def find_active(self, *, owner: str, dedupe_key: str) -> PlanDraft | None:
        """找同一目标的「在途或已产出」草稿。

        必须包含 `generating`：并发两个请求时，先到的草稿还停在 generating，
        若只认 `draft` 状态，后到的一方查不到就再建一份——用户最终看到两份互不
        相关的计划。`generating` 也纳入命中范围，后到者拿到同一 draftId 并被告知
        「还在生成」，既不重复建也不重复外呼。
        """
        with self._lock:
            for draft in self._drafts.values():
                if (
                    draft.owner == owner
                    and draft.dedupe_key == dedupe_key
                    and draft.status in (DraftStatus.GENERATING, DraftStatus.DRAFT)
                ):
                    return draft
            return None

    def find_reusable(self, *, owner: str, dedupe_key: str) -> PlanDraft | None:
        """找可复用的同名草稿（仅 status=draft）。

        只复用 `draft` 状态：`confirmed` 说明用户已经用过这份计划，再提交同一目标
        通常是想重新生成（可能想换个角度）；`failed` 更是需要重试。
        """
        with self._lock:
            for draft in self._drafts.values():
                if (
                    draft.owner == owner
                    and draft.dedupe_key == dedupe_key
                    and draft.status is DraftStatus.DRAFT
                    and draft.plan is not None
                ):
                    return draft
            return None

    def find_by_idempotency(self, *, owner: str, key: str) -> PlanDraft | None:
        with self._lock:
            for draft in self._drafts.values():
                if draft.owner == owner and draft.idempotency_key == key:
                    return draft
            return None

    def list_for_owner(self, *, owner: str, limit: int = 50) -> list[PlanDraft]:
        """最近创建的在前；只返回本人的。"""
        with self._lock:
            items = [d for d in self._drafts.values() if d.owner == owner]
            items.sort(key=lambda d: d.created_at, reverse=True)
            return items[:limit]

    def versions(self, draft_id: str, *, owner: str) -> list[PlanVersion]:
        with self._lock:
            return list(self._require_owned(draft_id, owner).versions)

    def clear(self) -> None:
        """测试用：清空全部草稿。"""
        with self._lock:
            self._drafts.clear()

    # ------------------------------------------------------------ 内部

    def _require(self, draft_id: str) -> PlanDraft:
        draft = self._drafts.get(draft_id)
        if draft is None:
            raise PlanNotFoundError(draft_id)
        return draft

    def _require_owned(self, draft_id: str, owner: str) -> PlanDraft:
        draft = self._require(draft_id)
        if draft.owner != owner:
            # 与「不存在」同义处理，理由见 get() 的注释。
            raise PlanNotFoundError(draft_id)
        return draft


def dedupe_key_for(
    *,
    owner: str,
    goal: str,
    current_level: str | None,
    time_constraint: str | None,
    constraints: list[str],
    preferred_focus: str | None,
) -> str:
    """按「用户 + 目标画像」派生去重键。

    归一化三点：goal 去空白、constraints 排序（同一组约束换个顺序不该算新目标）、
    全部转小写前先保留原文大小写——中文没有大小写，英文目标里大小写通常无意义，
    所以统一 lower。
    """
    payload = {
        "owner": owner,
        "goal": goal.strip().lower(),
        "level": (current_level or "").strip().lower(),
        "time": (time_constraint or "").strip().lower(),
        "constraints": sorted(c.strip().lower() for c in constraints if c.strip()),
        "focus": (preferred_focus or "").strip().lower(),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


__all__ = [
    "PlanDraft",
    "PlanDraftStore",
    "PlanVersion",
    "dedupe_key_for",
]
