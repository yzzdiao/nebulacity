"""M4.3 获取引擎配置扩展。

复用 M4.1/M4.2 的同一个 Settings 实例，不另建配置系统。
"""
from __future__ import annotations

from pydantic import Field

# 默认上限：防止超大网页/文件把内存与磁盘打满。
DEFAULT_MAX_FETCH_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_FILE_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_REDIRECTS = 3
DEFAULT_CONNECT_TIMEOUT = 10.0
DEFAULT_READ_TIMEOUT = 20.0
DEFAULT_CHUNK_SIZE = 1200
DEFAULT_CHUNK_OVERLAP_PARAGRAPHS = 1
PROCESSING_VERSION = "m4.3.v1"
EVIDENCE_PROMPT_VERSION = "m4.3.evidence.v1"

# SourceTrust：域名规则 → 等级 + 原因（原因必须可审核）
TRUST_OFFICIAL = 4
TRUST_ACADEMIC = 3
TRUST_REPUTABLE = 2
TRUST_COMMUNITY = 1
TRUST_UNKNOWN = 0

OFFICIAL_DOMAINS = ("docs.python.org", "fastapi.tiangolo.com", "developer.mozilla.org")
ACADEMIC_DOMAINS = ("arxiv.org", "acm.org", "ieee.org", "nature.com", "springer.com")
REPUTABLE_DOMAINS = ("github.com", "stackoverflow.com", "medium.com")

SOURCE_TYPE_PRIORITY = {
    "user_upload": 100,
    "manual_url": 90,
    "official_docs": 80,
    "academic": 70,
    "web_search": 50,
    "mock": 0,
}


def source_priority(source_type: str) -> int:
    """来源优先级：数值越大越优先。未登记类型落最低档。"""
    return SOURCE_TYPE_PRIORITY.get(source_type, 10)
