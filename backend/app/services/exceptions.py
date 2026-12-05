"""业务异常：Service 层抛出，Controller 层翻译成 HTTP 状态。

这样 Service 不依赖 FastAPI / HTTP 状态码，可独立单测。
"""
from __future__ import annotations


class NotFoundError(Exception):
    """资源不存在：Controller 会翻译为 404。"""

    def __init__(self, resource: str, identifier: str) -> None:
        self.resource = resource
        self.identifier = identifier
        super().__init__(f"{resource} '{identifier}' not found")
