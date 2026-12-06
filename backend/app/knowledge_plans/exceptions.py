"""M4.2 知识计划生成的三类失败，刻意分开定义。

任务书 §7 要求「区分模型错误、解析错误和业务校验错误」。三者混成一个
`PlanError` 会出现两种坏结果：①前端无法判断该「重试」还是该「改输入」；
②日志里只剩一句“生成失败”，事后无法定位是模型答歪了还是我们校验过严。

分层对应关系：

| 类别 | 异常 | 来源 | HTTP |
|---|---|---|---|
| 模型/解析 | `PlanGenerationError`（kind=model/parse/timeout/refusal） | M4.1 AIService 的 AIResult | 200 + status=failed |
| 业务校验 | `PlanValidationError`（带逐条 issues） | `validation.py` | 422 |
| 生命周期 | `PlanNotFoundError` / `PlanStateError` | `service.py` | 404 / 409 |

为什么生成失败走 200 而不是 5xx：与 M4.1 Playground 一致 —— 这是一次
「有效请求的失败结果」，前端要拿 errorCode 做分支（提示重试 / 引导改目标），
而 500 只会让前端当成网络故障。
"""
from __future__ import annotations

from typing import Any, Literal

# 失败归因。前三个来自模型侧，最后一个来自我们自己的校验。
FailureKind = Literal["model", "parse", "timeout", "business"]


class PlanError(Exception):
    """所有计划相关异常的基类，便于上层一次 catch。"""


class PlanGenerationError(PlanError):
    """模型侧失败：调用失败 / 超时 / 输出无法解析。

    这里不再细分异常类型（M4.1 已有一整套），只保留归因 + 可展示消息 +
    原始错误码，避免上层要 import 十几个异常类。
    """

    def __init__(
        self,
        message: str,
        *,
        kind: FailureKind = "model",
        code: str = "ai_provider_error",
        stage: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        self.kind: FailureKind = kind
        self.code = code
        self.stage = stage
        self.details = details or {}
        self.message = message
        super().__init__(message)


class PlanIssueItem(dict):
    """一条校验问题：`{"code": "...", "path": "nodes[2].id", "message": "..."}`。

    继承 dict 而不是另建模型：它只会被塞进响应体的 `validationIssues`，
    前端按字段名读，不需要再经过一层模型校验。
    """


class PlanValidationError(PlanError):
    """业务校验失败：结构合法但语义不成立（悬空引用、环、顺序倒置…）。

    `issues` 必须逐条给出，不能只给一句「校验失败」——调用方（前端或
    调试者）需要知道改哪一处。
    """

    def __init__(self, issues: list[dict[str, Any]], *, stage: str = "validate") -> None:
        self.issues = issues
        self.stage = stage
        first = issues[0]["message"] if issues else "plan validation failed"
        self.message = f"plan validation failed ({len(issues)} issue(s)): {first}"
        super().__init__(self.message)

    @property
    def codes(self) -> list[str]:
        return [str(item.get("code", "")) for item in self.issues]


class PlanNotFoundError(PlanError):
    """草稿不存在，或不属于当前 owner。

    两种情况刻意共用 404：区分开就等于告诉攻击者「这个 id 存在但不是你的」，
    等于可枚举的 ID 探针。数据隔离与不可枚举在这里是同一件事。
    """

    def __init__(self, draft_id: str) -> None:
        self.draft_id = draft_id
        self.message = f"knowledge plan draft '{draft_id}' not found"
        super().__init__(self.message)


class PlanStateError(PlanError):
    """状态机不允许的操作（已确认再改、重复确认）。"""

    def __init__(self, message: str, *, current_status: str = "") -> None:
        self.message = message
        self.current_status = current_status
        super().__init__(message)


class PlanMaterializationUnavailable(PlanError):
    """落库通道尚未接线（§6 的 materialize 分支）。

    单独一个异常而不是复用 `PlanStateError`：这是「能力未实现」，不是「状态不对」。
    混用会让前端把「服务端还没做」误报成「你操作错了」，用户会去反复重试。
    映射到 501，语义准确。
    """

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


__all__ = [
    "FailureKind",
    "PlanError",
    "PlanGenerationError",
    "PlanIssueItem",
    "PlanMaterializationUnavailable",
    "PlanNotFoundError",
    "PlanStateError",
    "PlanValidationError",
]
