"""AI Playground 请求/响应 Schema（M4.1）。

为什么请求体要显式限制每段长度：
Playground 是唯一「客户端能把任意文本送进模型」的入口，生产误开时就是成本外泄
点。三层限制（Pydantic max_length / AIService._precheck / 路由级 schema 白名单）
互相冗余，任何一层单独失效都不至于直接放行超长请求。

为什么 `response_schema` 是字符串名字而不是 JSON Schema 对象：
见 `app/ai/schemas/common.py` 的白名单说明——不给客户端提交结构的权力，就没有
SSRF / 任意类型加载 / 提示词注入面的问题。
"""
from __future__ import annotations

from pydantic import Field

from app.schemas._base import CamelModel

# 与 AIService 的常量保持一致（路由层先挡一次，避免 12k 字符进到 service 才拒）。
_MAX_USER_PROMPT = 12_000
_MAX_SYSTEM_PROMPT = 4_000


class PlaygroundRequest(CamelModel):
    """POST /api/v1/ai/playground 的请求体。"""

    user_prompt: str = Field(min_length=1, max_length=_MAX_USER_PROMPT)
    system_prompt: str = Field(default="", max_length=_MAX_SYSTEM_PROMPT)
    # 服务端白名单里的名字，默认给出演示用的计划草案结构。
    response_schema: str = Field(default="KnowledgePlanDraft", max_length=64)
    # 可选；非空时必须在服务端允许列表内（AIService 会复核一次）。
    model: str | None = Field(default=None, max_length=128)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_output_tokens: int | None = Field(default=None, ge=1, le=8192)


class PlaygroundResponse(CamelModel):
    """响应体直接复用通用 AIResult（见 app/ai/schemas/base.py）。

    这里只做类型别名而不重新定义字段：Playground 与未来业务端点的返回形状必须
    完全一致，否则前端要维护两套解析。
    """

    # 实际字段由 API 层的 AIResult[...] 动态提供；此模型仅用于 OpenAPI 描述占位。
    schema_name: str


__all__ = ["PlaygroundRequest", "PlaygroundResponse"]
