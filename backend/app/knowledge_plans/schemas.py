"""M4.2 知识计划 Schema（Pydantic v2）。

**为什么不复用 `app/ai/schemas/common.py` 里的同名类**：那是 M4.1 Playground 的
演示结构（`KnowledgePlanDraft{title, description, nodes[<=20]}`），56 项既有测试
与 Playground 契约都钉在它上面。M4.2 需要的是完整版（领域、依赖、阶段、元数据），
字段完全不同。同名不同义最危险，所以两份并存但物理隔离：
`ai/schemas/common.py` 归 Playground，本文件归知识计划业务。

**依赖方向（任务书 §3 强制，代码与文档必须一致）**：
    source_node_id = 前置知识（先学）
    target_node_id = 后置知识（后学）
这条约定与 M3.1B 的 `derive_relations` 完全一致（`app/repositories/relations.py`
里 prerequisite 由低难度指向高难度），也与 DB 的 `knowledge_relations` 表一致，
因此 §6 确认落库时不需要翻转任何一条边。反转方向会让整套图谱语义反掉，
是这一层最贵的一类 bug。

**为什么所有集合都给上界**：不是洁癖。节点数直接决定 3D 场景的建筑数量与
确认落库时的写入行数，一次 500 个节点的输出会让事务与前端同时卡死；下界则是
为了拦住「模型返回 1 个节点也叫计划」的空壳结果。
"""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import Field, field_validator, model_validator

from app.schemas._base import CamelModel

# ----------------------------------------------------------------- 枚举


class Difficulty(str, Enum):
    """与 DB `knowledge_nodes.difficulty` 的 CHECK 三值完全一致。"""

    FOUNDATION = "foundation"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class NodeCategory(str, Enum):
    """取值对齐 DB `knowledge_nodes.node_type`（concept/skill/fact/procedure/meta）。

    对齐的好处：§6 确认落库时可以把 `category` 直接写进 `node_type`，
    不需要一张翻译表——多一张映射表就多一个会漂移的真源。
    """

    CONCEPT = "concept"
    SKILL = "skill"
    FACT = "fact"
    PROCEDURE = "procedure"
    META = "meta"


class RelationKind(str, Enum):
    """与 DB `knowledge_relations.relation_type` 的 CHECK 三值一致。"""

    PREREQUISITE = "prerequisite"
    RELATED = "related"
    EXTENDS = "extends"


