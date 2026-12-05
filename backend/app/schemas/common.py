"""统一 API 响应包装与错误 Schema。"""
from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    """所有成功响应统一为 {code, message, data}，前端只需一处解包。"""

    code: int = 0
    message: str = "ok"
    data: T


class ErrorPayload(BaseModel):
    """错误响应体：code 为业务错误码，message 可直接展示。"""

    code: int
    message: str


class ErrorResponse(BaseModel):
    """与非 2xx HTTPException 对应的响应 Schema。"""

    detail: ErrorPayload


class RootResponse(BaseModel):
    """根路径提示：显式 Schema，避免用无约束 dict 代替契约。"""

    message: str
    docs: str
    api: str
