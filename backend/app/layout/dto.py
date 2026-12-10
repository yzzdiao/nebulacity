"""M5.3 对外请求/响应 DTO。

与内部 `SpatialLayoutResult` 刻意分开：内部契约允许频繁演进（加碰撞项、加指标），
API DTO 只暴露 M5.4 真正需要的字段。前端/下游永远拿 camelCase（`CamelModel`），
后端内部保持 snake_case。
"""
from __future__ import annotations

from typing import Any

from pydantic import Field, field_validator

from app.layout.schemas import AlgorithmConfig, SpatialLayoutResult
from app.schemas._base import CamelModel
from app.world_planning.schemas import ValidationReport


class GenerateLayoutRequest(CamelModel):
    draft_id: str = Field(min_length=1, description="M5.2 规划草稿 slug")
    world_id: str = Field(default="", description="目标世界 slug；空 = 沿用草稿的 worldId")
    config: AlgorithmConfig = Field(default_factory=AlgorithmConfig)
    previous_layout_id: str = Field(default="", description="增量基线；空 = 全量重建")
    idempotency_key: str | None = Field(default=None, max_length=128)
    regenerate: bool = Field(default=False, description="true = 强制新版本，忽略同指纹复用")

    @field_validator("draft_id")
    @classmethod
    def _draft(cls, value: str) -> str:
        if not value.startswith("wp-"):
            raise ValueError("draftId must start with 'wp-'")
        return value


class LayoutSummary(CamelModel):
    layout_id: str
    world_id: str
    graph_id: str
    graph_version: int
    layout_version: int
    algorithm_version: str
    config_signature: str
    input_fingerprint: str
    checksum: str
    status: str
    district_count: int
    building_count: int
    route_count: int
    collision_count: int
    created_at: str = ""
    updated_at: str = ""


class LayoutDiffDTO(CamelModel):
    added: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    kept: int = 0
    reshaped: list[str] = Field(default_factory=list)
    moved: list[dict[str, Any]] = Field(default_factory=list)
    stable_id_reuse_rate: float = 1.0


class LayoutDetail(CamelModel):
    summary: LayoutSummary
    layout: SpatialLayoutResult
    validation: ValidationReport
    diff: LayoutDiffDTO = Field(default_factory=LayoutDiffDTO)


class GenerateLayoutResponse(CamelModel):
    layout: LayoutSummary
    detail: LayoutDetail
    reused: bool = False
    stored: bool = False


class LayoutVerifyResponse(CamelModel):
    layout_id: str
    valid: bool
    checksum_match: bool
    issues: list[str] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)


class LayoutStatusResponse(CamelModel):
    layout_id: str
    status: str
    layout_version: int
    latest_version: int
    stale: bool
    graph_version: int
    latest_graph_version: int
    next_actions: list[str] = Field(default_factory=list)


__all__ = [
    "GenerateLayoutRequest",
    "GenerateLayoutResponse",
    "LayoutDetail",
    "LayoutDiffDTO",
    "LayoutStatusResponse",
    "LayoutSummary",
    "LayoutVerifyResponse",
]
