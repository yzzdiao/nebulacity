"""世界规划编排器（§4.1 九步）。**这里只编排，不放业务规则。**

九步逐条对应任务书：

1. `_load_graph_version` —— 读图谱版本（只读 `graph_versions`，绝不读 `graph_drafts`）
2. `build_context` —— 建 Planning Context（结构摘要，不是全量正文）
3. `_runtime_cluster` → `plan_clusters` —— 聚类
4. `_runtime_district` → `plan_districts` —— 城区
5. `_runtime_building` → `plan_buildings` —— 建筑
6. `plan_spatial_relations` —— 空间语义关系（无 AI）
7. `validate_plan` —— 规划校验（**强制**，`valid=false` 不许确认）
8. `store.save_content` —— 落草稿，状态 `pending_review`
9. 返回 `PlanningDraftDetail`

**业务规则不在本模块**：聚类在 `clustering.py`，划区在 `districts.py`，切楼在
`buildings.py`，关系查表在 `spatial.py`，判据在 `validator.py`。本模块只做
「按顺序调它们、把失败翻译成状态、把 traces 攒起来」。

**失败处理的两条铁律**

- **结构性错误立即失败、不重试**：图谱不存在 / 版本不存在 / 快照为空 / schema 不符。
  重试多少次结果都一样，只是白花钱白等。这条规则的落地是
  `PlanningAIOutputError.retryable=False`。
- **AI 不可用则降级到纯规则，不整体失败**：三次外呼全失败后，编排器不再追问模型，
  改用 `plan_clusters_rule` 等规则路径跑完，`ai_participated=False` 且
  `fallback_reason` 写明原因。理由：连不上模型的用户仍该看到一座按规则生成的城，
  而不是错误页；若他点确认，metadata 会诚实说明「这不是 AI 规划的」。
  重试本身在 `AIService` 内部（rate-limit / timeout 有限次），编排器不叠加。

**为什么 `traces` 由 `generate` 持有、传给每个阶段**

阶段失败时异常会带走栈。若 traces 是局部变量，失败草稿的 `metadata.stages` 就是
空列表，事后无法判断哪一阶段失败、花了多少 token。由 `generate` 持有，失败时也能
写进 `mark_failed`。这一条照抄 M4.2 `PlanService._call` 的教训。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app.ai.services.ai_service import AIService
from app.world.builder import object_index_of, world_id_for
from app.world.schemas import (
    ASSET_MANIFEST_VERSION,
    BLUEPRINT_SCHEMA_VERSION,
    GENERATION_CONFIG_VERSION,
    WorldGenerationConfig,
)
from app.world.service import GraphVersionSource
from app.world.store import WorldStore
from app.world_planning.assembler import assemble_from_plan
from app.world_planning.buildings import plan_buildings
from app.world_planning.clustering import plan_clusters
from app.world_planning.context import PlanningContext, build_context
from app.world_planning.districts import plan_districts
from app.world_planning.exceptions import (
    PlanningCoverageError,
    PlanningError,
    PlanningGraphEmptyError,
    PlanningGraphVersionNotFoundError,
    PlanningGraphVersionUnavailableError,
    PlanningNotFoundError,
    PlanningRevisionConflictError,
    PlanningStateError,
    PlanningValidationError,
)
from app.world_planning.prompts import (
    BUILDING_SYSTEM,
    CLUSTER_SYSTEM,
    DISTRICT_SYSTEM,
    PROMPT_VERSION_LABEL,
    STAGE_BUILDING,
    STAGE_CLUSTER,
    STAGE_DISTRICT,
    STAGE_MAX_TOKENS,
    build_building_prompt,
    build_cluster_prompt,
    build_district_prompt,
)
from app.world_planning.schemas import (
    PLANNING_SCHEMA_VERSION,
    BuildingOutput,
    ClusterOutput,
    ConfirmPlanningResponse,
    DistrictOutput,
    GeneratePlanningRequest,
    GeneratePlanningResponse,
    PlanningDraftContent,
    PlanningDraftDetail,
    PlanningDraftStatus,
    PlanningDraftSummary,
    PlanningGenerationMetadata,
    PlanningObjectKind,
    PlanningStageTrace,
    PlanningStatusResponse,
    UpdatePlanningDraftRequest,
    UserPlanningPreferences,
    ValidationReport,
)
from app.world_planning.spatial import RelationResult, plan_spatial_relations
from app.world_planning.store import (
    PlanningDraftRecord,
    PlanningStore,
    PlanningVersion,
    dedupe_key_for,
)
from app.world_planning.validator import validate_plan

logger = logging.getLogger(__name__)

#: 三阶段 AI 阶段的固定标识。顺序即执行顺序。
_AI_STAGES = (STAGE_CLUSTER, STAGE_DISTRICT, STAGE_BUILDING)


@dataclass(slots=True)
class _StageTraces:
    """阶段轨迹收集器。由 `generate` 持有并传给每个阶段（理由见模块 docstring）。"""

    rows: list[PlanningStageTrace] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    retry_count: int = 0

    def append(self, trace: PlanningStageTrace) -> PlanningStageTrace:
        self.rows.append(trace)
        if trace.input_tokens:
            self.input_tokens += trace.input_tokens
        if trace.output_tokens:
            self.output_tokens += trace.output_tokens
        self.retry_count += trace.retry_count
        return trace

    def touch(self, stage: str, *, accepted: int, repaired: int) -> None:
        """把「这一阶段产出了几条、修了几条」记回该阶段的轨迹。找不到当无事发生。"""
        for row in reversed(self.rows):
            if row.stage == stage:
                row.accepted = accepted
                row.repaired = repaired
                return


def _summary(record: PlanningDraftRecord) -> PlanningDraftSummary:
    content = record.content
    counts = content.object_counts() if content is not None else {}
    return PlanningDraftSummary(
        draft_id=record.draft_id,
        owner=record.owner,
        graph_id=record.graph_id,
        graph_version=record.graph_version,
        world_id=record.world_id,
        status=record.status,
        revision=record.revision,
        schema_version=PLANNING_SCHEMA_VERSION,
        prompt_version=record.metadata.prompt_version or PROMPT_VERSION_LABEL,
        valid=bool(record.validation.valid) if record.validation is not None else False,
        coverage=float(record.validation.coverage) if record.validation is not None else 0.0,
        ai_participated=bool(record.metadata.ai_participated),
        node_count=int(record.metadata.node_count),
        district_count=int(counts.get("districts", 0)),
        building_count=int(counts.get("buildings", 0)),
        committed_blueprint_version=record.committed_blueprint_version,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def detail_of(record: PlanningDraftRecord) -> PlanningDraftDetail:
    """草稿详情。`content` / `validation` 缺失（`generating` / `failed`）时给空壳，
    而不是抛错 —— 前端要能显示「正在生成」这个状态本身。"""
    return PlanningDraftDetail(
        draft_id=record.draft_id,
        owner=record.owner,
        graph_id=record.graph_id,
        graph_version=record.graph_version,
        world_id=record.world_id,
        status=record.status,
        revision=record.revision,
        schema_version=PLANNING_SCHEMA_VERSION,
        content=record.content or PlanningDraftContent(),
        validation=record.validation or ValidationReport(valid=False),
        metadata=record.metadata,
        changes={},
        committed_blueprint_version=record.committed_blueprint_version,
        error_code=record.error_code,
        error_message=record.error_message,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


class PlanningService:
    """世界规划编排。**所有方法强制 `owner`。**"""

    def __init__(
        self,
        store: PlanningStore,
        *,
        graph_store: GraphVersionSource,
        world_store: WorldStore,
        ai_service: AIService | None = None,
    ) -> None:
        self.store = store
        self.graph_store = graph_store
        self.world_store = world_store
        self.ai = ai_service

    # ============================================================ 九步生成

    async def generate(
        self, *, owner: str, request: GeneratePlanningRequest
    ) -> GeneratePlanningResponse:
        config = request.generation_config
        preferences = request.preferences
        traces = _StageTraces()
        started = time.perf_counter()

        # ① 读图谱版本（只读 graph_versions）
        version = self._load_graph_version(
            owner=owner, graph_id=request.graph_id, graph_version=request.graph_version
        )
        # ② 建 Planning Context
        context = build_context(
            version.snapshot,
            graph_id=request.graph_id,
            graph_version=version.version_no,
            owner=owner,
            excluded_node_refs=(
                list(preferences.excluded_node_refs) if preferences is not None else None
            ),
        )
        if not context.baseline_refs:
            raise PlanningGraphEmptyError(
                f"graph {request.graph_id} v{version.version_no} has no plannable node"
            )

        # ④ 落草稿行（generating）。同一 owner/图/版本/配置复用同一 slug 与 dedupe_key。
        world_id = request.world_id or world_id_for(
            owner=owner, graph_id=request.graph_id, config=config
        )
        record, reused = self.store.ensure_draft(
            owner=owner,
            graph_id=request.graph_id,
            graph_version=version.version_no,
            world_id=world_id,
            config_signature=config.signature,
            dedupe_key=dedupe_key_for(
                owner=owner,
                graph_id=request.graph_id,
                graph_version=version.version_no,
                config_signature=config.signature,
            ),
            idempotency_key=request.baseline_draft_id or None,
            preferences=(
                preferences.model_dump(mode="json") if preferences is not None else {}
            ),
            generation_config=config.model_dump(mode="json"),
        )

        try:
            # ③④⑤⑥ 聚类 → 城区 → 建筑 → 空间关系
            content, relations, fallback = await self._plan_content(
                context=context,
                config=config,
                preferences=preferences,
                use_ai=request.use_ai,
                traces=traces,
            )
            # ⑦ 校验（强制）
            outcome = validate_plan(
                content,
                context,
                relations=relations,
                expected_graph_id=request.graph_id,
                expected_graph_version=version.version_no,
                expected_schema_version=BLUEPRINT_SCHEMA_VERSION,
            )
            metadata = self._build_metadata(
                content=content,
                config=config,
                traces=traces,
                fallback_reason=fallback,
                elapsed_ms=int((time.perf_counter() - started) * 1000),
                warnings=list(context.warnings),
            )
            # ⑧ 落草稿内容
            record = self.store.save_content(
                record.draft_id,
                owner=owner,
                content=content,
                validation=outcome.report,
                metadata=metadata,
                reason="generated",
            )
        except PlanningError as exc:
            # ⑨ 失败也要留下「失败在哪一阶段」的痕迹
            self.store.mark_failed(
                record.draft_id,
                owner=owner,
                error_code=exc.code,
                error_message=exc.message,
                metadata=self._build_metadata(
                    content=PlanningDraftContent(),
                    config=config,
                    traces=traces,
                    fallback_reason=exc.code,
                    elapsed_ms=int((time.perf_counter() - started) * 1000),
                    warnings=list(context.warnings),
                ),
            )
            logger.warning(
                "world planning failed: draft=%s code=%s msg=%s",
                record.draft_id,
                exc.code,
                exc.message[:200],
            )
            raise

        saved = self.store.get(record.draft_id, owner=owner)
        return GeneratePlanningResponse(
            draft=detail_of(saved),
            validation=saved.validation or outcome.report,
            reused_draft=reused,
            reused_objects=0.0,
        )

    # ------------------------------------------------------------ 四阶段

    async def _plan_content(
        self,
        *,
        context: PlanningContext,
        config: WorldGenerationConfig,
        preferences: UserPlanningPreferences | None,
        use_ai: bool,
        traces: _StageTraces,
    ) -> tuple[PlanningDraftContent, RelationResult, str]:
        """跑聚类 → 城区 → 建筑 → 空间关系，返回 `(content, relations, fallbackReason)`。

        `fallbackReason` 非空表示至少一阶段降级到规则路径。
        """
        fallback = ""
        ai_enabled = bool(use_ai and self.ai is not None)
        if not use_ai:
            fallback = "ai_disabled"

        # ③ 聚类
        cluster_suggestions: list[dict[str, Any]] = []
        if ai_enabled:
            payload = await self._ask(
                stage=STAGE_CLUSTER,
                schema=ClusterOutput,
                system_prompt=CLUSTER_SYSTEM,
                user_prompt=build_cluster_prompt(context, preferences=preferences),
                traces=traces,
            )
            if payload is not None:
                cluster_suggestions = [c.model_dump(mode="json") for c in payload.clusters]
            elif not fallback:
                fallback = "provider_unavailable"
        clusters = plan_clusters(
            context, suggestions=cluster_suggestions, preferences=preferences
        )
        traces.touch(
            STAGE_CLUSTER, accepted=len(clusters.clusters), repaired=clusters.repaired
        )
        if not clusters.clusters:
            raise PlanningCoverageError(
                "clustering produced no cluster",
                missing=sorted(context.baseline_refs),
            )
        context.warnings.extend(clusters.notes)

        # ④ 城区
        district_suggestions: list[dict[str, Any]] = []
        if ai_enabled:
            payload = await self._ask(
                stage=STAGE_DISTRICT,
                schema=DistrictOutput,
                system_prompt=DISTRICT_SYSTEM,
                user_prompt=build_district_prompt(
                    context,
                    clusters=clusters.as_prompt_dicts(context),
                    preferences=preferences,
                ),
                traces=traces,
            )
            if payload is not None:
                district_suggestions = [
                    d.model_dump(mode="json") for d in payload.districts
                ]
            elif not fallback:
                fallback = "provider_unavailable"
        districts = plan_districts(
            context,
            clusters.clusters,
            suggestions=district_suggestions,
            preferences=preferences,
            max_districts=config.districts.max_districts,
        )
        traces.touch(
            STAGE_DISTRICT, accepted=len(districts.districts), repaired=districts.repaired
        )
        context.warnings.extend(districts.notes)

        # ⑤ 建筑
        building_suggestions: list[dict[str, Any]] = []
        if ai_enabled:
            payload = await self._ask(
                stage=STAGE_BUILDING,
                schema=BuildingOutput,
                system_prompt=BUILDING_SYSTEM,
                user_prompt=build_building_prompt(
                    context,
                    districts=districts.prompt_dicts(),
                    node_lines_by_district=districts.node_lines(context),
                ),
                traces=traces,
            )
            if payload is not None:
                building_suggestions = [
                    d.model_dump(mode="json") for d in payload.districts
                ]
            elif not fallback:
                fallback = "provider_unavailable"
        buildings = plan_buildings(
            context,
            districts.districts,
            clusters.clusters,
            suggestions=building_suggestions,
            max_buildings_per_district=config.buildings.max_buildings_per_district,
            max_rooms_per_building=config.buildings.max_rooms_per_building,
        )
        traces.touch(
            STAGE_BUILDING, accepted=len(buildings.buildings), repaired=buildings.repaired
        )
        context.warnings.extend(buildings.notes)

        # ⑥ 空间语义关系（无 AI：形态由查表得出，不由模型选）
        relations = plan_spatial_relations(
            context,
            districts.districts,
            buildings,
            propagate_evidence_status=config.propagate_evidence_status,
        )
        context.warnings.extend(relations.notes)

        content = PlanningDraftContent(
            clusters=list(clusters.clusters),
            districts=list(districts.districts),
            buildings=list(buildings.buildings),
            spatial_relations=list(relations.relations),
        )
        return content, relations, fallback

    async def _ask(
        self,
        *,
        stage: str,
        schema: type,
        system_prompt: str,
        user_prompt: str,
        traces: _StageTraces,
    ) -> Any | None:
        """单阶段外呼。**失败返回 `None` 让调用方降级，不抛。**

        与 M4.2 `PlanService._call` 的差别：那里失败立刻 raise（五阶段串联，缺一环
        后面全是幻觉）。这里失败只丢该阶段的「建议」，后面仍能用规则跑完 —— 因为
        M5.2 的产物是**规划**，建议可缺、结构不可缺。
        """
        assert self.ai is not None
        result = await self.ai.generate(
            schema=schema,
            user_prompt=user_prompt,
            system_prompt=system_prompt,
            max_output_tokens=STAGE_MAX_TOKENS.get(stage, 2_000),
            metadata={"stage": stage, "prompt_version": PROMPT_VERSION_LABEL},
        )
        ok = bool(result.success and result.content is not None)
        traces.append(
            PlanningStageTrace(
                stage=stage,
                ok=ok,
                latency_ms=int(result.latency_ms or 0),
                retry_count=int(result.retry_count or 0),
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                prompt_chars=len(user_prompt),
                error_code=result.error_code,
                error_message=(result.error_message or "")[:500] or None,
            )
        )
        if not ok:
            logger.info(
                "planning stage %s degraded: code=%s msg=%s",
                stage,
                result.error_code,
                (result.error_message or "")[:160],
            )
            return None
        return result.content

    # ------------------------------------------------------------ 元数据

    def _build_metadata(
        self,
        *,
        content: PlanningDraftContent,
        config: WorldGenerationConfig,
        traces: _StageTraces,
        fallback_reason: str,
        elapsed_ms: int,
        warnings: list[str],
    ) -> PlanningGenerationMetadata:
        counts = content.object_counts()
        # `ai_participated` 是 §8「不许把 Mock 伪装成真实 AI 生成」的落地字段：
        # 有任何一阶段降级就不能声称 AI 参与了整体规划。
        ai_participated = fallback_reason == "" and any(row.ok for row in traces.rows)
        metadata = PlanningGenerationMetadata(
            prompt_version=PROMPT_VERSION_LABEL,
            planner_version=PLANNING_SCHEMA_VERSION,
            provider=self.ai.provider_name if self.ai is not None else "",
            model=self.ai.model_name if self.ai is not None else "",
            stages=list(traces.rows),
            total_latency_ms=elapsed_ms,
            input_tokens=traces.input_tokens or None,
            output_tokens=traces.output_tokens or None,
            stage_count=len(traces.rows),
            retry_count=traces.retry_count,
            ai_participated=ai_participated,
            fallback_reason=fallback_reason,
            node_count=len(content.planned_node_refs()),
            cluster_count=int(counts.get("clusters", 0)),
            district_count=int(counts.get("districts", 0)),
            building_count=int(counts.get("buildings", 0)),
            room_count=int(counts.get("rooms", 0)),
            relation_count=int(counts.get("spatialRelations", 0)),
            config_signature=config.signature,
        )
        # `warnings` 来自 context（聚类/划区/切楼/关系四处的修复记录）。它不进
        # `PlanningGenerationMetadata` 的固定字段，但也不能丢：附在 fallback_reason
        # 之外单独由调用方拼进日志。这里只保留前若干条以防日志爆炸。
        if warnings:
            logger.info(
                "planning warnings (%d): %s", len(warnings), "; ".join(warnings[:5])
            )
        return metadata

    # ------------------------------------------------------------ 读

    def _load_graph_version(self, *, owner: str, graph_id: str, graph_version: int):
        """只读 `graph_versions`。`graph_version<=0` 取最新一版。"""
        if graph_version > 0:
            try:
                return self.graph_store.get_version(
                    graph_id, graph_version, owner=owner
                )
            except Exception as exc:  # noqa: BLE001 - 上游异常类型各异，统一翻译
                raise PlanningGraphVersionNotFoundError(
                    f"graph {graph_id} has no committed version {graph_version}"
                ) from exc
        versions = self.graph_store.list_versions(graph_id, owner=owner)
        if not versions:
            raise PlanningGraphVersionUnavailableError(
                f"graph {graph_id} has no committed version; commit a graph draft first"
            )
        return max(versions, key=lambda v: v.version_no)

    def list_drafts(
        self, *, owner: str, limit: int = 50, offset: int = 0
    ) -> list[PlanningDraftSummary]:
        return [
            _summary(record)
            for record in self.store.list_for_owner(
                owner=owner, limit=limit, offset=offset
            )
        ]

    def get_draft(self, draft_id: str, *, owner: str) -> PlanningDraftDetail:
        return detail_of(self.store.get(draft_id, owner=owner))

    def versions(self, draft_id: str, *, owner: str) -> list[PlanningVersion]:
        return self.store.versions(draft_id, owner=owner)

    def get_status(self, draft_id: str, *, owner: str) -> PlanningStatusResponse:
        record = self.store.get(draft_id, owner=owner)
        progress = {
            PlanningDraftStatus.GENERATING: 0.1,
            PlanningDraftStatus.PENDING_REVIEW: 0.6,
            PlanningDraftStatus.CONFIRMED: 1.0,
            PlanningDraftStatus.REJECTED: 1.0,
            PlanningDraftStatus.FAILED: 0.0,
        }.get(record.status, 0.0)
        next_actions = {
            PlanningDraftStatus.GENERATING: ["wait"],
            PlanningDraftStatus.PENDING_REVIEW: ["validate", "update", "confirm", "reject"],
            PlanningDraftStatus.FAILED: ["regenerate"],
        }.get(record.status, [])
        return PlanningStatusResponse(
            draft_id=record.draft_id,
            status=record.status,
            revision=record.revision,
            valid=bool(record.validation.valid) if record.validation is not None else False,
            coverage=(
                float(record.validation.coverage) if record.validation is not None else 0.0
            ),
            progress=progress,
            next_actions=next_actions,
        )

    # ------------------------------------------------------------ 改

    def update(
        self, draft_id: str, *, owner: str, request: UpdatePlanningDraftRequest
    ) -> PlanningDraftDetail:
        """应用一组 patch 后重跑校验。

        只允许改「人可读字段」与「归组」：`name` / `theme` / `semantic_purpose` /
        `node_refs`。**不允许改 ID** —— 规划对象的 ID 是语义哈希，改它等于改语义，
        应改内容后重新生成，否则规划 ID 与蓝图 ID 的追溯链会当场断裂。
        """
        record = self.store.get(draft_id, owner=owner)
        if record.status in (PlanningDraftStatus.CONFIRMED, PlanningDraftStatus.REJECTED):
            raise PlanningStateError(
                f"draft {draft_id} is {record.status.value} and no longer editable",
                current_status=record.status.value,
                allowed=["pending_review"],
            )
        if request.expected_revision != record.revision:
            raise PlanningRevisionConflictError(
                f"draft {draft_id} is at revision {record.revision}, "
                f"request expected {request.expected_revision}",
                expected=request.expected_revision,
                actual=record.revision,
            )
        if record.content is None:
            raise PlanningStateError(
                f"draft {draft_id} has no content to edit",
                current_status=record.status.value,
            )

        payload = record.content.model_dump(mode="json")
        for patch in request.patches:
            _apply_patch(payload, patch)
        updated = PlanningDraftContent.model_validate(payload)

        # patch 之后没有图谱可查，只能用草稿本身重建一个「能判覆盖与重复」的最小
        # context。它不是完整 context：`domain_of` 只能给出 district_id、度数全 0，
        # 因此判不了「hub 是否在正确域里」。`confirm` 走的是从图谱真重建的 context。
        minimal = _context_from_content(updated)
        outcome = validate_plan(updated, minimal)
        saved = self.store.save_content(
            draft_id,
            owner=owner,
            content=updated,
            validation=outcome.report,
            metadata=record.metadata,
            reason="user_edit" if not request.note else f"user_edit:{request.note[:40]}",
        )
        return detail_of(saved)

    def validate(self, draft_id: str, *, owner: str) -> ValidationReport:
        record = self.store.get(draft_id, owner=owner)
        if record.content is None:
            raise PlanningStateError(
                f"draft {draft_id} has no content to validate",
                current_status=record.status.value,
            )
        return validate_plan(record.content, _context_from_content(record.content)).report

    # ------------------------------------------------------------ 确认

    def confirm(
        self,
        draft_id: str,
        *,
        owner: str,
        expected_revision: int,
        actor: str = "",
        materialize: bool = True,
    ) -> ConfirmPlanningResponse:
        """校验 + 生成蓝图 + 写蓝图版本 + 标 confirmed + 回填（§4.7 / D5）。

        已 confirmed 直接返回既有版本（幂等短路），**不产生第二个蓝图版本**：否则
        用户双击一次就会多出一版没人看的世界。
        """
        record = self.store.get(draft_id, owner=owner)
        if record.status == PlanningDraftStatus.CONFIRMED:
            return ConfirmPlanningResponse(
                draft=_summary(record),
                blueprint=None,
                blueprint_version=record.committed_blueprint_version,
                already_confirmed=True,
            )
        if record.status != PlanningDraftStatus.PENDING_REVIEW:
            raise PlanningStateError(
                f"draft {draft_id} is {record.status.value}; only pending_review "
                "drafts can be confirmed",
                current_status=record.status.value,
                allowed=["pending_review"],
            )
        report = record.validation
        if report is None or not report.valid:
            raise PlanningValidationError(
                "draft cannot be confirmed while its validation report is invalid",
                issues=(
                    [i.model_dump(mode="json") for i in report.errors]
                    if report is not None
                    else []
                ),
            )
        content = record.content
        if content is None:
            raise PlanningValidationError("draft has no content to confirm")

        blueprint_payload: dict[str, Any] | None = None
        blueprint_version: int | None = None
        if materialize:
            blueprint_version, blueprint_payload = self._materialize(
                record=record, content=content, owner=owner
            )

        saved = self.store.confirm(
            draft_id,
            owner=owner,
            expected_revision=expected_revision,
            blueprint_version=blueprint_version or 0,
            actor=actor,
        )
        return ConfirmPlanningResponse(
            draft=_summary(saved),
            blueprint=blueprint_payload,
            blueprint_version=blueprint_version,
            already_confirmed=False,
        )

    def _materialize(
        self, *, record: PlanningDraftRecord, content: PlanningDraftContent, owner: str
    ) -> tuple[int, dict[str, Any]]:
        """把草稿落成 `world_blueprints` 一行。**复用 M5.1 的 store，不重写落库。**"""
        config = WorldGenerationConfig.model_validate(record.generation_config or {})
        version = self._load_graph_version(
            owner=owner, graph_id=record.graph_id, graph_version=record.graph_version
        )
        context = build_context(
            version.snapshot,
            graph_id=record.graph_id,
            graph_version=version.version_no,
            owner=owner,
        )
        self.world_store.ensure_world(
            owner=owner,
            slug=record.world_id,
            graph_id=record.graph_id,
            name=f"{record.graph_id} world",
            description=(
                f"planned from graph {record.graph_id} v{version.version_no}"
            ),
            generation_config=config.model_dump(mode="json"),
            config_signature=config.signature,
            latest_graph_version_no=version.version_no,
        )
        assembled = assemble_from_plan(
            content,
            context,
            config=config,
            owner=owner,
            graph_id=record.graph_id,
            graph_version=version.version_no,
            snapshot=version.snapshot,
            world_id=record.world_id,
        )
        blueprint = assembled.blueprint
        bp_record = self.world_store.save_blueprint(
            world_id=record.world_id,
            owner=owner,
            graph_id=record.graph_id,
            graph_version_no=version.version_no,
            schema_version=BLUEPRINT_SCHEMA_VERSION,
            config_version=GENERATION_CONFIG_VERSION,
            asset_version=ASSET_MANIFEST_VERSION,
            status=blueprint.status.value,
            blueprint=blueprint.model_dump(mode="json"),
            generation_metadata=blueprint.generation_metadata.model_dump(mode="json"),
            checksum=blueprint.generation_metadata.checksum,
        )
        # 版本号由 store 分配，蓝图体内要回填，否则蓝图自称 v1 而库里是 v3。
        blueprint.blueprint_version = bp_record.blueprint_version
        self.world_store.sync_objects(
            world_id=record.world_id,
            owner=owner,
            version=bp_record.blueprint_version,
            index=object_index_of(blueprint),
        )
        return bp_record.blueprint_version, blueprint.model_dump(mode="json")

    # ------------------------------------------------------------ 拒绝

    def reject(
        self,
        draft_id: str,
        *,
        owner: str,
        expected_revision: int,
        reason: str,
        actor: str = "",
    ) -> PlanningDraftSummary:
        saved = self.store.reject(
            draft_id,
            owner=owner,
            expected_revision=expected_revision,
            reason=reason,
            actor=actor,
        )
        return _summary(saved)


# ================================================================ 模块辅助

_COLLECTION_FOR = {
    PlanningObjectKind.CLUSTER: ("clusters", "cluster_id"),
    PlanningObjectKind.DISTRICT: ("districts", "district_id"),
    PlanningObjectKind.BUILDING: ("buildings", "building_id"),
}


def _apply_patch(payload: dict[str, Any], patch) -> None:
    """把一条 patch 落到 dict 上。找不到目标抛 `PlanningNotFoundError`（404）。

    **键名必须是 snake_case**：`payload` 来自 `model_dump(mode="json")`，默认不按
    alias 输出，所以是 `district_id` 而不是 `districtId`。用 camelCase 查键会永远
    找不到目标（实测 `PlanningNotFoundError: district sd-...`），而写回时又会新增
    camelCase 与 snake_case 并存的键，重建时取谁全看 Pydantic 心情。
    `model_validate` 因 `populate_by_name=True` 两种都收，更不能靠它兜底。
    """
    key, id_field = _COLLECTION_FOR[patch.target]
    for item in payload.get(key, []):
        if item.get(id_field) != patch.object_id:
            continue
        if patch.name is not None:
            item["name"] = patch.name
        if patch.theme is not None:
            item["theme"] = patch.theme
        if patch.semantic_purpose is not None:
            item["semantic_purpose"] = patch.semantic_purpose
        if patch.node_refs is not None:
            refs = list(patch.node_refs)
            if patch.target is PlanningObjectKind.BUILDING:
                hub = item.get("hub_ref", "")
                # hub 不许同时出现在 node_refs（`BuildingPlan` 的 validator 会拒）
                item["node_refs"] = [r for r in refs if r != hub]
            else:
                item["node_refs"] = refs
        item["source"] = "user"
        return
    raise PlanningNotFoundError(f"{patch.target.value} {patch.object_id}")


def _context_from_content(content: PlanningDraftContent) -> PlanningContext:
    """从草稿自身重建一个**最小** `PlanningContext`（只在 patch/validate 时用）。

    它能判的：覆盖、重复归属、ID 前缀与稳定性、关系是否可追溯到已知关系、
    楼是否属于存在的区。
    它判不了的：节点真实 `domain_id`、度数、hub 是否落在正确域里 —— 这些信息只在
    图谱快照里。所以 `domain_id` 这里退化成 `district.district_id`（`domain_of`
    只用于「两端是否跨区」这类判断），度数一律 0。

    **这不是「假装有完整 context」**：`confirm` 走的是 `build_context(version.snapshot)`，
    被这里放过的错误在那儿会被再判一次。
    """
    from app.world.mapping import NodeView

    nodes: dict[str, NodeView] = {}
    domain_by_district = {
        d.district_id: d.domain_key for d in content.districts
    }
    for building in content.buildings:
        domain = domain_by_district.get(building.district_id, building.district_id)
        for ref in building.all_refs:
            nodes.setdefault(
                ref,
                NodeView(ref=ref, slug=ref, canonical_name=ref, domain_id=domain),
            )
    for district in content.districts:
        for ref in district.node_refs:
            nodes.setdefault(
                ref,
                NodeView(
                    ref=ref,
                    slug=ref,
                    canonical_name=ref,
                    domain_id=district.domain_key,
                ),
            )
    relations = [
        # 关系只用来判「可追溯」：slug/两端/类型，weight 沿用草稿里的值。
        _relation_view(r)
        for r in content.spatial_relations
    ]
    return PlanningContext(
        graph_id="",
        graph_version=0,
        owner="",
        nodes=nodes,
        relations=relations,
        degrees={ref: 0 for ref in nodes},
    )


def _relation_view(plan) -> Any:
    from app.world.mapping import RelationView

    return RelationView(
        slug=plan.relation_slug,
        source_ref=plan.source_ref,
        target_ref=plan.target_ref,
        relation_type=plan.relation_type,
        weight=plan.weight,
        reason=plan.reason,
        evidence_status=plan.evidence_status,
    )


__all__ = ["PlanningService", "detail_of"]
