"""Source Discovery：可插拔来源发现接口。

**Mock 不是真实搜索**：`MockDiscoveryProvider.name == "mock"`，候选带 `metadata.mock=true`，
API 响应 `discovery_mode` 明示。真实 WebSearch Provider 只需实现同一 Protocol 并注册。

**模型不能指定 URL**：发现接口只接受 `goal` / `knowledge_node_id` / `preferred_focus`，
不接受 URL 列表；URL 只能来自 Provider 的候选或用户显式 `manual_urls`（后者仍过 SSRF 校验）。
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.acquisition.schemas import SourceCandidateSchema


@runtime_checkable
class SourceDiscoveryProvider(Protocol):
    name: str

    def discover(
        self,
        *,
        goal: str,
        knowledge_node_id: str | None = None,
        preferred_focus: str | None = None,
    ) -> list[SourceCandidateSchema]: ...


class MockDiscoveryProvider:
    """固定候选集，用于自动化测试。带 source_type='mock' 与 mock 标记。"""

    name = "mock"

    def __init__(self, candidates: list[SourceCandidateSchema] | None = None) -> None:
        self._candidates = candidates or []

    def discover(
        self,
        *,
        goal: str,
        knowledge_node_id: str | None = None,
        preferred_focus: str | None = None,
    ) -> list[SourceCandidateSchema]:
        result: list[SourceCandidateSchema] = []
        for c in self._candidates:
            payload = c.model_dump()
            payload["source_type"] = "mock"
            payload["metadata"] = {**c.metadata, "mock": True, "goal": goal[:200]}
            result.append(SourceCandidateSchema.model_validate(payload))
        return result


__all__ = ["MockDiscoveryProvider", "SourceDiscoveryProvider"]
