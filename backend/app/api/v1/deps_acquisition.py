"""获取引擎端点依赖装配（M4.3）。

沿用 M4.2 的 owner 契约：`X-Plan-Owner` 头，缺省 anonymous。这里不另建一套头，
JWT 落地时一处替换即可。Store/Service 是进程级单例（与 PlanDraftStore 同款），
测试用 reset_acquisition_state() 清空。
"""
from __future__ import annotations

from functools import lru_cache
from typing import Annotated

import httpx
from fastapi import Depends, Header

from app.acquisition.chunking.splitter import StructuredChunker
from app.acquisition.discovery.base import SourceDiscoveryProvider
from app.acquisition.discovery.registry import DiscoveryRegistry
from app.acquisition.evidence.extractor import EvidenceExtractor
from app.acquisition.fetching.fetcher import SourceFetcher
from app.acquisition.service import AcquisitionService
from app.acquisition.store import InMemoryAcquisitionStore
from app.acquisition.worker import AcquisitionWorker
from app.ai.services.ai_service import AIService
from app.api.v1.deps_ai import get_ai_service

ANONYMOUS_OWNER = "anonymous"
_OWNER_MAX_LEN = 64

_store = InMemoryAcquisitionStore()


def get_acquisition_owner(x_plan_owner: str | None = Header(default=None)) -> str:
    if not x_plan_owner:
        return ANONYMOUS_OWNER
    cleaned = x_plan_owner.strip()
    if not cleaned or len(cleaned) > _OWNER_MAX_LEN:
        return ANONYMOUS_OWNER
    if not cleaned.replace("-", "").replace("_", "").isalnum():
        return ANONYMOUS_OWNER
    return cleaned


@lru_cache(maxsize=1)
def _default_discovery() -> DiscoveryRegistry:
    """默认不接任何 Provider —— 当前没有真实搜索 API，显式不做伪装。"""
    return DiscoveryRegistry([])


@lru_cache(maxsize=1)
def _default_fetcher() -> SourceFetcher:
    return SourceFetcher()


@lru_cache(maxsize=1)
def _default_worker(ai_service: AIService) -> AcquisitionWorker:
    """worker 必须是进程级单例：cancel 事件注册在 worker 上，
    每次请求新建 worker 会让 /cancel 找不到正在执行任务的 Event。"""
    return AcquisitionWorker(
        _store,
        discovery=_default_discovery(),
        fetcher=_default_fetcher(),
        extractor=EvidenceExtractor(ai_service),
        chunker=StructuredChunker(),
    )


def get_acquisition_service(
    ai_service: Annotated[AIService, Depends(get_ai_service)],
) -> AcquisitionService:
    return AcquisitionService(store=_store, worker=_default_worker(ai_service))


def get_acquisition_store() -> InMemoryAcquisitionStore:
    """暴露进程级证据存储给 M4.4 —— 图谱构建要读 M4.3 的 evidence/grounding。

    这里返回的是同一个 `_store` 实例，不是副本：M4.4 只读，写仍由 M4.3 的
    worker 独占，避免两条写路径互相踩。
    """
    return _store


def reset_acquisition_state() -> None:
    _store.clear()


def register_discovery_providers(providers: list[SourceDiscoveryProvider]) -> None:
    """显式注册 Provider（测试/未来真实搜索接入点）。默认 none。"""
    _default_discovery()._providers = list(providers)


AcquisitionOwnerDep = Annotated[str, Depends(get_acquisition_owner)]
AcquisitionServiceDep = Annotated[AcquisitionService, Depends(get_acquisition_service)]


__all__ = [
    "ANONYMOUS_OWNER",
    "AcquisitionOwnerDep",
    "AcquisitionServiceDep",
    "get_acquisition_owner",
    "get_acquisition_service",
    "get_acquisition_store",
    "register_discovery_providers",
    "reset_acquisition_state",
]
