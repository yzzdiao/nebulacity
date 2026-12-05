"""Schema 公共基类：统一 camelCase 别名策略，与前端类型契约逐字段对齐。

- 代码内部使用 Python 惯用的 snake_case；
- 序列化到 HTTP 时输出前端惯用的 camelCase；
- populate_by_name=True 让 Repository 既能用别名也能用字段名构造对象。
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )
