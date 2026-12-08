"""M5.2 世界规划层的领域异常（§7 十三类错误）。

**为什么单独一套异常**：`app.world.exceptions` 表达的是「世界 / 蓝图」的状态问题，
而规划层的问题是「还没到蓝图那一步」的问题 —— 图谱版本没提交、AI 吐了不合规的
建议、草稿被两个审核同时改。混用一套前缀会让 API 层的翻译逻辑变成 if 迷宫，
也会让前端无法区分「世界不存在」与「规划草稿不存在」。

**十三类错误映射**（§7 逐条对齐）

| 任务书条目 | 本模块异常 | HTTP |
|---|---|---|
| Graph 不存在 | `PlanningGraphNotFoundError` | 404 |
| Version 不存在 | `PlanningGraphVersionNotFoundError` | 404 |
| Graph 为空 | `PlanningGraphEmptyError` | 422 |
| Provider 不可用 | `PlanningProviderUnavailableError` | 503 |
| AI 超时 | `PlanningProviderTimeoutError` | 504 |
| AI 输出格式错误 | `PlanningAIOutputError` | 502 |
| 聚类遗漏 | `PlanningCoverageError` | 422 |
| 重复分配 | `PlanningDuplicateAssignmentError` | 422 |
| 关系引用无效 | `PlanningRelationError` | 422 |
| Draft 保存失败 | `PlanningPersistenceError` | 500 |
| 越权 | `PlanningOwnershipError` | 403 |
| 重复提交 | `PlanningVersionConflictError` | 409 |
| 并发修改冲突 | `PlanningRevisionConflictError` | 409 |

另有三个「能力面」错误不属于十三类但必然出现：草稿不存在（404）、状态不允许
（409）、确认前校验未通过（422）。它们各自独立成类，因为处置方式完全不同 ——
「不存在」是调用方搞错 ID，「状态不允许」是时序问题，「校验未通过」是内容问题。

**`retryable` 字段**：§7 要求「可恢复错误有限重试，结构性错误不许无限重试」。
这里把「能不能重试」写成异常属性，而不是让调用方按异常类型猜 —— 猜错就会对
`AIOutputTruncatedError` 重试 3 次、每次都可能计费。
"""
from __future__ import annotations

from typing import Any


class PlanningError(Exception):
    """规划层异常基类。`code` / `status_code` 是给 API 层用的稳定映射键。"""

    code = "world_planning_error"
    status_code = 400
    #: 该错误是否值得重试。默认 False —— 宁可让调用方看到失败，也不要它盲目重跑。
    retryable = False

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


# ----------------------------------------------------------------- 输入侧


class PlanningGraphNotFoundError(PlanningError):
    """图谱不存在，或跨 owner（不区分，不泄漏存在性）。"""

    code = "planning_graph_not_found"
    status_code = 404


class PlanningGraphVersionNotFoundError(PlanningError):
    """图谱存在但没有该版本（或该版本属于别的 owner）。"""

    code = "planning_graph_version_not_found"
    status_code = 404


class PlanningGraphEmptyError(PlanningError):
    """图谱版本存在但一个节点都没有。生成一座空城没有意义，直接拒绝。"""

    code = "planning_graph_empty"
    status_code = 422


class PlanningGraphVersionUnavailableError(PlanningGraphVersionNotFoundError):
    """图谱一个已提交版本都没有（`graph_version=0` 时取不到最新）。

    继承版本不存在：对调用方来说处置方式一致（先去 commit 一份图谱），
    但保留独立类型，好让日志能区分「版本号写错」与「根本还没提交过」。
    """

    code = "planning_graph_version_unavailable"


# ----------------------------------------------------------------- AI 侧


class PlanningProviderUnavailableError(PlanningError):
    """AI Provider 不可用（认证失败 / 模型下线 / 未配置密钥）。

    `retryable=True`：这类问题常常是瞬时（限流恢复、网关抖动）。但上层只会重试
    有限的几次，最终降级到纯规则生成 —— 见 `service._generate_with_ai`。
    """

    code = "planning_provider_unavailable"
    status_code = 503
    retryable = True


class PlanningProviderTimeoutError(PlanningError):
    code = "planning_provider_timeout"
    status_code = 504
    retryable = True


class PlanningAIOutputError(PlanningError):
    """模型输出结构不合规（JSON 不合法 / 缺字段 / 类型错）。

    **`retryable = False`。** 理由：`AIService` 内部已经对同一份 prompt 重试过，
    到这里说明「这份 prompt + 这个模型」稳定地吐不合规的东西。再重试只是重复
    付费。正确处置是降级到规则生成，或换模型（由人决定）。
    """

    code = "planning_ai_output_invalid"
    status_code = 502
    retryable = False


class PlanningAIOutputTruncatedError(PlanningAIOutputError):
    """输出被截断（token 上限）。处置方式与格式错误不同：要调大 `max_output_tokens`。"""

    code = "planning_ai_output_truncated"


# ----------------------------------------------------------------- 内容侧


