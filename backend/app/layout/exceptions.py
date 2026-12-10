"""M5.3 布局层领域异常。

与 M5.2 异常刻意分开：`PlanningError` 表达「规划意图有问题」，这里表达
「空间结果算不出来 / 存不下来 / 版本对不上」。前端据此能区分「回去改草稿」
和「换个配置重试」。
"""
from __future__ import annotations

from typing import Any


class LayoutError(Exception):
    code = "layout_error"
    status_code = 400
    retryable = False

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class LayoutNotFoundError(LayoutError):
    code = "layout_not_found"
    status_code = 404


class LayoutOwnershipError(LayoutError):
    """跨 owner 访问一律 404 由 API 层决定；这里仍保留 403 供内部调用区分。"""

    code = "layout_ownership_violation"
    status_code = 403


class LayoutStateError(LayoutError):
    code = "layout_invalid_state"
    status_code = 409


class LayoutVersionConflictError(LayoutError):
    code = "layout_version_conflict"
    status_code = 409


class LayoutValidationError(LayoutError):
    code = "layout_validation_failed"
    status_code = 422

    def __init__(self, message: str, *, issues: list[Any] | None = None) -> None:
        super().__init__(message)
        self.issues = issues or []
        self.details = {"issues": self.issues}


class LayoutPersistenceError(LayoutError):
    code = "layout_persistence_failed"
    status_code = 500
    retryable = True


__all__ = [
    "LayoutError",
    "LayoutNotFoundError",
    "LayoutOwnershipError",
    "LayoutPersistenceError",
    "LayoutStateError",
    "LayoutValidationError",
    "LayoutVersionConflictError",
]
