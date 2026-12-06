"""来源注册表：去重 + 分类 + 按可配置优先级排序。"""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from app.acquisition.config import source_priority
from app.acquisition.discovery.base import SourceDiscoveryProvider
from app.acquisition.schemas import SourceCandidateSchema, SourceType


def normalize_url(url: str) -> str:
    """URL 去重键：去 fragment、统一 host 小写、保留 query（不同 query 是不同页面）。"""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    netloc = host
    if parts.port:
        netloc = f"{host}:{parts.port}"
    if parts.username or parts.password:
        netloc = f"{parts.username}@{netloc}"
    return urlunsplit((parts.scheme.lower(), netloc, parts.path, parts.query, ""))


def classify_source(url: str, declared: str = "web_search") -> tuple[SourceType, str]:
    """按 domain 规则分类。返回 (类型, 原因)——原因必须可审核。"""
    host = (urlsplit(url).hostname or "").lower()
    if host.endswith((".gov", ".gov.cn")):
        return "official_docs", f"government domain {host}"
    if host.endswith((".edu", ".edu.cn")) or host in {"arxiv.org", "acm.org", "ieee.org"}:
        return "academic", f"academic domain {host}"
    if host in {"docs.python.org", "fastapi.tiangolo.com", "developer.mozilla.org"}:
        return "official_docs", f"known official documentation domain {host}"
    if host in {"github.com", "stackoverflow.com"}:
        return "web_search", f"known technical community domain {host}"
    if declared == "mock":
        return "mock", "declared by mock discovery provider"
    return "web_search", f"no special rule for {host or 'empty host'}"


class DiscoveryRegistry:
    """Provider 注册表 + 结果归并。"""

    def __init__(self, providers: list[SourceDiscoveryProvider] | None = None) -> None:
        self._providers = providers or []
        self._manual_urls: list[str] = []

    def add_provider(self, provider: SourceDiscoveryProvider) -> None:
        self._providers.append(provider)

    def add_manual_urls(self, urls: list[str]) -> None:
        self._manual_urls.extend(urls)

    @property
    def mode(self) -> str:
        return ",".join(p.name for p in self._providers) if self._providers else "none"

    def discover(
        self,
        *,
        goal: str,
        knowledge_node_id: str | None = None,
        preferred_focus: str | None = None,
    ) -> list[SourceCandidateSchema]:
        discovered_at = datetime.now(timezone.utc)
        seen: dict[str, SourceCandidateSchema] = {}
        duplicates = 0

        for provider in self._providers:
            for candidate in provider.discover(
                goal=goal, knowledge_node_id=knowledge_node_id, preferred_focus=preferred_focus
            ):
                key = normalize_url(candidate.url)
                if key in seen:
                    duplicates += 1
                    continue
                source_type, reason = classify_source(candidate.url, candidate.source_type)
                data = candidate.model_dump()
                data.update(
                    {
                        "source_type": source_type,
                        "discovered_at": candidate.discovered_at or discovered_at,
                        "metadata": {
                            **candidate.metadata,
                            "normalised_url": key,
                            "classification_reason": reason,
                            "discovery_provider": provider.name,
                            "duplicates_skipped": duplicates,
                        },
                    }
                )
                seen[key] = SourceCandidateSchema.model_validate(data)

        for raw in self._manual_urls:
            key = normalize_url(raw)
            if key in seen:
                duplicates += 1
                continue
            source_type, reason = classify_source(raw, "manual_url")
            seen[key] = SourceCandidateSchema(
                title=raw,
                url=raw,
                domain=(urlsplit(raw).hostname or "").lower(),
                snippet="manually supplied by user",
                discovered_at=discovered_at,
                source_type="manual_url",
                metadata={
                    "normalised_url": key,
                    "classification_reason": reason,
                    "discovery_provider": "manual",
                    "duplicates_skipped": duplicates,
                },
            )

        ordered = sorted(
            seen.values(),
            key=lambda c: (-source_priority(c.source_type), c.url),
        )
        for c in ordered:
            c.metadata["duplicates_skipped"] = duplicates
        return ordered


__all__ = ["DiscoveryRegistry", "classify_source", "normalize_url"]