class PlanningCoverageError(PlanningError):
    """有节点没被任何建筑认领（§4.2「不许静默遗漏」）。"""

    code = "planning_coverage_incomplete"
    status_code = 422

    def __init__(self, message: str, *, missing: list[str] | None = None) -> None:
        super().__init__(message, details={"missingNodes": missing or []})
        self.missing = missing or []


class PlanningDuplicateAssignmentError(PlanningError):
    """同一节点被两栋楼同时认领（§4.2「节点不可意外重复归属」）。"""

    code = "planning_duplicate_assignment"
    status_code = 422

    def __init__(self, message: str, *, duplicates: list[str] | None = None) -> None:
        super().__init__(message, details={"duplicateNodes": duplicates or []})
        self.duplicates = duplicates or []


class PlanningRelationError(PlanningError):
    """空间关系引用了不存在的节点/对象，或关系类型不可映射。"""

    code = "planning_relation_invalid"
    status_code = 422

    def __init__(self, message: str, *, relations: list[str] | None = None) -> None:
        super().__init__(message, details={"invalidRelations": relations or []})
        self.relations = relations or []


class PlanningValidationError(PlanningError):
    """§4.6 校验未通过。**确认草稿前必须过这道闸。**

    `issues` 结构直接来自 `ValidationReport.errors`，所以 API 层可以原样透出。
    """

    code = "planning_validation_failed"
    status_code = 422

    def __init__(self, message: str, *, issues: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message, details={"issues": issues or []})
        self.issues = issues or []


# ----------------------------------------------------------------- 持久化侧


class PlanningNotFoundError(PlanningError):
    """规划草稿不存在，或跨 owner。"""

    code = "planning_draft_not_found"
    status_code = 404


class PlanningOwnershipError(PlanningError):
    """越权。**刻意与 NotFound 分开**：草稿存在但属于别人时，看到 403 比看到 404
    更容易定位问题。与 M4.4 的「不泄漏存在性」策略不同 —— 那里图谱是公共知识，
    这里是私人在审的草稿，误判成本更高的是审核者自己。"""

    code = "planning_ownership_violation"
    status_code = 403


class PlanningStateError(PlanningError):
    """状态不允许该操作（确认一份 `generating` 的草稿、改一份 `confirmed` 的草稿）。"""

    code = "planning_invalid_state"
    status_code = 409

    def __init__(
        self, message: str, *, current_status: str = "", allowed: tuple[str, ...] = ()
    ) -> None:
        super().__init__(
            message,
            details={"currentStatus": current_status, "allowedStatuses": list(allowed)},
        )
        self.current_status = current_status
        self.allowed = allowed


class PlanningRevisionConflictError(PlanningError):
    """乐观锁：`expectedRevision` 与库里的 `revision` 不一致（有人先改了）。"""

    code = "planning_revision_conflict"
    status_code = 409

    def __init__(self, message: str, *, expected: int = 0, actual: int = 0) -> None:
        super().__init__(message, details={"expectedRevision": expected, "actualRevision": actual})
        self.expected = expected
        self.actual = actual


class PlanningVersionConflictError(PlanningError):
    """同一草稿被并发生成出两个同号蓝图版本（`UNIQUE(world_id, blueprint_version)` 撞了）。"""

    code = "planning_version_conflict"
    status_code = 409


class PlanningPersistenceError(PlanningError):
    """落库失败（连接断开 / 磁盘满 / 约束被违反但没被上面任何一类覆盖）。"""

    code = "planning_persistence_failed"
    status_code = 500
    retryable = True


# ----------------------------------------------------------------- 映射辅助


#: API 层的翻译表。放这里而不是端点上，因为「哪些异常算 5xx」是领域判断，
#: 不是路由判断；路由只负责把 `details` 塞进响应体。
STATUS_MAP: dict[type[PlanningError], int] = {
    PlanningGraphNotFoundError: 404,
    PlanningGraphVersionNotFoundError: 404,
    PlanningGraphEmptyError: 422,
    PlanningProviderUnavailableError: 503,
    PlanningProviderTimeoutError: 504,
    PlanningAIOutputError: 502,
    PlanningCoverageError: 422,
    PlanningDuplicateAssignmentError: 422,
    PlanningRelationError: 422,
    PlanningValidationError: 422,
    PlanningNotFoundError: 404,
    PlanningOwnershipError: 403,
    PlanningStateError: 409,
    PlanningRevisionConflictError: 409,
    PlanningVersionConflictError: 409,
    PlanningPersistenceError: 500,
}


__all__ = [
    "STATUS_MAP",
    "PlanningAIOutputError",
    "PlanningAIOutputTruncatedError",
    "PlanningCoverageError",
    "PlanningDuplicateAssignmentError",
    "PlanningError",
    "PlanningGraphEmptyError",
    "PlanningGraphNotFoundError",
    "PlanningGraphVersionNotFoundError",
    "PlanningGraphVersionUnavailableError",
    "PlanningNotFoundError",
    "PlanningOwnershipError",
    "PlanningPersistenceError",
    "PlanningProviderTimeoutError",
    "PlanningProviderUnavailableError",
    "PlanningRelationError",
    "PlanningRevisionConflictError",
    "PlanningStateError",
    "PlanningValidationError",
    "PlanningVersionConflictError",
]
