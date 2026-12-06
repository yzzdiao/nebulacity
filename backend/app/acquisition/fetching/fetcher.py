"""Source Fetching：httpx 流式抓取 + 手动重定向 + SSRF 复核 + 大小/类型/编码限制。"""
from __future__ import annotations

import codecs
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from app.acquisition.config import (
    DEFAULT_CONNECT_TIMEOUT,
    DEFAULT_MAX_FETCH_BYTES,
    DEFAULT_MAX_REDIRECTS,
    DEFAULT_READ_TIMEOUT,
)
from app.acquisition.exceptions import FetchError, SSRFBlockedError
from app.acquisition.fetching.html_extract import extract_html
from app.acquisition.fetching.url_guard import UrlPolicy, check_redirect, validate_url
from app.acquisition.schemas import FetchResultSchema

ALLOWED_CONTENT_TYPES = frozenset(
    {"text/html", "application/xhtml+xml", "text/plain", "text/markdown", "text/x-markdown"}
)
_CHARSET_RE = re.compile(r"charset\s*=\s*[\"']?\s*([\w.-]+)", re.I)
_META_CHARSET_RE = re.compile(rb"<meta[^>]+charset\s*=\s*[\"']?\s*([\w.-]+)", re.I)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _decode(data: bytes, content_type: str) -> tuple[str, str]:
    """编码链：Content-Type charset → HTML meta charset → UTF-8 → latin-1 兜底。"""
    charset = ""
    m = _CHARSET_RE.search(content_type)
    if m:
        charset = m.group(1).strip()
    if not charset:
        m2 = _META_CHARSET_RE.search(data[:2048])
        if m2:
            charset = m2.group(1).decode("ascii", errors="ignore").strip()
    candidates = [charset] if charset else []
    candidates += ["utf-8", "latin-1"]
    for name in candidates:
        try:
            codecs.lookup(name)
            return data.decode(name, errors="strict"), name
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("utf-8", errors="replace"), "utf-8(replace)"


class SourceFetcher:
    """可注入 transport 与 policy，便于测试不依赖真实网络。"""

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        policy: UrlPolicy | None = None,
        max_bytes: int = DEFAULT_MAX_FETCH_BYTES,
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        read_timeout: float = DEFAULT_READ_TIMEOUT,
    ) -> None:
        self._transport = transport
        self._policy = policy or UrlPolicy()
        self._max_bytes = max_bytes
        self._max_redirects = max_redirects
        self._client = httpx.Client(
            transport=transport,
            follow_redirects=False,  # 必须：每一跳都要重新做 SSRF 判定
            timeout=httpx.Timeout(
                connect=connect_timeout,
                read=read_timeout,
                write=read_timeout,
                pool=connect_timeout,
            ),
            headers={"User-Agent": "NebulaCityAcquisition/1.0 (+research)"},
        )

    def fetch(self, url: str) -> FetchResultSchema:
        """抓取并返回 FetchResult；失败时 content 为空、fetch_error 非空（失败是数据）。"""
        fetched_at = _now()
        try:
            current = validate_url(url, policy=self._policy)
        except SSRFBlockedError as exc:
            return FetchResultSchema(
                url=url, final_url=url, fetched_at=fetched_at,
                fetch_error=exc.reason, fetch_error_code="ssrf_blocked",
            )

        redirects: list[str] = []
        try:
            for _ in range(self._max_redirects + 1):
                response = self._client.get(current, headers={"Accept": "text/html,text/plain,*/*"})
                location = response.headers.get("location")
                if response.status_code in {301, 302, 303, 307, 308} and location:
                    if len(redirects) >= self._max_redirects:
                        raise FetchError("too many redirects", code="too_many_redirects", kind="policy")
                    try:
                        current = check_redirect(current, location, policy=self._policy)
                    except SSRFBlockedError as exc:
                        return FetchResultSchema(
                            url=url, final_url=current, fetched_at=fetched_at,
                            fetch_error=exc.reason, fetch_error_code="redirect_blocked",
                        )
                    redirects.append(current)
                    continue
                if response.status_code >= 400:
                    raise FetchError(
                        f"HTTP {response.status_code}", code=f"http_{response.status_code}"
                    )
                content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if not content_type or content_type not in ALLOWED_CONTENT_TYPES:
                    raise FetchError(
                        f"unsupported content type {content_type!r}",
                        code="unsupported_content_type", kind="policy",
                    )
                data = b""
                for chunk in response.iter_bytes(chunk_size=8192):
                    data += chunk
                    if len(data) > self._max_bytes:
                        raise FetchError(
                            f"response exceeds {self._max_bytes} bytes",
                            code="too_large", kind="policy",
                        )
                text, encoding = _decode(data, response.headers.get("content-type", ""))
                title, blocks, meta = "", [], {}
                if content_type in {"text/html", "application/xhtml+xml"}:
                    title, blocks, meta = extract_html(text)
                else:
                    title = meta.get("title", "")
                    blocks = [{"kind": "paragraph", "content": text, "section_path": [], "heading_level": None}]
                return FetchResultSchema(
                    url=url,
                    final_url=current,
                    http_status=response.status_code,
                    content_type=content_type,
                    encoding=encoding,
                    title=title,
                    content=text,
                    sections=blocks,
                    published_at=None,
                    fetched_at=fetched_at,
                    bytes_read=len(data),
                    metadata={"redirects": redirects, "html_meta": meta, "final_url": current},
                )
            raise FetchError("redirect loop", code="too_many_redirects", kind="policy")
        except httpx.TimeoutException as exc:
            return FetchResultSchema(
                url=url, final_url=current, fetched_at=fetched_at,
                fetch_error=f"timeout: {exc.__class__.__name__}", fetch_error_code="timeout",
            )
        except httpx.HTTPError as exc:
            return FetchResultSchema(
                url=url, final_url=current, fetched_at=fetched_at,
                fetch_error=f"network error: {exc.__class__.__name__}", fetch_error_code="network_error",
            )
        except FetchError as exc:
            return FetchResultSchema(
                url=url, final_url=current, fetched_at=fetched_at,
                fetch_error=exc.message, fetch_error_code=exc.code,
            )

    def close(self) -> None:
        self._client.close()


__all__ = ["ALLOWED_CONTENT_TYPES", "SourceFetcher"]
