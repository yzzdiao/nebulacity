"""业务示例 Schema（M4.1）：Playground 可用的白名单结构。

为什么白名单放在服务端而不是让客户端传 JSON Schema：
客户端传 schema 会让后端变成「任意提示词 + 任意结构的代理」，既无法审计，
也让 Playground 在生产误开时变成开放网关。白名单做法的代价是新增结构要改代码，
但本项目本阶段只需要一个可验证的演示结构，代价可接受。

`KnowledgePlanDraft` 刻意贴合 M5 的路线：title / description / nodes 三段正好是
「一个学习计划草案」，字段约束（长度、枚举、条数）都写在 Schema 里，这样
「模型输出合格与否」的判据不散落在提示词里。
"""
from __future__ import annotations

from enum import Enum

from pydantic import Field, field_validator

from app.schemas._base import CamelModel


class NodeType(str, Enum):
    """节点类型。用 str 枚举让 JSON 里是 `"foundation"` 而不是 `1`。"""

    FOUNDATION = "foundation"
    CONCEPT = "concept"
    APPLICATION = "application"
    PRACTICE = "practice"


class KnowledgeNodeDraft(CamelModel):
    """一个知识节点草案。

    约束理由：name 太短没有信息量（<2 字符），太长说明模型在写句子而不是命名；
    nodes 数量上限 20 防止一次生成过多导致 3D 场景与审核界面过载。
    """

    name: str = Field(min_length=2, max_length=60)
    type: NodeType
    description: str = Field(min_length=1, max_length=400)

    @field_validator("name", "description")
    @classmethod
    def _strip(cls, value: str) -> str:
        """去掉首尾空白；纯空白内容直接判失败，避免"看起来有值"的空字段。"""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned


class KnowledgePlanDraft(CamelModel):
    """学习计划草案：Playground 的默认测试结构。"""

    title: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=600)
    nodes: list[KnowledgeNodeDraft] = Field(min_length=1, max_length=20)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned


# Playground 的白名单：key 是客户端提交的 schema 名，value 是 (模型类, 说明)。
# 只有注册在这里的结构才允许被请求，客户端永远不能提交任意 Python 类型。
SCHEMA_REGISTRY: dict[str, type[CamelModel]] = {
    "KnowledgePlanDraft": KnowledgePlanDraft,
    "KnowledgeNodeDraft": KnowledgeNodeDraft,
}


def resolve_schema(name: str) -> type[CamelModel]:
    """按名取白名单 Schema；未注册的名字抛 KeyError（由调用方翻译成 400）。"""
    try:
        return SCHEMA_REGISTRY[name]
    except KeyError as exc:
        allowed = ", ".join(sorted(SCHEMA_REGISTRY))
        raise KeyError(f"unknown response_schema: {name}; allowed: {allowed}") from exc


__all__ = [
    "KnowledgeNodeDraft",
    "KnowledgePlanDraft",
    "NodeType",
    "SCHEMA_REGISTRY",
    "resolve_schema",
]