class DomainPriority(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class DraftStatus(str, Enum):
    """草稿状态机。只允许这些迁移：

        generating ──成功──> draft ──确认──> confirmed
             └────失败────> failed          （终态，可重新生成新草稿）
        draft ──用户改──> draft（revision+1）
        draft ──放弃──> rejected（终态）

    confirmed / rejected / failed 都是终态：不允许再从它们回到 draft。
    这样「版本记录」才有意义——每个 revision 都属于一个明确状态。
    """

    GENERATING = "generating"
    DRAFT = "draft"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    FAILED = "failed"


TERMINAL_STATUSES = frozenset(
    {DraftStatus.CONFIRMED, DraftStatus.REJECTED, DraftStatus.FAILED}
)

# ----------------------------------------------------------------- 核心结构


class GoalAnalysis(CamelModel):
    """阶段 1 产物：把一句「我想学 X」拆成可执行的目标画像。

    六个字段都是后续阶段的输入：`current_level` 决定节点难度分布，
    `time_constraint` 决定阶段数与每阶段小时数，`constraints` 决定排除项。
    """

    goal: str = Field(min_length=2, max_length=500)
    target_outcome: str = Field(min_length=2, max_length=800)
    current_level: str = Field(default="unspecified", max_length=64)
    time_constraint: str = Field(default="", max_length=128)
    constraints: list[str] = Field(default_factory=list, max_length=20)
    success_criteria: list[str] = Field(min_length=1, max_length=12)

    @field_validator("constraints", "success_criteria")
    @classmethod
    def _clean_list(cls, value: list[str]) -> list[str]:
        """去空白、丢空项，但不静默接受「只有空串」的列表。"""
        cleaned = [item.strip() for item in value if item.strip()]
        return cleaned


class LearningObjectiveList(CamelModel):
    """只是为了让「目标列表」有独立类型，便于阶段间传参时读得懂。"""

    items: list[str] = Field(default_factory=list, max_length=20)


class KnowledgeNodeDraft(CamelModel):
    """阶段 3 产物：一个待落库的知识节点。

    `id` 由模型给出但**必须唯一**——它是后面 relations / phases 唯一能引用的
    锚点。允许模型自己起 id 是有意的：让它在生成时就以 id 思考，比事后由我们
    重编号更能保证关系指向正确（重编号要维护一张映射表，正是漂移的来源）。
    """

    id: str = Field(min_length=2, max_length=48, pattern=r"^[A-Za-z0-9_-]+$")
    domain_id: str = Field(min_length=2, max_length=48, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=2, max_length=800)
    category: NodeCategory = NodeCategory.CONCEPT
    difficulty: Difficulty = Difficulty.FOUNDATION
    learning_objectives: list[str] = Field(default_factory=list, max_length=10)
    estimated_hours: float = Field(ge=0.0, le=200.0)
    prerequisites: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("name", "description")
    @classmethod
    def _strip(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned

    @field_validator("learning_objectives")
    @classmethod
    def _clean_objectives(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item.strip()]


class KnowledgeDomain(CamelModel):
    """阶段 2 产物 + 阶段 3 回填的 nodes。

    `nodes` 在阶段 2 时为空，阶段 3 完成后由 Service 回填——这样对外只有一份
    权威结构（不会有「域里的 nodes」和「顶层的 nodes」两份可能不一致的副本）。
    """

    id: str = Field(min_length=2, max_length=48, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=600)
    learning_objectives: list[str] = Field(default_factory=list, max_length=12)
    priority: DomainPriority = DomainPriority.MEDIUM
    estimated_hours: float = Field(default=0.0, ge=0.0, le=2000.0)
    nodes: list[str] = Field(default_factory=list, max_length=60)


class KnowledgeRelationDraft(CamelModel):
    """阶段 4 产物：一条有向依赖。

    **方向契约（务必与 validation.py 的环检测、落库映射一起看）**：
    `source_node_id` 是前置，`target_node_id` 是后置。因此环检测走
    `source → target` 方向；`prerequisites` 字段的语义也是「我依赖谁」。
    """

    source_node_id: str = Field(min_length=2, max_length=48)
    target_node_id: str = Field(min_length=2, max_length=48)
    relation_type: RelationKind = RelationKind.PREREQUISITE
    reason: str = Field(default="", max_length=300)


class LearningPhase(CamelModel):
    """阶段 5 产物：一段有先后顺序的学习路线。

    `order` 从 1 开始且必须连续无空洞（由校验保证）——前端要按它做「第 N 阶段」
    的展示，缺号会让用户以为漏了一屏。
    """

    id: str = Field(min_length=2, max_length=48, pattern=r"^[A-Za-z0-9_-]+$")
    title: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=600)
    order: int = Field(ge=1, le=50)
    node_ids: list[str] = Field(min_length=1, max_length=60)
    estimated_hours: float = Field(ge=0.0, le=2000.0)
    completion_criteria: list[str] = Field(default_factory=list, max_length=10)


class GenerationMetadata(CamelModel):
    """生成过程的可观测快照（不含任何密钥、不含完整 Prompt 正文）。

    `stages` 逐阶段记录模型/耗时/token/重试：一次生成是 5 次模型调用，
    只记总数无法回答「哪一步慢、哪一步贵」。
    """

    prompt_version: str = ""
    provider: str = ""
    model: str = ""
    total_latency_ms: int = Field(default=0, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    retry_count: int = Field(default=0, ge=0)
    json_mode: str | None = None
    request_id: str | None = None
    stage_count: int = Field(default=0, ge=0)
    stages: list[dict[str, Any]] = Field(default_factory=list)
    dedupe_reused: bool = False


class KnowledgePlanDraft(CamelModel):
    """完整计划草案（§3 的顶层结构）。

    `total_estimated_hours` 与 `domains[].estimated_hours` / `nodes[].estimated_hours`
    的关系必须自洽：顶层值恒等于节点小时数之和（由 Service 计算，不接受模型
    自报），否则用户看到的总时长与明细对不上。
    """

    title: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=800)
    goal_analysis: GoalAnalysis
    domains: list[KnowledgeDomain] = Field(min_length=1, max_length=8)
    nodes: list[KnowledgeNodeDraft] = Field(min_length=3, max_length=60)
    relations: list[KnowledgeRelationDraft] = Field(default_factory=list, max_length=200)
    learning_phases: list[LearningPhase] = Field(min_length=1, max_length=12)
    total_estimated_hours: float = Field(default=0.0, ge=0.0, le=5000.0)
    generation_metadata: GenerationMetadata = Field(default_factory=GenerationMetadata)

    @model_validator(mode="after")
    def _hours_consistent(self) -> "KnowledgePlanDraft":
        """小时数只做一致性检查，不做静默修正。

        静默把 `total_estimated_hours` 改成节点之和，会让「模型算错了」这件事
        从结果里消失；而这里抛 ValidationError 能让它在 §4 校验阶段被明确报出来。
        """
        node_sum = round(sum(node.estimated_hours for node in self.nodes), 2)
        if self.total_estimated_hours and abs(self.total_estimated_hours - node_sum) > 0.5:
            raise ValueError(
                "total_estimated_hours must equal the sum of node estimated_hours "
                f"({node_sum}), got {self.total_estimated_hours}"
            )
        return self


# ------------------------------------------------------- 阶段级 AI 输出结构
# 每个阶段单独一个 Schema：单次输出越小，模型跑偏的概率越低，也便于重试
# 只重跑失败的那一步而不是整条链。字段刻意比最终结构更宽（例如阶段 2 只有
# 领域骨架），由 Service 负责拼装与补全。


class GoalAnalysisOutput(GoalAnalysis):
    """阶段 1 输出 = GoalAnalysis 的子类。

    为什么继承而不是空类：`AIService` 会用 `schema.model_json_schema()` 生成约束，
    空类的 Schema 是 `{}`，任何 payload 都能通过——等于阶段 1 完全没校验。
    继承后字段约束原样生效，同时保留独立类型名，便于日志里区分「这是阶段 1 的输出」。
    """


class DomainOutline(CamelModel):
    """阶段 2 输出：只有领域骨架，没有节点。"""

    domains: list[KnowledgeDomain] = Field(min_length=1, max_length=6)


class NodeOutline(CamelModel):
    """阶段 3 输出：全部节点（每个节点带 domain_id 归属）。"""

    nodes: list[KnowledgeNodeDraft] = Field(min_length=3, max_length=40)


class RelationOutline(CamelModel):
    """阶段 4 输出：节点之间的依赖边。"""

    relations: list[KnowledgeRelationDraft] = Field(default_factory=list, max_length=150)


class PhaseOutline(CamelModel):
    """阶段 5 输出：学习阶段路线 + 计划标题。

    标题放在最后一步生成而不是第一步：到这一步模型已经看过全部领域、节点和
    依赖，起的名字比只看一句 goal 时准确得多（"RAG 系统从零到上线" 好过
    "学习 RAG"）。把标题和阶段放在同一个调用里也省一次往返。
    """

    title: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=800)
    learning_phases: list[LearningPhase] = Field(min_length=1, max_length=10)


