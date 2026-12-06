"""M4.2 知识计划生成与生命周期 Service。

分五阶段编排，每一阶段独立也可以单独重试：

    1 目标分析   goal           → GoalAnalysis
    2 领域拆解   goal_analysis  → domains（无节点）
    3 节点生成   domains        → nodes（带 domain_id）
    4 关系生成   nodes          → relations（source=前置）
    5 阶段编排   nodes+edges    → learning_phases + 标题

**为什么分成五次调用而不是让模型一次吐完整计划**（任务书 §2 要求可维护的分阶段）：
- 单次输出越大，模型越容易在中段开始偷懒或串味（先生成的节点名和后生成的关系 id
  对不上是最常见的失败）；
- 分阶段后每一段的输出都能被一个窄 Schema 卡住，出错时能报「第 3 阶段有两个节点
  id 重复」而不是「整个计划不可解析」；
- 阶段之间存在真实的信息增益：领域定完再写节点，节点定完再写边，边的方向才稳。

**为什么不用 LangGraph**（§2 明确暂不引入）：五个阶段是线性依赖、没有分支与
回边，一个 `async` 方法读下来就是流程图本身。引入图框架会在这一阶段增加一层
调度抽象，却换不到任何东西。

**AI 调用永不抛异常**：`AIService.generate()` 以 `AIResult` 返回，因此这里的失败
处理是「检查 success」，不是 try/except。唯一的异常来自 Pydantic 装配与
`validate_plan`——两者都是业务校验，归 422。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.ai.schemas.base import AIResult
from app.ai.services.ai_service import AIService
from app.knowledge_plans.exceptions import (
    PlanGenerationError,
    PlanMaterializationUnavailable,
    PlanStateError,
    PlanValidationError,
)
from app.knowledge_plans.prompts import (
    DOMAIN_SYSTEM,
    GOAL_ANALYSIS_SYSTEM,
    NODE_SYSTEM,
    PHASE_SYSTEM,
    PROMPT_VERSION,
    RELATION_SYSTEM,
    build_domain_prompt,
    build_goal_analysis_prompt,
    build_node_prompt,
    build_phase_prompt,
    build_relation_prompt,
)
from app.knowledge_plans.schemas import (
    DomainOutline,
    DraftStatus,
    GeneratePlanRequest,
    GenerationMetadata,
    GoalAnalysis,
    GoalAnalysisOutput,
    KnowledgeDomain,
    KnowledgeNodeDraft,
    KnowledgePlanDraft,
    NodeOutline,
    PhaseOutline,
    RelationKind,
    RelationOutline,
)
from app.knowledge_plans.store import PlanDraft, PlanDraftStore, dedupe_key_for
from app.knowledge_plans.validation import topological_order, validate_plan

logger = logging.getLogger("nebulacity.knowledge_plans")

# 阶段名：既是日志字段，也是 metadata.stages[].stage 的取值。
STAGE_GOAL = "goal_analysis"
STAGE_DOMAIN = "domain_decomposition"
STAGE_NODE = "node_generation"
STAGE_RELATION = "relation_generation"
STAGE_PHASE = "phase_planning"

# 单阶段输出给多少 token：关系阶段输出最长（每条边一个对象），给两倍。
_STAGE_MAX_TOKENS = {
    STAGE_GOAL: 1200,
    STAGE_DOMAIN: 1600,
    STAGE_NODE: 4096,
    STAGE_RELATION: 4096,
    STAGE_PHASE: 2400,
}


class PlanMaterializer(Protocol):
    """把已确认的草稿写进正式知识体系。

    做成 Protocol 而不是直接写 PG 代码：§6 要求「必须经 Service 转换与验证」，
    但本阶段没有确定正式知识体系的归属（哪些城区、哪些建筑挂这些节点），
    贸然落库会在演示数据里留下无归属节点。因此这里只定义契约，
    真实实现等 M4.3 的落库需求明确后补——现在收到 materialize 请求时显式失败，
    而不是假装成功。
    """

    def materialize(self, plan: KnowledgePlanDraft) -> tuple[int, int, list[str]]:
        """返回 (写入节点数, 写入关系数, 已存在的 slug 列表)。"""
        ...


class NullMaterializer:
    """默认实现：明确告知「落库通道尚未接线」。"""

    def materialize(self, plan: KnowledgePlanDraft) -> tuple[int, int, list[str]]:
        raise PlanMaterializationUnavailable(
            "materializing a plan into the knowledge base is not wired in this phase; "
            "confirm without `materialize` to only mark the draft as confirmed"
        )


@dataclass(slots=True)
class StageTrace:
    """单个阶段的可观测记录。"""

    stage: str
    ok: bool
    latency_ms: int = 0
    retry_count: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    prompt_chars: int = 0

    def as_dict(self) -> dict[str, Any]:
        """camelCase 键：这份 dict 直接进 HTTP 响应体，混入 snake_case 会让前端
        在同一个对象里遇到两种命名风格（generationMetadata.stages[].latency_ms）。"""
        return {
            "stage": self.stage,
            "ok": self.ok,
            "latencyMs": self.latency_ms,
            "retryCount": self.retry_count,
            "inputTokens": self.input_tokens,
            "outputTokens": self.output_tokens,
            "errorCode": self.error_code,
            "errorMessage": self.error_message,
            "promptChars": self.prompt_chars,
        }


@dataclass(slots=True)
class GenerationOutcome:
    """一次生成的完整结果，供 API 层翻译成响应体。"""

    draft: PlanDraft
    success: bool
    reused: bool = False
    issues: list[dict[str, Any]] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None


class PlanService:
    """生成 + 生命周期。一个请求一套实例（stateless 部分都在 store 里）。"""

    def __init__(
        self,
        *,
        ai_service: AIService,
        store: PlanDraftStore,
        materializer: PlanMaterializer | None = None,
    ) -> None:
        self._ai = ai_service
        self._store = store
        self._materializer = materializer or NullMaterializer()

    # ==================================================== 生成（§2 / §5）

    async def generate(
        self, request: GeneratePlanRequest, *, owner: str
    ) -> GenerationOutcome:
        """跑完整五阶段，返回可序列化的结果。永不抛业务异常给调用方。"""
        key = dedupe_key_for(
            owner=owner,
            goal=request.goal,
            current_level=request.current_level,
            time_constraint=request.time_constraint,
            constraints=request.constraints,
            preferred_focus=request.preferred_focus,
        )

        # 幂等：显式 idempotency_key 优先（同一次点击的重放），其次按内容去重
        # （用户连点两下「生成」通常没有 key）。两者都只复用仍可编辑的草稿。
        # 「查 + 建」必须由 store 一次做完：拆成两步时并发请求会各建一份草稿。
        draft, reused = self._store.acquire(
            owner=owner,
            goal=request.goal,
            dedupe_key=key,
            idempotency_key=request.idempotency_key,
        )
        if reused:
            if draft.plan is None:
                # 另一请求正在为同一目标生成中：既不重复建草稿，也不重复外呼。
                # 直接告诉调用方「同一份草稿还在生成」，前端按 draftId 轮询即可。
                logger.info(
                    "plan generation already running draft=%s owner=%s",
                    draft.draft_id,
                    owner,
                )
                return GenerationOutcome(
                    draft=draft,
                    success=False,
                    reused=True,
                    error_code="plan_generation_in_progress",
                    error_message="the same goal is already being generated",
                )
            logger.info(
                "plan generation reused draft=%s owner=%s", draft.draft_id, owner
            )
            return GenerationOutcome(draft=draft, success=True, reused=True)

        traces: list[StageTrace] = []
        try:
            plan = await self._run_stages(request, traces)
        except PlanGenerationError as exc:
            metadata = self._build_metadata(traces, dedupe_reused=False)
            draft = self._store.fail_generation(
                draft.draft_id, metadata=metadata, reason=exc.message
            )
            return GenerationOutcome(
                draft=draft,
                success=False,
                error_code=exc.code,
                error_message=exc.message,
            )
        except PlanValidationError as exc:  # 合并后仍不成立 → 业务校验错误
            metadata = self._build_metadata(traces, dedupe_reused=False)
            draft = self._store.fail_generation(
                draft.draft_id, metadata=metadata, reason=exc.message
            )
            return GenerationOutcome(
                draft=draft,
                success=False,
                issues=exc.issues,
                error_code="plan_validation_failed",
                error_message=exc.message,
            )

        metadata = self._build_metadata(traces, dedupe_reused=False)
        plan.generation_metadata = metadata
        draft = self._store.complete_generation(
            draft.draft_id, plan=plan, metadata=metadata
        )
        logger.info(
            "plan generated draft=%s nodes=%d relations=%d phases=%d latency=%dms",
            draft.draft_id,
            len(plan.nodes),
            len(plan.relations),
            len(plan.learning_phases),
            metadata.total_latency_ms,
        )
        return GenerationOutcome(draft=draft, success=True)

    async def _run_stages(
        self, request: GeneratePlanRequest, traces: list[StageTrace]
    ) -> KnowledgePlanDraft:
        """五阶段串联；任一阶段失败抛 `PlanGenerationError`（带 stage 与 kind）。

        `traces` 由调用方传入而不是本地新建：阶段失败时异常会带走栈，若 traces
        是局部变量，失败草稿的 generationMetadata 就只有 stageCount=0，事后无法
        判断到底是哪一阶段、花了多少 token。
        """

        # --- 阶段 1：目标分析 ------------------------------------------------
        goal_result = await self._call(
            stage=STAGE_GOAL,
            schema=GoalAnalysisOutput,
            system_prompt=GOAL_ANALYSIS_SYSTEM,
            user_prompt=build_goal_analysis_prompt(request),
            max_tokens=_STAGE_MAX_TOKENS[STAGE_GOAL],
            traces=traces,
        )
        goal_analysis = GoalAnalysis.model_validate(goal_result.content.model_dump())

        # --- 阶段 2：领域拆解 ------------------------------------------------
        domain_result = await self._call(
            stage=STAGE_DOMAIN,
            schema=DomainOutline,
            system_prompt=DOMAIN_SYSTEM,
            user_prompt=build_domain_prompt(request, goal_analysis),
            max_tokens=_STAGE_MAX_TOKENS[STAGE_DOMAIN],
            traces=traces,
        )
        domains = [self._strip_domain(domain) for domain in domain_result.content.domains]

        # --- 阶段 3：节点生成 ------------------------------------------------
        node_result = await self._call(
            stage=STAGE_NODE,
            schema=NodeOutline,
            system_prompt=NODE_SYSTEM,
            user_prompt=build_node_prompt(
                request, goal_analysis, self._domain_lines(domains)
            ),
            max_tokens=_STAGE_MAX_TOKENS[STAGE_NODE],
            traces=traces,
        )
        nodes = node_result.content.nodes

        # --- 阶段 4：关系生成 ------------------------------------------------
        relation_result = await self._call(
            stage=STAGE_RELATION,
            schema=RelationOutline,
            system_prompt=RELATION_SYSTEM,
            user_prompt=build_relation_prompt(
                request, goal_analysis, self._node_lines(nodes)
            ),
            max_tokens=_STAGE_MAX_TOKENS[STAGE_RELATION],
            traces=traces,
        )
        relations = self._sanitize_relations(relation_result.content.relations, nodes)

        # --- 阶段 5：阶段编排 ------------------------------------------------
        phase_result = await self._call(
            stage=STAGE_PHASE,
            schema=PhaseOutline,
            system_prompt=PHASE_SYSTEM,
            user_prompt=build_phase_prompt(
                request,
                goal_analysis,
                self._phase_node_lines(nodes),
                self._prerequisite_lines(relations),
            ),
            max_tokens=_STAGE_MAX_TOKENS[STAGE_PHASE],
            traces=traces,
        )
        phases = phase_result.content.learning_phases

        plan = self._assemble(
            title=phase_result.content.title,
            description=phase_result.content.description,
            goal_analysis=goal_analysis,
            domains=domains,
            nodes=nodes,
            relations=relations,
            phases=phases,
        )
        return plan

    async def _call(
        self,
        *,
        stage: str,
        schema: Any,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        traces: list[StageTrace],
    ) -> AIResult[Any]:
        """调一次模型并把结果记进 traces；失败立刻抛出，不继续后面的阶段。

        不继续的理由：阶段 n 的输入是阶段 n-1 的输出，缺一环后面全是幻觉。
        立即失败也省掉 4 次必然失败的外呼（每次都可能计费）。
        """
        result = await self._ai.generate(
            schema=schema,
            user_prompt=user_prompt,
            system_prompt=system_prompt,
            max_output_tokens=max_tokens,
            metadata={"stage": stage, "prompt_version": PROMPT_VERSION},
        )
        trace = StageTrace(
            stage=stage,
            ok=result.success,
            latency_ms=result.latency_ms,
            retry_count=result.retry_count,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            error_code=result.error_code,
            error_message=result.error_message,
            prompt_chars=len(user_prompt),
        )
        traces.append(trace)
        if not result.success or result.content is None:
            raise PlanGenerationError(
                result.error_message or "model call failed",
                kind=_failure_kind(result.error_code),
                code=result.error_code or "ai_provider_error",
                stage=stage,
                # AIService 的 error_details 是 list[dict]，而 PlanGenerationError
                # 期望 dict；统一包一层，避免把列表塞进 dict 字段后序列化出意外形状。
                details={"issues": result.error_details} if result.error_details else {},
            )
        return result

    # ==================================================== 装配与清洗

    @staticmethod
    def _strip_domain(domain: KnowledgeDomain) -> KnowledgeDomain:
        """领域阶段清空 nodes：节点是阶段 3 的产物，阶段 2 自报的必须丢弃。

        不丢弃的后果：模型常在领域里预填几个「想象中的节点」，而它们的 id 在
        阶段 3 并不存在，最终 plans.domains[].nodes 里出现悬空引用。
        """
        return domain.model_copy(update={"nodes": []})

    @staticmethod
    def _sanitize_relations(
        relations: list, nodes: list[KnowledgeNodeDraft]
    ) -> list:
        """清掉模型常见的三类坏边：自环、悬空、与非 prerequisite 的重复。

        这里只做「结构上必然无效」的裁剪，**不做**语义修正（比如猜测它想指
        哪个节点）——语义问题留给 `validate_plan` 报出来让用户看到。
        裁剪掉的数量会体现在日志里，不会静默消失到无迹可循。
        """
        node_ids = {node.id for node in nodes}
        kept = []
        dropped = {"self": 0, "dangling": 0, "duplicate": 0}
        seen: set[tuple[str, str, str]] = set()
        for relation in relations:
            if relation.source_node_id == relation.target_node_id:
                dropped["self"] += 1
                continue
            if (
                relation.source_node_id not in node_ids
                or relation.target_node_id not in node_ids
            ):
                dropped["dangling"] += 1
                continue
            key = (
                relation.source_node_id,
                relation.target_node_id,
                relation.relation_type.value,
            )
            if key in seen:
                dropped["duplicate"] += 1
                continue
            seen.add(key)
            kept.append(relation)
        if any(dropped.values()):
            logger.warning("plan relations pruned: %s (kept=%d)", dropped, len(kept))
        return kept

    def _assemble(
        self,
        *,
        title: str,
        description: str,
        goal_analysis: GoalAnalysis,
        domains: list[KnowledgeDomain],
        nodes: list[KnowledgeNodeDraft],
        relations: list,
        phases: list,
    ) -> KnowledgePlanDraft:
        """把五段输出拼成一个自洽的 `KnowledgePlanDraft` 并做全量业务校验。

        三件装配工作：
        ①按 domain_id 把节点回填进各领域的 `nodes`（唯一真源是顶层 nodes）；
        ②`total_estimated_hours` 由节点求和得出，**不采用模型自报值**
          （模型算加法经常错，而总数是用户最先看的数字）；
        ③跑 `validate_plan`，把环/悬空/覆盖不全一次报全。
        """
        nodes_by_domain: dict[str, list[str]] = {}
        for node in nodes:
            nodes_by_domain.setdefault(node.domain_id, []).append(node.id)

        filled_domains = [
            domain.model_copy(update={"nodes": nodes_by_domain.get(domain.id, [])})
            for domain in domains
        ]

        # 领域小时数也用节点之和覆盖：模型自报的 domain 小时数常与节点明细矛盾。
        hours_by_domain: dict[str, float] = {}
        for node in nodes:
            hours_by_domain[node.domain_id] = (
                hours_by_domain.get(node.domain_id, 0.0) + node.estimated_hours
            )
        filled_domains = [
            domain.model_copy(
                update={"estimated_hours": round(hours_by_domain.get(domain.id, 0.0), 2)}
            )
            for domain in filled_domains
        ]

        total_hours = round(sum(node.estimated_hours for node in nodes), 2)

        try:
            plan = KnowledgePlanDraft(
                title=title,
                description=description,
                goal_analysis=goal_analysis,
                domains=filled_domains,
                nodes=nodes,
                relations=relations,
                learning_phases=phases,
                total_estimated_hours=total_hours,
                generation_metadata=GenerationMetadata(prompt_version=PROMPT_VERSION),
            )
        except Exception as exc:  # Pydantic ValidationError 及外壳校验
            raise PlanValidationError(
                [
                    {
                        "code": "plan_assembly_failed",
                        "path": "plan",
                        "message": str(exc),
                    }
                ]
            ) from exc

        validate_plan(plan)
        return plan

    def _build_metadata(
        self, traces: list[StageTrace], *, dedupe_reused: bool
    ) -> GenerationMetadata:
        """汇总各阶段用量。token 只在「全部阶段都报了」时才给总数。

        部分缺失时求和会把「未知」当成 0，让总数看起来比真实值小，这比显示 null
        更糟——用户会据此判断成本。
        """
        input_tokens = _sum_or_none([t.input_tokens for t in traces])
        output_tokens = _sum_or_none([t.output_tokens for t in traces])
        return GenerationMetadata(
            prompt_version=PROMPT_VERSION,
            provider=self._ai.provider_name,
            model=self._ai.model_name,
            total_latency_ms=sum(t.latency_ms for t in traces),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            retry_count=sum(t.retry_count for t in traces),
            json_mode=self._ai.json_mode,
            stage_count=len(traces),
            stages=[t.as_dict() for t in traces],
            dedupe_reused=dedupe_reused,
        )

    # -------------------------------------------------- 提示词里的数据切片

    @staticmethod
    def _domain_lines(domains: list[KnowledgeDomain]) -> str:
        return "\n".join(
            f"- {domain.id} | {domain.name} | priority={domain.priority.value} | "
            f"budget={domain.estimated_hours}h"
            for domain in domains
        )

    @staticmethod
    def _node_lines(nodes: list[KnowledgeNodeDraft]) -> str:
        return "\n".join(
            f"- {node.id} | {node.name} | {node.difficulty.value}" for node in nodes
        )

    @staticmethod
    def _phase_node_lines(nodes: list[KnowledgeNodeDraft]) -> str:
        return "\n".join(
            f"- {node.id} | {node.difficulty.value} | {node.estimated_hours}h"
            for node in nodes
        )

    @staticmethod
    def _prerequisite_lines(relations: list) -> str:
        return "\n".join(
            f"- {r.source_node_id} -> {r.target_node_id}"
            for r in relations
            if r.relation_type is RelationKind.PREREQUISITE
        )

    # ==================================================== 生命周期（§6）

    def get_detail(self, draft_id: str, *, owner: str) -> PlanDraft:
        return self._store.get(draft_id, owner=owner)

    def list_drafts(self, *, owner: str, limit: int = 50) -> list[PlanDraft]:
        return self._store.list_for_owner(owner=owner, limit=limit)

    def versions(self, draft_id: str, *, owner: str):
        return self._store.versions(draft_id, owner=owner)

    def update(
        self,
        draft_id: str,
        *,
        owner: str,
        title: str | None = None,
        description: str | None = None,
        plan: KnowledgePlanDraft | None = None,
    ) -> PlanDraft:
        """用户修改。改结构时先过一遍业务校验，不合法直接拒绝（不落半成品）。"""
        draft = self._store.get(draft_id, owner=owner)
        if draft.plan is None:
            raise PlanStateError(
                "draft has no plan content to edit", current_status=draft.status.value
            )

        if plan is not None:
            validate_plan(plan)
            plan = plan.model_copy(
                update={
                    "generation_metadata": draft.plan.generation_metadata,
                    "title": title or plan.title,
                    "description": description
                    if description is not None
                    else plan.description,
                }
            )
            return self._store.replace_plan(
                draft_id, owner=owner, plan=plan, reason="user_edit"
            )

        if title is None and description is None:
            return draft

        edited = draft.plan.model_copy(
            update={
                **({"title": title} if title else {}),
                **({"description": description} if description is not None else {}),
            }
        )
        validate_plan(edited)
        return self._store.replace_plan(
            draft_id, owner=owner, plan=edited, reason="user_edit_meta"
        )

    def confirm(
        self, draft_id: str, *, owner: str, materialize: bool = False
    ) -> tuple[PlanDraft, bool, int, int, list[str]]:
        """确认草稿；可选落库。

        顺序很关键：**先校验，后确认**。反过来的话一份非法草稿会被标成 confirmed，
        而 confirmed 是终态——用户再也改不了它，只能重新生成。
        """
        draft = self._store.get(draft_id, owner=owner)
        if draft.plan is None:
            raise PlanStateError(
                "draft has no plan content to confirm", current_status=draft.status.value
            )
        validate_plan(draft.plan)

        node_count = relation_count = 0
        skipped: list[str] = []
        if materialize:
            node_count, relation_count, skipped = self._materializer.materialize(draft.plan)
            self._store.remember_materialization(
                draft_id, node_count=node_count, relation_count=relation_count
            )

        confirmed = self._store.confirm(draft_id, owner=owner)
        return confirmed, materialize, node_count, relation_count, skipped

    def reject(self, draft_id: str, *, owner: str) -> PlanDraft:
        return self._store.reject(draft_id, owner=owner)

    def topo_order(self, draft_id: str, *, owner: str) -> list[str]:
        """给 UI 一个「按依赖排好的节点顺序」，不必自己跑拓扑排序。"""
        draft = self._store.get(draft_id, owner=owner)
        if draft.plan is None:
            return []
        return topological_order(draft.plan)


# ----------------------------------------------------------------- 小工具


def _sum_or_none(values: list[int | None]) -> int | None:
    """全都有值才求和；任一缺失返回 None（不把未知当 0）。"""
    if not values or any(value is None for value in values):
        return None
    return sum(value for value in values if value is not None)


def _failure_kind(error_code: str | None) -> str:
    """把 AI 层的错误码映射成 §7 要求的三类失败。"""
    code = (error_code or "").lower()
    if "timeout" in code:
        return "timeout"
    if "parse" in code or "schema" in code or "truncat" in code or "refus" in code:
        return "parse"
    return "model"


__all__ = [
    "GenerationOutcome",
    "NullMaterializer",
    "PlanMaterializer",
    "PlanService",
    "STAGE_DOMAIN",
    "STAGE_GOAL",
    "STAGE_NODE",
    "STAGE_PHASE",
    "STAGE_RELATION",
    "StageTrace",
]
