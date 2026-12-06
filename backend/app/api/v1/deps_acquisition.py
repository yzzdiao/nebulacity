"""获取引擎端点依赖装配（M4.3 / M4.5.2）。

沿用 M4.2 的 owner 契约：`X-Plan-Owner` 头，缺省 anonymous。这里不另建一套头，
JWT 落地时一处替换即可。

**M4.5.2 起的存储选择**：`REPOSITORY_BACKEND=postgres` 时用 `PgAcquisitionStore`
（Job/Source/Chunk/Evidence/Grounding 全部落 PG，重启后可恢复）；否则仍用进程内的
`InMemoryAcquisitionStore`（单测与明确 Mock 场景）。两者共用 `AcquisitionStorePort`
协议，Worker 与 Service 都只依赖协议。

**worker 为什么必须进程级单例**：取消事件注册在 worker 实例上（`_cancel_events`），
每次请求新建 worker 会让 `/cancel` 找不到正在执行任务的 Event，一路 409。
所以这里按「存储实例」做缓存键，而不是每次现建。

**启动恢复**：`recover_jobs()` 在 lifespan 里调用，把 `status='running'` 的孤儿任务
（进程崩溃/重启遗留）标成 failed 并给出可重试原因，`pending` 的重新调度。
"""
from __future__ import annotations

import asyncio
import logging
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header

from app.acquisition.chunking.splitter import StructuredChunker
from app.acquisition.discovery.base import SourceDiscoveryProvider
from app.acquisition.discovery.registry import DiscoveryRegistry
from app.acquisition.evidence.extractor import EvidenceExtractor
from app.acquisition.fetching.fetcher import SourceFetcher
from app.acquisition.pg_store import PgAcquisitionStore
from app.acquisition.service import AcquisitionService
from app.acquisition.store import AcquisitionStorePort, InMemoryAcquisitionStore
from app.acquisition.worker import AcquisitionWorker
from app.ai.services.ai_service import AIService
from app.api.v1.deps import _use_postgres
from app.api.v1.deps_ai import get_ai_service
from app.api.v1.deps_owner import AuthHeader, OwnerHeader, _provider, resolve_identity

logger = logging.getLogger(__name__)

ANONYMOUS_OWNER = "anonymous"
_OWNER_MAX_LEN = 64

# 进程级内存存储（Mock 后端）。
_store = InMemoryAcquisitionStore()


def get_acquisition_owner(
    authorization: AuthHeader = None,
    x_plan_owner: OwnerHeader = None,
) -> str:
    """从请求头取 owner（M4.5.5 起统一委托给 deps_owner）。"""
    return resolve_identity(_provider(), authorization, x_plan_owner).owner


@lru_cache(maxsize=1)
def _pg_store() -> PgAcquisitionStore:
    """PG 版单例：内部持 session_factory，每个方法开自己的短事务。

    不能塞进请求级 Session —— worker 的一次 run 要跑几十秒、跨多个阶段写库，
    包在一个事务里会长期占住连接与行锁。
    """
    return PgAcquisitionStore()


@lru_cache(maxsize=1)
def _default_discovery() -> DiscoveryRegistry:
    """默认不接任何 Provider —— 当前没有真实搜索 API，显式不做伪装。"""
    return DiscoveryRegistry([])


@lru_cache(maxsize=1)
def _default_fetcher() -> SourceFetcher:
    return SourceFetcher()


@lru_cache(maxsize=1)
def _default_worker(ai_service: AIService) -> AcquisitionWorker:
    """worker 必须是进程级单例：cancel 事件注册在 worker 上，见模块文档。"""
    return AcquisitionWorker(
        get_acquisition_store(),
        discovery=_default_discovery(),
        fetcher=_default_fetcher(),
        extractor=EvidenceExtractor(ai_service),
        chunker=StructuredChunker(),
    )


def get_acquisition_store() -> AcquisitionStorePort:
    """当前后端的获取存储。

    M4.4 的图谱构建要读这里的 evidence/grounding。返回只读用的同一实例，
    写仍由 M4.3 的 worker 独占，避免两条写路径互相踩。
    """
    if _use_postgres():
        return _pg_store()
    return _store


def get_acquisition_service(
    ai_service: Annotated[AIService, Depends(get_ai_service)],
) -> AcquisitionService:
    return AcquisitionService(store=get_acquisition_store(), worker=_default_worker(ai_service))


def reset_acquisition_state() -> None:
    """测试钩子：清内存存储。生产不调用。"""
    _store.clear()


def register_discovery_providers(providers: list[SourceDiscoveryProvider]) -> None:
    """显式注册 Provider（测试/未来真实搜索接入点）。默认 none。"""
    _default_discovery()._providers = list(providers)


def _run_recovery() -> dict[str, int]:
    """同步部分：把孤儿 running 任务收成 failed，返回计数。

    为什么 `running` 一律判为孤儿：M4.5 是单进程 + 后台 asyncio 任务模型，
    进程重启后没有任何活动任务能对应上 DB 里遗留的 running 行。留着它会让
    「任务卡在进行中」永远不结束，用户既看不到失败也拿不到重试入口。
    """
    store = get_acquisition_store()
    stats = {"pending": 0, "running": 0}
    for job in store.list_orphan_jobs(limit=500):
        if str(job.status) == "running":
            store.transition(
                job.slug,
                status="failed",
                stage=job.stage,
                error_code="process_restarted",
                error_message="服务重启，未完成的任务已中止；可调用 retry 重新执行",
            )
            stats["running"] += 1
        elif str(job.status) == "pending":
            stats["pending"] += 1
    return stats


def recover_jobs() -> dict[str, int]:
    """启动恢复入口（lifespan 调用）。

    只做「把不可能再前进的任务收尾 + 统计可重调度任务」，**不自动重跑** pending：
    重启瞬间批量重跑会把外呼配额一次打光，而用户可能根本没在看结果。保留 pending
    状态与 retry 端点，让重跑是一次显式动作。
    """
    try:
        stats = _run_recovery()
    except Exception as exc:  # 恢复失败不能拖垮启动
        logger.warning("acquisition recovery skipped: %s", exc)
        return {"pending": 0, "running": 0, "error": 1}
    if stats["running"]:
        logger.info("acquisition recovery: %s orphan job(s) marked failed", stats["running"])
    return stats


AcquisitionOwnerDep = Annotated[str, Depends(get_acquisition_owner)]
AcquisitionServiceDep = Annotated[AcquisitionService, Depends(get_acquisition_service)]


__all__ = [
    "ANONYMOUS_OWNER",
    "AcquisitionOwnerDep",
    "AcquisitionServiceDep",
    "get_acquisition_owner",
    "get_acquisition_service",
    "get_acquisition_store",
    "recover_jobs",
    "register_discovery_providers",
    "reset_acquisition_state",
]