# --------------------------------------------------------------- 请求/响应


class GeneratePlanRequest(CamelModel):
    """POST /api/v1/knowledge-plans/generate 的请求体。

    全部字段都给上限：这个端点的成本是 5 次模型调用，一次超长 goal 或
    100 条 constraints 会直接放大成数倍 token 账单。
    """

    goal: str = Field(min_length=2, max_length=500)
    current_level: str | None = Field(default=None, max_length=64)
    time_constraint: str | None = Field(default=None, max_length=128)
    constraints: list[str] = Field(default_factory=list, max_length=20)
    preferred_focus: str | None = Field(default=None, max_length=128)
    # 可选：显式幂等键。不给时服务端按请求内容派生，重复提交不会重复建草稿。
    idempotency_key: str | None = Field(default=None, max_length=64)

    @field_validator("goal")
    @classmethod
    def _strip_goal(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("goal must not be blank")
        return cleaned

    @field_validator("constraints")
    @classmethod
    def _clean_constraints(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item.strip()]


class UpdatePlanRequest(CamelModel):
    """PATCH 草稿：只允许改用户真正会改的东西。

    不能改 `generation_metadata` / `status` / 版本号——这些是过程事实，
    允许改写就等于允许伪造审计记录。
    """

    title: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=800)
    plan: KnowledgePlanDraft | None = None


