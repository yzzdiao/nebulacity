"""M5.5 学习编排。所有跨模块读取都在这里，Store 与算法层不碰布局/草稿/图谱。

**依赖方向**（硬边界，写进 `MODULE_DEPENDENCIES.md`）：
`learning.service` → `layout.store`(读) + `world_planning.store`(读) → 无反向依赖。
学习模块**不写** M5.1/M5.2/M5.3 的任何表；布局与草稿对它始终只读。

**节点元数据来源**：优先用草稿 `buildings[].source_refs[]` 里的 `canonical_name` /
`category` / `difficulty`（M5.2 已经把图节点信息带进来了），拿不到才回落图谱。
这样一次学习面板请求只读两份 store，不发图谱查询。
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.ai.services.ai_service import AIService
from app.learning import prompts, rubric, scheduler, space
from app.learning.dto import (
    AttemptListResponse,
    AttemptResultDTO,
    AttemptSummaryDTO,
    CueDTO,
    DashboardResponse,
    DimensionResultDTO,
    GenerateCueResponse,
    GenerateQuestionsResponse,
    LearningStatsDTO,
    ProgressDTO,
    ProgressListResponse,
    QuestionDTO,
    QuestionListResponse,
    QuestionOptionDTO,
    ReviewPlanDTO,
    ReviewQueueItemDTO,
    ReviewQueueResponse,
    RubricDimensionDTO,
    SpaceMapResponse,
    SpaceUnit,
)
from app.learning.exceptions import (
    LearningNotFoundError,
    LearningSourceError,
    LearningValidationError,
)
from app.learning.schemas import (
    LEARNING_SCHEMA_VERSION,
    MASTERY_ALGORITHM_VERSION,
    MASTERED_THRESHOLD,
    PROMPT_VERSION,
    SCHEDULER_VERSION,
    WEAK_THRESHOLD,
    DimensionVerdict,
    MasteryResult,
    ProgressSnapshot,
    ReviewPlan,
    attempt_slug_for,
    cue_id_for,
    question_id_for,
)
from app.learning.scheduler import ReviewInput
from app.learning.store import (
    AttemptRecord,
    CueRecord,
    LearningStore,
    ProgressRecord,
    QuestionRecord,
)
from app.layout.store import LayoutStore
from app.world_planning.store import PlanningStore

logger = logging.getLogger(__name__)

#: 一次面板请求最多读多少个节点进度。超出部分靠分页。
PROGRESS_PAGE_LIMIT = 500


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


class LearningService:
    """学习闭环的唯一编排入口。"""

    def __init__(
        self,
        store: LearningStore,
        *,
        layout_store: LayoutStore,
        planning_store: PlanningStore,
        ai_service: AIService | None = None,
    ) -> None:
        self.store = store
        self.layouts = layout_store
        self.planning = planning_store
        self.ai = ai_service

    # ------------------------------------------------------------ 空间读取

    def _load_sources(
        self, *, owner: str, layout_id: str
    ) -> tuple[Any, Any]:
        """读取布局与它对应的草稿。两者缺一就明确报错，不猜。"""
        run = self.layouts.get(layout_id, owner=owner)
        if not run.layout:
            raise LearningSourceError(
                f"layout {layout_id} has no computed result yet",
                details={"layoutId": layout_id, "status": run.status},
            )
        from app.layout.schemas import SpatialLayoutResult

        try:
            layout = SpatialLayoutResult.model_validate(run.layout)
        except Exception as exc:  # noqa: BLE001 - 契约不兼容要当数据问题报出
            raise LearningSourceError(
                f"layout {layout_id} payload is not a SpatialLayoutResult: {exc}",
                details={"layoutId": layout_id},
            ) from exc

        draft = None
        if run.draft_id:
            try:
                draft_record = self.planning.get(run.draft_id, owner=owner)
                draft = draft_record
            except Exception:  # noqa: BLE001 - 草稿缺失只降级掉房间层
                logger.info(
                    "learning: draft %s unavailable, room layer disabled", run.draft_id
                )
        return layout, draft

    def _node_index(self, draft: Any) -> dict[str, dict[str, str]]:
        """`node_ref → {label, category, difficulty, definition}`。

        数据来自草稿的 `source_refs`（M5.2 已把图节点信息带进来）。同 ref 多次出现
        时保留**首次**（草稿里第一条就是主引用）。
        """
        index: dict[str, dict[str, str]] = {}
        content = getattr(draft, "content", None) if draft is not None else None
        if content is None:
            return index
        for plan in getattr(content, "buildings", None) or []:
            for ref in getattr(plan, "source_refs", None) or []:
                slug = (getattr(ref, "source_ref", "") or "").strip()
                if not slug or slug in index:
                    continue
                index[slug] = {
                    "label": (getattr(ref, "canonical_name", "") or "").strip() or slug,
                    "category": (getattr(ref, "category", "") or "").strip(),
                    "difficulty": (getattr(ref, "difficulty", "") or "").strip(),
                    "definition": (getattr(ref, "explanation", "") or "").strip(),
                }
        # 房间层的 node_ref 可能不在 source_refs 里 —— 用房间名兜底。
        for plan in getattr(content, "buildings", None) or []:
            for group in getattr(plan, "room_groups", None) or []:
                name = (getattr(group, "name", "") or "").strip()
                for slug in getattr(group, "node_refs", None) or []:
                    slug = (slug or "").strip()
                    if slug and slug not in index:
                        index[slug] = {
                            "label": name or slug,
                            "category": "",
                            "difficulty": "",
                            "definition": "",
                        }
        return index

    def _units(self, *, owner: str, layout_id: str) -> tuple[list[SpaceUnit], dict]:
        layout, draft = self._load_sources(owner=owner, layout_id=layout_id)
        return space.build_space_units(layout, draft), self._node_index(draft)

    # ------------------------------------------------------------ 数据转换

    @staticmethod
    def _progress_dto(record: ProgressRecord) -> ProgressDTO:
        accuracy = (
            record.correct_count / record.attempt_count
            if record.attempt_count > 0
            else 0.0
        )
        return ProgressDTO(
            owner=record.owner,
            node_ref=record.node_ref,
            learning_status=record.learning_status,  # type: ignore[arg-type]
            mastery_score=round(record.mastery_score, 4),
            mastery_level=record.mastery_level,
            confidence_level=round(record.confidence_level, 4),
            attempt_count=record.attempt_count,
            correct_count=record.correct_count,
            incorrect_count=record.incorrect_count,
            correct_streak=record.correct_streak,
            review_count=record.review_count,
            on_time_reviews=record.on_time_reviews,
            accuracy=round(accuracy, 4),
            learning_duration_ms=record.learning_duration_ms,
            importance=record.importance,
            interval_days=record.interval_days,
            ease=record.ease,
            last_reviewed_at=record.last_reviewed_at,
            next_review_at=record.next_review_at,
            mastery_reasons=list(record.mastery_reasons),
            review_reasons=list(record.review_reasons),
            mastery_algorithm=record.mastery_algorithm,
            scheduler_version=record.scheduler_version,
            updated_at=record.updated_at,
        )

    @staticmethod
    def _cue_dto(record: CueRecord) -> CueDTO:
        return CueDTO(
            cue_id=record.cue_id,
            owner=record.owner,
            node_ref=record.node_ref,
            spatial_anchor=record.spatial_anchor,
            visual_metaphor=record.visual_metaphor,
            story=record.story,
            mnemonic=record.mnemonic,
            items=list(record.items),
            revision=record.revision,
            source=record.source,  # type: ignore[arg-type]
            confirmed=record.confirmed,
            provider=record.provider,
            model=record.model,
            updated_at=record.updated_at,
        )

    @staticmethod
    def _question_dto(
        record: QuestionRecord, *, include_answer: bool = True
    ) -> QuestionDTO:
        return QuestionDTO(
            question_id=record.question_id,
            node_ref=record.node_ref,
            question_type=record.question_type,  # type: ignore[arg-type]
            seq=record.seq,
            difficulty=record.difficulty,
            prompt=record.prompt,
            explanation=record.explanation,
            reference_answer=record.reference_answer if include_answer else "",
            rubric=[
                RubricDimensionDTO(
                    key=str(d.get("key", "")),
                    label=str(d.get("label", "")),
                    hint=str(d.get("hint", "")),
                    weight=float(d.get("weight", 0.0) or 0.0),
                    must_hit=bool(d.get("must_hit", False)),
                )
                for d in record.rubric
            ],
            key_points=list(record.key_points),
            options=[
                QuestionOptionDTO(key=str(o.get("key", "")), text=str(o.get("text", "")))
                for o in record.options
            ],
            correct_option=record.correct_option if include_answer else None,
            source=record.source,  # type: ignore[arg-type]
            prompt_version=record.prompt_version,
        )

    @staticmethod
    def _review_dto(plan: ReviewPlan) -> ReviewPlanDTO:
        return ReviewPlanDTO(
            interval_days=plan.interval_days,
            next_review_at=plan.next_review_at,
            ease=plan.ease,
            priority=plan.priority,
            risk=plan.risk,
            reasons=list(plan.reasons),
            scheduler_version=plan.scheduler_version,
        )

    # ------------------------------------------------------------ 空间地图

    def space_map(self, *, owner: str, layout_id: str) -> SpaceMapResponse:
        units, node_index = self._units(owner=owner, layout_id=layout_id)
        records = self.store.list_progress(owner=owner, limit=PROGRESS_PAGE_LIMIT)
        progress = {r.node_ref: self._progress_dto(r) for r in records}
        refs = space.learnable_refs(units)
        stats = self._stats(refs, records, units)
        run = self.layouts.get(layout_id, owner=owner)
        return SpaceMapResponse(
            layout_id=layout_id,
            world_id=getattr(run, "world_id", "") or "",
            units=units,
            progress=progress,
            stats=stats,
        )

    def node_units(self, *, owner: str, layout_id: str, node_ref: str) -> SpaceUnit | None:
        units, _ = self._units(owner=owner, layout_id=layout_id)
        return space.unit_for_ref(units, node_ref)

    # ------------------------------------------------------------ 进度

    def list_progress(
        self, *, owner: str, due_only: bool = False, limit: int = 200, offset: int = 0
    ) -> ProgressListResponse:
        records = self.store.list_progress(owner=owner, limit=PROGRESS_PAGE_LIMIT)
        now = _now()
        if due_only:
            records = [r for r in records if scheduler.is_due(r.next_review_at, now)]
        window = records[offset : offset + limit]
        return ProgressListResponse(
            items=[self._progress_dto(r) for r in window],
            total=len(records),
            due_only=due_only,
        )

    def get_progress(self, *, owner: str, node_ref: str) -> ProgressDTO:
        record = self.store.get_progress(node_ref, owner=owner)
        if record is None:
            # 没学过不是错误：返回一条零值快照，前端不必写空态分支。
            return self._progress_dto(
                ProgressRecord(owner=owner, node_ref=node_ref)
            )
        return self._progress_dto(record)

    def _stats(
        self, refs: list[str], records: list[ProgressRecord], units: list[SpaceUnit]
    ) -> LearningStatsDTO:
        by_ref = {r.node_ref: r for r in records if r.node_ref in set(refs)}
        now = _now()
        total = len(refs)
        mastered = sum(1 for r in by_ref.values() if r.learning_status == "mastered")
        learning = sum(1 for r in by_ref.values() if r.learning_status == "learning")
        not_started = max(0, total - mastered - learning)
        due_today = sum(
            1
            for r in by_ref.values()
            if r.next_review_at
            and scheduler.days_until(r.next_review_at, now) <= 0
        )
        overdue = sum(
            1
            for r in by_ref.values()
            if r.next_review_at and scheduler.days_until(r.next_review_at, now) < -1
        )
        scores = [r.mastery_score for r in by_ref.values()]
        confs = [r.confidence_level for r in by_ref.values()]
        return LearningStatsDTO(
            total_nodes=total,
            not_started=not_started,
            learning=learning,
            mastered=mastered,
            due_today=due_today,
            overdue=overdue,
            average_mastery=round(sum(scores) / len(scores), 4) if scores else 0.0,
            average_confidence=round(sum(confs) / len(confs), 4) if confs else 0.0,
            total_attempts=sum(r.attempt_count for r in by_ref.values()),
            total_duration_ms=sum(r.learning_duration_ms for r in by_ref.values()),
        )

    def dashboard(self, *, owner: str, layout_id: str) -> DashboardResponse:
        units, _ = self._units(owner=owner, layout_id=layout_id)
        refs = space.learnable_refs(units)
        records = self.store.list_progress(owner=owner, limit=PROGRESS_PAGE_LIMIT)
        scoped = [r for r in records if r.node_ref in set(refs)]
        now = _now()

        weak = sorted(
            (r for r in scoped if r.mastery_score < WEAK_THRESHOLD),
            key=lambda r: (r.mastery_score, r.node_ref),
        )[:8]
        due = sorted(
            (r for r in scoped if scheduler.is_due(r.next_review_at, now)),
            key=lambda r: (-self._priority_of(r, now), r.node_ref),
        )[:8]
        recent = sorted(
            (r for r in scoped if r.learning_status == "mastered"),
            key=lambda r: r.updated_at,
            reverse=True,
        )[:8]
        return DashboardResponse(
            stats=self._stats(refs, records, units),
            weak_nodes=[self._progress_dto(r) for r in weak],
            due_nodes=[self._progress_dto(r) for r in due],
            recent_mastered=[self._progress_dto(r) for r in recent],
        )

    @staticmethod
    def _priority_of(record: ProgressRecord, now: datetime) -> float:
        overdue = 0.0
        if record.next_review_at:
            overdue = max(0.0, -scheduler.days_until(record.next_review_at, now))
        risk = scheduler.risk_of(
            record.mastery_score, overdue, record.incorrect_count, record.attempt_count
        )
        return scheduler.compute_priority(
            record.mastery_score, overdue, record.importance, risk
        )

    # ------------------------------------------------------------ 记忆线索

    def get_cue(self, *, owner: str, node_ref: str) -> CueDTO | None:
        record = self.store.get_cue(node_ref, owner=owner)
        return self._cue_dto(record) if record is not None else None

    async def generate_cue(
        self, *, owner: str, node_ref: str, regenerate: bool = False, hint: str = ""
    ) -> GenerateCueResponse:
        existing = self.store.get_cue(node_ref, owner=owner)
        if existing is not None and not regenerate and existing.story:
            # 已有内容且未要求重生成 → 不花 LLM 配额。
            return GenerateCueResponse(
                cue=self._cue_dto(existing), generated=False, ai_participated=False
            )

        meta = await self._node_meta(owner=owner, node_ref=node_ref)
        anchor_hint = meta.get("anchor", "")
        user_prompt = prompts.cue_user_prompt(
            node_label=meta.get("label", node_ref),
            node_definition=meta.get("definition", ""),
            node_category=meta.get("category", ""),
            difficulty=meta.get("difficulty", ""),
            anchor_hint=anchor_hint,
            user_hint=hint,
        )

        content: Any = None
        fallback = ""
        provider = ""
        model = ""
        if self.ai is None:
            fallback = "ai_service_unavailable"
        else:
            result = await self.ai.generate(
                schema=prompts.CueContent,
                user_prompt=user_prompt,
                system_prompt=prompts.CUE_SYSTEM,
                metadata={"stage": "learning_cue", "prompt_version": PROMPT_VERSION},
            )
            provider = self.ai.provider_name
            model = self.ai.model_name
            if result.success and result.content is not None:
                content = result.content
            else:
                fallback = result.error_code or "ai_generation_failed"

        ai_participated = content is not None
        if content is None:
            content = prompts.local_cue(
                node_label=meta.get("label", node_ref), anchor_hint=anchor_hint
            )

        record = CueRecord(
            owner=owner,
            node_ref=node_ref,
            cue_id=cue_id_for(owner, node_ref),
            spatial_anchor=content.spatial_anchor,
            visual_metaphor=content.visual_metaphor,
            story=content.story,
            mnemonic=content.mnemonic,
            items=list(content.items),
            revision=(existing.revision + 1) if existing else 1,
            source="ai",
            confirmed=False,
            provider=provider if ai_participated else "",
            model=model if ai_participated else "",
        )
        saved = self.store.save_cue(record)
        return GenerateCueResponse(
            cue=self._cue_dto(saved),
            generated=True,
            ai_participated=ai_participated,
            fallback_reason=fallback,
        )

    def update_cue(
        self,
        *,
        owner: str,
        node_ref: str,
        fields: dict[str, Any],
    ) -> CueDTO:
        existing = self.store.get_cue(node_ref, owner=owner)
        if existing is None:
            raise LearningNotFoundError(
                f"memory cue for {node_ref} not found",
                details={"nodeRef": node_ref},
            )
        updated = CueRecord(
            owner=existing.owner,
            node_ref=existing.node_ref,
            cue_id=existing.cue_id,
            spatial_anchor=fields.get("spatial_anchor", existing.spatial_anchor),
            visual_metaphor=fields.get("visual_metaphor", existing.visual_metaphor),
            story=fields.get("story", existing.story),
            mnemonic=fields.get("mnemonic", existing.mnemonic),
            items=fields.get("items", existing.items),
            revision=existing.revision + 1,
            # 用户改过就是 user 来源：之后 AI 再生成不会静默覆盖（除非显式 regenerate）。
            source="user",
            confirmed=fields.get("confirmed", existing.confirmed),
            provider=existing.provider,
            model=existing.model,
        )
        return self._cue_dto(self.store.save_cue(updated))

    async def _node_meta(
        self, *, owner: str, node_ref: str, layout_id: str | None = None
    ) -> dict[str, str]:
        """节点元数据 + 空间锚点。`layout_id` 缺省时扫描 owner 最近的布局。"""
        if layout_id is None:
            runs = self.layouts.list_for_owner(owner=owner, limit=5)
            layout_id = runs[0].slug if runs else ""
        if not layout_id:
            return {"label": node_ref, "anchor": ""}
        try:
            units, index = self._units(owner=owner, layout_id=layout_id)
        except Exception:  # noqa: BLE001 - 元数据缺失不应阻塞生成
            return {"label": node_ref, "anchor": ""}
        unit = space.unit_for_ref(units, node_ref)
        meta = dict(index.get(node_ref, {}))
        meta.setdefault("label", node_ref)
        meta["anchor"] = space.anchor_label(unit) if unit else ""
        meta["layoutId"] = layout_id
        return meta

    # ------------------------------------------------------------ 题目

    def list_questions(
        self, *, owner: str, node_ref: str, include_answer: bool = False
    ) -> QuestionListResponse:
        records = self.store.list_questions(node_ref, owner=owner)
        return QuestionListResponse(
            node_ref=node_ref,
            items=[
                self._question_dto(r, include_answer=include_answer) for r in records
            ],
            total=len(records),
        )

    async def generate_questions(
        self,
        *,
        owner: str,
        node_ref: str,
        question_types: list[str] | None = None,
        per_type: int = 1,
        regenerate: bool = False,
        difficulty: int | None = None,
        layout_id: str | None = None,
    ) -> GenerateQuestionsResponse:
        existing = self.store.list_questions(node_ref, owner=owner)
        if existing and not regenerate:
            return GenerateQuestionsResponse(
                node_ref=node_ref,
                items=[self._question_dto(r, include_answer=False) for r in existing],
                generated=0,
                ai_participated=False,
            )

        meta = await self._node_meta(owner=owner, node_ref=node_ref, layout_id=layout_id)
        types = prompts.normalise_question_types(question_types, meta.get("category", ""))
        target_difficulty = difficulty or 3

        user_prompt = prompts.question_user_prompt(
            node_label=meta.get("label", node_ref),
            node_definition=meta.get("definition", ""),
            node_category=meta.get("category", ""),
            difficulty=target_difficulty,
            question_types=types,
            per_type=per_type,
        )

        drafts: list[prompts.QuestionDraft] = []
        fallback = ""
        if self.ai is None:
            fallback = "ai_service_unavailable"
        else:
            result = await self.ai.generate(
                schema=prompts.QuestionBatch,
                user_prompt=user_prompt,
                system_prompt=prompts.QUESTION_SYSTEM,
                metadata={
                    "stage": "learning_questions",
                    "prompt_version": PROMPT_VERSION,
                },
            )
            if result.success and result.content is not None:
                drafts = list(result.content.items)
                if not drafts:
                    # 模型返回了合法结构但一道题都没有 —— 对上层等价于生成失败，
                    # 必须留下原因，否则前端会看到「成功」却只拿到兜底题。
                    fallback = "ai_empty_result"
            else:
                fallback = result.error_code or "ai_generation_failed"

        ai_participated = bool(drafts)
        if not drafts:
            drafts = prompts.local_questions(
                node_label=meta.get("label", node_ref),
                node_definition=meta.get("definition", ""),
                question_types=types,
                per_type=per_type,
                difficulty=target_difficulty,
            )

        records = self._to_question_records(owner, node_ref, drafts, types, per_type)
        if regenerate:
            # 逐条覆盖写（`save_questions` 幂等 upsert），ID 由语义派生，不会重复。
            saved = self.store.save_questions(records)
        else:
            saved = self.store.save_questions(records)
        return GenerateQuestionsResponse(
            node_ref=node_ref,
            items=[self._question_dto(r, include_answer=False) for r in saved],
            generated=len(saved),
            ai_participated=ai_participated,
            fallback_reason=fallback,
        )

    def _to_question_records(
        self,
        owner: str,
        node_ref: str,
        drafts: list[prompts.QuestionDraft],
        wanted_types: list[str],
        per_type: int,
    ) -> list[QuestionRecord]:
        """把 LLM/兜底的原始题转成可落库记录。

        **题型与 seq 由这里决定，不信 LLM 给的顺序**：模型经常漏题或多给，直接用
        它的序号会和 `uq_recall_question_scope` 撞。这里按 `wanted_types × per_type`
        重新分配，多余的丢弃、不足的用本地模板补齐。
        """
        buckets: dict[str, list[prompts.QuestionDraft]] = {t: [] for t in wanted_types}
        for draft in drafts:
            if draft.question_type in buckets and len(buckets[draft.question_type]) < per_type:
                buckets[draft.question_type].append(draft)

        records: list[QuestionRecord] = []
        for qtype in wanted_types:
            for seq in range(1, per_type + 1):
                bucket = buckets[qtype]
                draft = bucket[seq - 1] if seq - 1 < len(bucket) else None
                if draft is None:
                    filled = prompts.local_questions(
                        node_label=node_ref,
                        node_definition="",
                        question_types=[qtype],
                        per_type=1,
                        difficulty=3,
                    )[0]
                    draft = filled
                records.append(self._record_of(owner, node_ref, qtype, seq, draft))
        return records

    @staticmethod
    def _record_of(
        owner: str,
        node_ref: str,
        qtype: str,
        seq: int,
        draft: prompts.QuestionDraft,
    ) -> QuestionRecord:
        dims = rubric.dimensions_for(qtype)
        options: list[dict[str, Any]] = []
        correct: str | None = None
        if qtype == "multiple-choice" and draft.options:
            keys = ["A", "B", "C", "D"]
            options = [
                {"key": keys[i] if i < len(keys) else str(i + 1), "text": text}
                for i, text in enumerate(draft.options[:4])
            ]
            candidate = (draft.correct_option or "A").strip().upper()
            correct = candidate if any(o["key"] == candidate for o in options) else "A"
        return QuestionRecord(
            question_id=question_id_for(owner, node_ref, qtype, seq),
            owner=owner,
            node_ref=node_ref,
            question_type=qtype,
            seq=seq,
            difficulty=max(1, min(5, int(draft.difficulty or 3))),
            prompt=draft.prompt.strip(),
            reference_answer=draft.reference_answer.strip(),
            explanation=draft.explanation.strip(),
            rubric=[
                {
                    "key": d.key,
                    "label": d.label,
                    "weight": d.weight,
                    "must_hit": d.must_hit,
                    "hint": d.hint,
                }
                for d in dims
            ],
            key_points=[p.strip() for p in draft.key_points if p.strip()],
            options=options,
            correct_option=correct,
            source="ai",
            prompt_version=PROMPT_VERSION,
        )

    # ------------------------------------------------------------ 答题

    async def submit_attempt(
        self,
        *,
        owner: str,
        attempt_id: str,
        node_ref: str,
        question_id: str,
        answer: str,
        duration_ms: int = 0,
        confidence: float | None = None,
        layout_id: str | None = None,
    ) -> AttemptResultDTO:
        """提交答案：评分 → 更新进度 → 重排复习 → 落库。

        **幂等顺序**：先查 `attempt_id` 是否已存在，存在就直接返回首次结果，
        不再调 LLM、不再改掌握度。这是「重复点击提交不会把掌握度刷高」的保证。
        """
        replay = self.store.find_attempt(attempt_id, owner=owner)
        if replay is not None:
            return await self._replay(replay, owner=owner)

        question = self.store.get_question(question_id, owner=owner)
        if question.node_ref != node_ref:
            raise LearningValidationError(
                f"question {question_id} does not belong to node {node_ref}",
                issues=[f"questionId={question_id} nodeRef={question.node_ref}"],
            )
        if not answer.strip() and question.question_type == "multiple-choice":
            raise LearningValidationError(
                "multiple-choice requires a selected option",
                issues=["answer is empty"],
            )

        before = self.store.get_progress(node_ref, owner=owner) or ProgressRecord(
            owner=owner, node_ref=node_ref
        )

        evaluation = await self._evaluate(question, answer)
        score = evaluation.score
        passed = rubric.is_pass(score)

        now = _now()
        overdue_days = 0.0
        if before.next_review_at:
            overdue_days = max(0.0, -scheduler.days_until(before.next_review_at, now))

        scores = self._recent_scores(owner=owner, node_ref=node_ref) + [score]
        mastery: MasteryResult = self._compute_mastery(
            scores=scores,
            previous_score=before.mastery_score,
            passed=passed,
            before=before,
            overdue_days=overdue_days,
            now=now,
        )
        plan = scheduler.plan_review(
            ReviewInput(
                mastery_score=mastery.score,
                last_score=score,
                correct_streak=(before.correct_streak + 1) if passed else 0,
                incorrect_count=before.incorrect_count + (0 if passed else 1),
                review_count=before.review_count,
                ease=before.ease,
                interval_days=before.interval_days,
                importance=before.importance,
                last_reviewed_at=before.last_reviewed_at,
                now=now,
            )
        )

        after = ProgressRecord(
            owner=owner,
            node_ref=node_ref,
            learning_status=mastery.status,
            mastery_score=mastery.score,
            mastery_level=_mastery_level(mastery.score),
            confidence_level=(
                confidence if confidence is not None else mastery.confidence
            ),
            attempt_count=before.attempt_count + 1,
            correct_count=before.correct_count + (1 if passed else 0),
            incorrect_count=before.incorrect_count + (0 if passed else 1),
            correct_streak=(before.correct_streak + 1) if passed else 0,
            review_count=before.review_count + 1,
            on_time_reviews=before.on_time_reviews + (1 if overdue_days <= 1 else 0),
            # 时长只累加，**不参与掌握度**（§七 第 1 条）。
            learning_duration_ms=before.learning_duration_ms + max(0, duration_ms),
            importance=before.importance,
            interval_days=plan.interval_days,
            ease=plan.ease,
            last_reviewed_at=_iso(now),
            next_review_at=plan.next_review_at,
            mastery_reasons=list(mastery.reasons),
            review_reasons=list(plan.reasons),
            mastery_algorithm=MASTERY_ALGORITHM_VERSION,
            scheduler_version=SCHEDULER_VERSION,
        )
        saved_progress = self.store.save_progress(after)

        attempt = self.store.create_attempt(
            AttemptRecord(
                slug=attempt_slug_for(attempt_id),
                attempt_id=attempt_id,
                owner=owner,
                node_ref=node_ref,
                question_id=question_id,
                answer=answer,
                grading_status="graded",
                score=score,
                evaluation=evaluation.to_dict(),
                mastery_before=before.mastery_score,
                mastery_after=saved_progress.mastery_score,
                status_before=before.learning_status,
                status_after=saved_progress.learning_status,
                review_snapshot={
                    "intervalDays": plan.interval_days,
                    "nextReviewAt": plan.next_review_at,
                    "ease": plan.ease,
                    "priority": plan.priority,
                    "risk": plan.risk,
                    "reasons": list(plan.reasons),
                },
                duration_ms=max(0, duration_ms),
            )
        )

        return AttemptResultDTO(
            attempt_slug=attempt.slug,
            attempt_id=attempt.attempt_id,
            node_ref=node_ref,
            question_id=question_id,
            grading_status=attempt.grading_status,  # type: ignore[arg-type]
            score=score,
            passed=passed,
            verdicts=self._verdict_dtos(evaluation, question),
            must_hit_missed=list(evaluation.must_hit_missed),
            capped=evaluation.capped,
            feedback=evaluation.feedback,
            follow_up=list(evaluation.follow_up),
            reference_answer=question.reference_answer,
            explanation=question.explanation,
            mastery_before=round(before.mastery_score, 4),
            mastery_after=round(saved_progress.mastery_score, 4),
            status_before=before.learning_status,
            status_after=saved_progress.learning_status,
            progress=self._progress_dto(saved_progress),
            review=self._review_dto(plan),
            replayed=False,
        )

    async def _replay(self, attempt: AttemptRecord, *, owner: str) -> AttemptResultDTO:
        """幂等重放：用已落库的评分与当前进度组装响应，不再调 LLM。"""
        progress = self.store.get_progress(attempt.node_ref, owner=owner)
        if progress is None:
            progress = ProgressRecord(owner=owner, node_ref=attempt.node_ref)
        try:
            question = self.store.get_question(attempt.question_id, owner=owner)
            reference, explanation = question.reference_answer, question.explanation
        except LearningNotFoundError:
            reference, explanation = "", ""

        evaluation = attempt.evaluation or {}
        snapshot = attempt.review_snapshot or {}
        verdicts = [
            DimensionResultDTO(
                key=str(v.get("key", "")),
                label=str(v.get("key", "")),
                verdict=str(v.get("verdict", "missed")),  # type: ignore[arg-type]
                evidence=str(v.get("evidence", "")),
            )
            for v in evaluation.get("verdicts", [])
        ]
        return AttemptResultDTO(
            attempt_slug=attempt.slug,
            attempt_id=attempt.attempt_id,
            node_ref=attempt.node_ref,
            question_id=attempt.question_id,
            grading_status=attempt.grading_status,  # type: ignore[arg-type]
            score=attempt.score,
            passed=rubric.is_pass(attempt.score),
            verdicts=verdicts,
            must_hit_missed=[
                str(x) for x in evaluation.get("mustHitMissed", []) or []
            ],
            capped=bool(evaluation.get("capped", False)),
            feedback=str(evaluation.get("feedback", "")),
            follow_up=[str(x) for x in evaluation.get("followUp", []) or []],
            reference_answer=reference,
            explanation=explanation,
            mastery_before=attempt.mastery_before,
            mastery_after=attempt.mastery_after,
            status_before=attempt.status_before,
            status_after=attempt.status_after,
            progress=self._progress_dto(progress),
            review=ReviewPlanDTO(
                interval_days=int(snapshot.get("intervalDays", progress.interval_days) or 0),
                next_review_at=str(
                    snapshot.get("nextReviewAt", progress.next_review_at or "")
                ),
                ease=float(snapshot.get("ease", progress.ease) or 0.0),
                priority=float(snapshot.get("priority", 0.0) or 0.0),
                risk=str(snapshot.get("risk", "unknown")),
                reasons=[str(x) for x in snapshot.get("reasons", []) or []],
                scheduler_version=progress.scheduler_version,
            ),
            replayed=True,
        )

    @staticmethod
    def _verdict_dtos(
        evaluation: Any, question: QuestionRecord
    ) -> list[DimensionResultDTO]:
        labels = {d["key"]: d for d in question.rubric}
        out: list[DimensionResultDTO] = []
        for verdict in evaluation.verdicts:
            dim = labels.get(verdict.key, {})
            out.append(
                DimensionResultDTO(
                    key=verdict.key,
                    label=str(dim.get("label", verdict.key)),
                    verdict=verdict.verdict,
                    evidence=verdict.evidence,
                    weight=float(dim.get("weight", 0.0) or 0.0),
                    must_hit=bool(dim.get("must_hit", False)),
                )
            )
        return out

    def _recent_scores(self, *, owner: str, node_ref: str) -> list[float]:
        """取最近若干次得分作为掌握度证据。`list_attempts` 已按时间倒序。"""
        rows = self.store.list_attempts(owner=owner, node_ref=node_ref, limit=8)
        ordered = [r.score for r in reversed(rows) if r.grading_status == "graded"]
        return ordered

    @staticmethod
    def _compute_mastery(
        *,
        scores: list[float],
        previous_score: float,
        passed: bool,
        before: ProgressRecord,
        overdue_days: float,
        now: datetime,
    ) -> MasteryResult:
        from app.learning.mastery import MasteryInput, compute_mastery

        return compute_mastery(
            MasteryInput(
                attempt_scores=scores,
                previous_score=previous_score,
                correct_streak=(before.correct_streak + 1) if passed else 0,
                review_count=before.review_count + 1,
                on_time_reviews=before.on_time_reviews
                + (1 if overdue_days <= 1 else 0),
                overdue_days=overdue_days,
                importance=before.importance,
                now=now,
            )
        )

    async def _evaluate(self, question: QuestionRecord, answer: str) -> Any:
        """评分：客观题程序判、其余走 rubric；LLM 失败用词面兜底。"""
        dimensions = [dict(d) for d in question.rubric] or [
            {
                "key": d.key,
                "label": d.label,
                "weight": d.weight,
                "must_hit": d.must_hit,
                "hint": d.hint,
            }
            for d in rubric.dimensions_for(question.question_type)
        ]

        if question.question_type == "multiple-choice":
            passed = rubric.auto_grade_choice(answer, question.correct_option)
            dims = [
                DimensionVerdict(
                    key=dimensions[0]["key"],
                    verdict="met" if passed else "missed",
                    evidence=(answer or "").strip()[:40],
                )
            ]
            return rubric.evaluate(
                question.question_type,
                dims,
                feedback="选择正确。" if passed else f"正确选项是 {question.correct_option}。",
            )

        verdicts: list[DimensionVerdict] = []
        feedback = ""
        follow_up: list[str] = []
        fallback = ""

        if self.ai is None:
            fallback = "ai_service_unavailable"
        else:
            result = await self.ai.generate(
                schema=prompts.GradingResult,
                user_prompt=prompts.grading_user_prompt(
                    question_prompt=question.prompt,
                    reference_answer=question.reference_answer,
                    key_points=question.key_points,
                    dimensions=dimensions,
                    answer=answer,
                ),
                system_prompt=prompts.GRADING_SYSTEM,
                metadata={
                    "stage": "learning_grading",
                    "prompt_version": PROMPT_VERSION,
                },
            )
            if result.success and result.content is not None:
                payload = result.content
                valid = {d["key"] for d in dimensions}
                verdicts = [
                    DimensionVerdict(
                        key=v.key, verdict=v.verdict, evidence=v.evidence  # type: ignore[arg-type]
                    )
                    for v in payload.verdicts
                    if v.key in valid and v.verdict in ("met", "partial", "missed")
                ]
                feedback = payload.feedback
                follow_up = list(payload.follow_up)
            else:
                fallback = result.error_code or "ai_grading_failed"

        if not verdicts:
            local = prompts.local_grading(
                dimensions=dimensions, answer=answer, key_points=question.key_points
            )
            verdicts = [
                DimensionVerdict(key=v.key, verdict=v.verdict, evidence=v.evidence)  # type: ignore[arg-type]
                for v in local.verdicts
            ]
            feedback = feedback or local.feedback
            follow_up = follow_up or list(local.follow_up)
            logger.info("learning grading fallback: %s", fallback or "no_verdicts")

        return rubric.evaluate(
            question.question_type, verdicts, feedback=feedback, follow_up=follow_up
        )

    def list_attempts(
        self, *, owner: str, node_ref: str | None = None, limit: int = 50
    ) -> AttemptListResponse:
        rows = self.store.list_attempts(owner=owner, node_ref=node_ref, limit=limit)
        return AttemptListResponse(
            items=[
                AttemptSummaryDTO(
                    attempt_slug=r.slug,
                    attempt_id=r.attempt_id,
                    node_ref=r.node_ref,
                    question_id=r.question_id,
                    grading_status=r.grading_status,
                    score=r.score,
                    mastery_before=r.mastery_before,
                    mastery_after=r.mastery_after,
                    duration_ms=r.duration_ms,
                    created_at=r.created_at,
                )
                for r in rows
            ],
            total=len(rows),
        )

    # ------------------------------------------------------------ 复习队列

    def review_queue(
        self, *, owner: str, layout_id: str | None = None, limit: int = 20
    ) -> ReviewQueueResponse:
        records = self.store.list_progress(owner=owner, limit=PROGRESS_PAGE_LIMIT)
        now = _now()
        if layout_id:
            try:
                units, _ = self._units(owner=owner, layout_id=layout_id)
                scoped = set(space.learnable_refs(units))
                records = [r for r in records if r.node_ref in scoped]
            except Exception:  # noqa: BLE001 - 布局不可用就退化为全量队列
                logger.info("learning: layout %s unavailable for queue scope", layout_id)

        ranked: list[ReviewQueueItemDTO] = []
        for record in records:
            due = scheduler.is_due(record.next_review_at, now)
            if not due and record.learning_status != "mastered":
                due = record.mastery_score < WEAK_THRESHOLD
            if not due:
                continue
            overdue = 0.0
            if record.next_review_at:
                overdue = max(0.0, -scheduler.days_until(record.next_review_at, now))
            risk = scheduler.risk_of(
                record.mastery_score,
                overdue,
                record.incorrect_count,
                record.attempt_count,
            )
            priority = scheduler.compute_priority(
                record.mastery_score, overdue, record.importance, risk
            )
            ranked.append(
                ReviewQueueItemDTO(
                    node_ref=record.node_ref,
                    priority=priority,
                    risk=risk,
                    days_until=scheduler.days_until(record.next_review_at, now),
                    next_review_at=record.next_review_at,
                    mastery_score=round(record.mastery_score, 4),
                    importance=record.importance,
                    learning_status=record.learning_status,  # type: ignore[arg-type]
                    reasons=self._queue_reasons(record, overdue=overdue, now=now),
                )
            )
        ranked.sort(key=lambda item: (-item.priority, item.node_ref))
        return ReviewQueueResponse(
            items=ranked[:limit], total=len(ranked), generated_at=_iso(now)
        )

    def _queue_reasons(
        self, record: ProgressRecord, *, overdue: float, now: datetime
    ) -> list[str]:
        """队列项必须能解释自己为什么排在这里。

        优先复用上次排程落库的理由；如果这条记录还没排过程（例如刚导入或
        由别的模块写入），就按当前状态现算一份 —— 队列不能出现「无理由」的条目。
        """
        if record.review_reasons:
            return list(record.review_reasons)
        plan = scheduler.plan_review(
            scheduler.ReviewInput(
                mastery_score=record.mastery_score,
                last_score=record.mastery_score,
                correct_streak=record.correct_streak,
                incorrect_count=record.incorrect_count,
                review_count=record.review_count,
                ease=record.ease,
                interval_days=record.interval_days,
                importance=record.importance,
                last_reviewed_at=record.last_reviewed_at,
                now=now,
            )
        )
        reasons = list(plan.reasons)
        if overdue > 0:
            reasons.insert(0, f"已逾期 {int(overdue)} 天，需要优先复习。")
        return reasons


def _mastery_level(score: float) -> int:
    """0–5 五档。阈值与 `mastery.mastery_level` 保持一致。"""
    if score >= 0.95:
        return 5
    if score >= MASTERED_THRESHOLD:
        return 4
    if score >= 0.65:
        return 3
    if score >= 0.45:
        return 2
    if score > 0:
        return 1
    return 0


__all__ = ["LearningService", "LEARNING_SCHEMA_VERSION"]
