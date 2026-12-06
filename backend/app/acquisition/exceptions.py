"""M4.3 知识获取的分层异常。

三类失败必须可分派（任务书 §11/§12）：
- 输入/业务校验 → 422（PlanValidationError 同款风格）
- 生命周期/隔离 → 404 / 409
- 能力未实现 → 501
- 抓取失败 → 记录到 Source.fetch_error，不抛到 API（失败是数据，不是异常）
"""
from __future__ import annotations

from typing import Any, Literal

FailureKind = Literal["network", "policy", "parse", "model", "validation"]


class AcquisitionError(Exception):
    """所有获取相关异常的基类。"""


class AcquisitionValidationError(AcquisitionError):
    """输入或业务校验失败。422。"""

    def __init__(self, message: str, *, issues: list[dict[str, Any]] | None = None) -> None:
        self.message = message
        self.issues = issues or []
        super().__init__(message)


class AcquisitionStateError(AcquisitionError):
    """非法任务状态转换。409。"""

    def __init__(self, message: str, *, current_status: str = "") -> None:
        self.message = message
        self.current_status = current_status
        super().__init__(message)


class AcquisitionNotFoundError(AcquisitionError):
    """资源不存在或不属于当前 owner。404。

    两者同一响应，防 ID 枚举。
    """

    def __init__(self, resource: str, identifier: str) -> None:
        self.resource = resource
        self.identifier = identifier
        super().__init__(f"{resource} '{identifier}' not found")


class AcquisitionConflictError(AcquisitionError):
    """幂等键冲突等。409。"""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class ParserUnavailableError(AcquisitionError):
    """文件类型已识别但解析器未安装。501。"""

    def __init__(self, file_type: str, reason: str = "") -> None:
        self.file_type = file_type
        self.reason = reason
        super().__init__(
            f"no parser installed for {file_type!r}"
            + (f": {reason}" if reason else "")
        )


class SSRFBlockedError(AcquisitionError):
    """URL 命中 SSRF 策略。记录到 fetch_error，不直接抛到 API。"""

    def __init__(self, url: str, reason: str) -> None:
        self.url = url
        self.reason = reason
        super().__init__(f"blocked URL {url!r}: {reason}")


class FetchError(AcquisitionError):
    """抓取失败（超时/状态码/大小/编码）。记录到 fetch_error。"""

    def __init__(
        self,
        message: str,
        *,
        code: str = "fetch_failed",
        kind: FailureKind = "network",
    ) -> None:
        self.message = message
        self.code = code
        self.kind = kind
        super().__init__(message)


__all__ = [
    "AcquisitionConflictError",
    "AcquisitionError",
    "AcquisitionNotFoundError",
    "AcquisitionStateError",
    "AcquisitionValidationError",
    "FetchError",
    "ParserUnavailableError",
    "SSRFBlockedError",
]