class PlanSummary(CamelModel):
    """列表/摘要视图：不带完整 plan，避免列表端点上兆字节。

    `node_count` / `domain_count` 是给前端卡片用的，省一次详情请求。
    """

    draft_id: str
    status: DraftStatus
    title: str
    goal: str
    revision: int = Field(ge=1)
    prompt_version: str = ""
    node_count: int = 0
    domain_count: int = 0
    total_estimated_hours: float = 0.0
    created_at: str = ""
    updated_at: str = ""


class PlanVersionSummary(CamelModel):
    """版本记录摘要：只给「谁在什么时候改成了什么状态」。"""

    version: int = Field(ge=1)
    status: DraftStatus
    reason: str = ""
    revision: int = Field(ge=1)
    created_at: str = ""
    node_count: int = 0


class ConfirmPlanRequest(CamelModel):
    """确认草稿：默认只标记状态，`materialize` 才真正写入正式知识体系。"""

    materialize: bool = False


class GeneratePlanResponse(CamelModel):
    """生成结果。

    `status` 与 `success` 分开：`status` 是草稿的生命周期状态，`success` 是
    这一次调用有没有产出可用草稿。二者不可合并——`confirmed` 的草稿依然是
    `success=True` 的一次历史调用。
    """

    draft_id: str
    status: DraftStatus
    success: bool
    plan: KnowledgePlanDraft | None = None
    generation_metadata: GenerationMetadata = Field(default_factory=GenerationMetadata)
    validation_issues: list[dict[str, Any]] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    reused: bool = False


class PlanDetailResponse(CamelModel):
    draft_id: str
    status: DraftStatus
    revision: int
    plan: KnowledgePlanDraft
    generation_metadata: GenerationMetadata = Field(default_factory=GenerationMetadata)
    created_at: str = ""
    updated_at: str = ""
    confirmed_at: str | None = None
    owner: str = ""


class ConfirmPlanResponse(CamelModel):
    draft_id: str
    status: DraftStatus
    revision: int
    confirmed_at: str = ""
    materialized: bool = False
    materialized_node_count: int = 0
    materialized_relation_count: int = 0
    # 已存在的节点 slug 列表：materialize 是幂等的，重复确认不会重复插入。
    skipped_existing: list[str] = Field(default_factory=list)


__all__ = [
    "ConfirmPlanRequest",
    "ConfirmPlanResponse",
    "Difficulty",
    "DomainOutline",
    "DomainPriority",
    "DraftStatus",
    "GeneratePlanRequest",
    "GeneratePlanResponse",
    "GenerationMetadata",
    "GoalAnalysis",
    "GoalAnalysisOutput",
    "KnowledgeDomain",
    "KnowledgeNodeDraft",
    "KnowledgePlanDraft",
    "KnowledgeRelationDraft",
    "LearningObjectiveList",
    "LearningPhase",
    "NodeCategory",
    "NodeOutline",
    "PhaseOutline",
    "PlanDetailResponse",
    "PlanSummary",
    "PlanVersionSummary",
    "RelationKind",
    "RelationOutline",
    "TERMINAL_STATUSES",
    "UpdatePlanRequest",
]
