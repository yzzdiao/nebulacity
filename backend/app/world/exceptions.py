"""M5.1 世界层领域异常。错误码稳定，API 层统一映射（与 M4.4 同款结构）。"""
from __future__ import annotations

from typing import Any


class WorldError(Exception):
    code = "world_error"
    status_code = 400

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class WorldNotFoundError(WorldError):
    """世界 / 蓝图版本不存在，或跨 owner（不区分，不泄漏存在性）。"""

    code = "world_not_found"
    status_code = 404


class WorldStateError(WorldError):
    """非法状态流转（如对 archived 世界生成新版本）。"""

    code = "world_invalid_state"
    status_code = 409


class WorldValidationError(WorldError):
    """生成输入不可用（图谱版本缺失、节点为空、配置非法）。"""

    code = "world_validation_failed"
    status_code = 422

    def __init__(self, message: str, *, issues: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message, details={"issues": issues or []})
        self.issues = issues or []


class WorldOwnershipError(WorldError):
    code = "world_ownership_violation"
    status_code = 403


class WorldVersionConflictError(WorldError):
    """并发生成同一 world 的同一版本号。"""

    code = "world_version_conflict"
    status_code = 409


__all__ = [
    "WorldError",
    "WorldNotFoundError",
    "WorldOwnershipError",
    "WorldStateError",
    "WorldValidationError",
    "WorldVersionConflictError",
]
