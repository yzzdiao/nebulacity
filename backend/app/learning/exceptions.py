"""M5.5 异常族。与 `layout/exceptions.py` 同一形态：类属性声明 code/status。

端点层统一 `_translate()` 把异常转成 `errorCode` 响应，不在业务层拼 HTTP 细节。
"""
from __future__ import annotations

from typing import Any


class LearningError(Exception):
    """基类。子类必须覆盖 `code` / `status_code`。"""

    code = "LEARNING_ERROR"
    status_code = 500
    retryable = False

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def payload(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "errorCode": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.details:
            body["details"] = self.details
        return body


class LearningNotFoundError(LearningError):
    code = "LEARNING_NOT_FOUND"
    status_code = 404


class LearningOwnershipError(LearningError):
    code = "LEARNING_FORBIDDEN"
    status_code = 403


class LearningStateError(LearningError):
    """状态不允许当前操作，例如对未生成的题答题。"""

    code = "LEARNING_INVALID_STATE"
    status_code = 409


class LearningVersionConflictError(LearningError):
    code = "LEARNING_VERSION_CONFLICT"
    status_code = 409


class LearningValidationError(LearningError):
    """入参或内容校验失败。`details["issues"]` 存逐条问题。"""

    code = "LEARNING_INVALID_INPUT"
    status_code = 422

    def __init__(
        self, message: str, *, issues: list[str] | None = None
    ) -> None:
        super().__init__(message, details={"issues": list(issues or [])})
        self.issues = list(issues or [])


class LearningGradingError(LearningError):
    """评分链路失败。可重试 —— 题目与答案都已落库，重试只补评分。"""

    code = "LEARNING_GRADING_FAILED"
    status_code = 502
    retryable = True


class LearningPersistenceError(LearningError):
    code = "LEARNING_PERSISTENCE_FAILED"
    status_code = 500
    retryable = True


class LearningSourceError(LearningError):
    """上游依赖（布局、草稿、图谱）不可用或缺少必要数据。"""

    code = "LEARNING_SOURCE_UNAVAILABLE"
    status_code = 424


__all__ = [
    "LearningError",
    "LearningNotFoundError",
    "LearningOwnershipError",
    "LearningStateError",
    "LearningVersionConflictError",
    "LearningValidationError",
    "LearningGradingError",
    "LearningPersistenceError",
    "LearningSourceError",
]
