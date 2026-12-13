"""M5.6 异常族。与 learning/exceptions.py 同形态，端点层统一 _translate。"""
from __future__ import annotations

from typing import Any


class EvolutionError(Exception):
    code = "EVOLUTION_ERROR"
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


class EvolutionNotFoundError(EvolutionError):
    code = "EVOLUTION_NOT_FOUND"
    status_code = 404


class EvolutionVersionConflictError(EvolutionError):
    """CAS 失败：base_version 与当前版本不符。"""
    code = "EVOLUTION_VERSION_CONFLICT"
    status_code = 409


class EvolutionStateError(EvolutionError):
    code = "EVOLUTION_INVALID_STATE"
    status_code = 409


class EvolutionValidationError(EvolutionError):
    code = "EVOLUTION_INVALID_PLAN"
    status_code = 422

    def __init__(self, message: str, *, issues: list[str] | None = None) -> None:
        super().__init__(message, details={"issues": list(issues or [])})
        self.issues = list(issues or [])


class EvolutionSourceError(EvolutionError):
    """上游依赖（图谱版本、蓝图、布局、学习进度）不可用。"""
    code = "EVOLUTION_SOURCE_UNAVAILABLE"
    status_code = 424


class EvolutionPersistenceError(EvolutionError):
    code = "EVOLUTION_PERSISTENCE_FAILED"
    status_code = 500
    retryable = True


__all__ = [
    "EvolutionError", "EvolutionNotFoundError", "EvolutionVersionConflictError",
    "EvolutionStateError", "EvolutionValidationError", "EvolutionSourceError",
    "EvolutionPersistenceError",
]
