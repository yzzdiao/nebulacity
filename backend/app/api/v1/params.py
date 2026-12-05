"""路径参数类型：把「标识符格式」和「资源是否存在」区分成 422 与 404。

为什么值得单独抽出来：如果路径参数一律用裸 str，那么 /districts/BAD!!ID
会走到 Repository 查询、再返回 404「district not found」——语义上是错的，
客户端拼错参数和请求了不存在的资源是两类问题，前者应该 422 并指出格式。
这个约束也让 OpenAPI 文档里带上 pattern，前端可以据此做即时校验。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Path

# 资源标识符统一为 slug：允许字母、数字、下划线与连字符，长度 1..64。
IdentifierPath = Annotated[
    str,
    Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
]
