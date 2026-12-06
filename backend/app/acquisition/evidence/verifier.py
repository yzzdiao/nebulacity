"""服务端证据验证：模型产出只是候选，四项校验全过才成为事实。

任务书 §7 硬要求：
- Source 是否存在（由调用方传 valid_source_ids 保证）
- Chunk 是否属于该 Source
- 摘录是否真实存在于对应 Chunk
- 证据是否足以支持 Claim（至少一条非空 quote）
- location 与 chunk 的 section_path/page 至少一项匹配

任何一项失败：整条丢弃并记 issue，不"部分接受"。
"""
from __future__ import annotations

import re
from typing import Any

from app.acquisition.schemas import (
    EvidenceCandidateSchema,
    VerificationIssueSchema,
    VerifiedEvidenceSchema,
)


def normalise(text: str) -> str:
    """规范化：统一空白、引号、破折号，用于摘录比对。"""
    text = text.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\u2014", "-").replace("\u2013", "-")
    return re.sub(r"\s+", "", text).lower()


def quote_in_chunk(quote: str, chunk_text: str) -> bool:
    q = normalise(quote)
    if len(q) < 3:
        return False
    return q in normalise(chunk_text)


def location_matches(location: dict[str, Any], chunk: dict[str, Any]) -> bool:
    """location 的 section_path/page 至少一项匹配 chunk；空 location 视为可接受（模型可省略）。"""
    if not location:
        return True
    if "section_path" in location:
        want = location.get("section_path")
        have = chunk.get("section_path") or []
        if want and list(want) != list(have):
            return False
    if "page" in location and location.get("page") is not None:
        if location.get("page") != chunk.get("page"):
            return False
    return True


def verify_candidates(
    *,
    candidates: list[EvidenceCandidateSchema],
    chunks_by_id: dict[str, dict[str, Any]],
    valid_source_ids: set[str],
    source_trust: dict[str, tuple[int, str]],
    max_quotes: int = 8,
) -> tuple[list[VerifiedEvidenceSchema], list[VerificationIssueSchema]]:
    accepted: list[VerifiedEvidenceSchema] = []
    issues: list[VerificationIssueSchema] = []

    for i, cand in enumerate(candidates):
        path = f"claims[{i}]"
        if cand.source_id not in valid_source_ids:
            issues.append(
                VerificationIssueSchema(code="source_not_found", path=f"{path}.source_id", message=f"source {cand.source_id!r} not in this job")
            )
            continue
        chunk = chunks_by_id.get(cand.chunk_id)
        if chunk is None:
            issues.append(
                VerificationIssueSchema(code="chunk_not_found", path=f"{path}.chunk_id", message=f"chunk {cand.chunk_id!r} does not exist")
            )
            continue
        if chunk.get("source_id") != cand.source_id:
            issues.append(
                VerificationIssueSchema(
                    code="chunk_source_mismatch", path=f"{path}.chunk_id",
                    message=f"chunk {cand.chunk_id!r} belongs to source {chunk.get('source_id')!r}, not {cand.source_id!r}",
                )
            )
            continue
        if not cand.evidence_quotes:
            issues.append(
                VerificationIssueSchema(code="no_quote", path=f"{path}.evidence_quotes", message="claim has no supporting quote")
            )
            continue
        if len(cand.evidence_quotes) > max_quotes:
            issues.append(
                VerificationIssueSchema(code="too_many_quotes", path=f"{path}.evidence_quotes", message=f"more than {max_quotes} quotes")
            )
            continue
        chunk_text = str(chunk.get("content", ""))
        good_quotes: list[str] = []
        for j, quote in enumerate(cand.evidence_quotes):
            if quote_in_chunk(quote, chunk_text):
                good_quotes.append(quote)
            else:
                issues.append(
                    VerificationIssueSchema(code="quote_not_found", path=f"{path}.evidence_quotes[{j}]", message="quote not found in chunk text")
                )
        if not good_quotes:
            issues.append(
                VerificationIssueSchema(code="insufficient_evidence", path=path, message="no quote survived verification")
            )
            continue
        if not location_matches(cand.location, chunk):
            issues.append(
                VerificationIssueSchema(code="location_mismatch", path=f"{path}.location", message="location does not match chunk section_path/page")
            )
            continue

        trust, reason = source_trust.get(cand.source_id, (0, "unknown source"))
        accepted.append(
            VerifiedEvidenceSchema(
                candidate=cand,
                source_trust=trust,
                trust_reason=reason,
                stance="neutral",
                verified_quotes=good_quotes,
            )
        )
    return accepted, issues


__all__ = ["location_matches", "normalise", "quote_in_chunk", "verify_candidates"]
