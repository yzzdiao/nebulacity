"""M4.4 领域异常。错误码稳定，API 层统一映射。"""
from __future__ import annotations

from typing import Any


class GraphError(Exception):
    code = "graph_error"
    status_code = 400

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class GraphNotFoundError(GraphError):
    code = "graph_not_found"
    status_code = 404


class GraphStateError(GraphError):
    code = "graph_invalid_state"
    status_code = 409


class GraphValidationError(GraphError):
    code = "graph_validation_failed"
    status_code = 422

    def __init__(self, message: str, *, issues: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message, details={"issues": issues or []})
        self.issues = issues or []


class GraphOwnershipError(GraphError):
    code = "graph_ownership_violation"
    status_code = 403


class GraphConflictError(GraphError):
    code = "graph_conflict"
    status_code = 409


class GraphVersionConflictError(GraphError):
    code = "graph_version_conflict"
    status_code = 409
