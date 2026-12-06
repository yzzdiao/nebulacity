"""Grounding：可解释规则 + 人工可审核状态。

不伪造概率；LLM 自报 confidence 一律不采信。
冲突时保留双方证据，绝不覆盖。
"""
from __future__ import annotations

from collections import defaultdict

from app.acquisition.config import TRUST_REPUTABLE
from app.acquisition.schemas import (
    ClaimConfidence,
    EvidenceStatus,
    GroundingResultSchema,
    VerifiedEvidenceSchema,
)

_REFUTE_MARKERS = ("not ", "no ", "never ", "false", "incorrect", "contradict", "however")
_SUPPORT_MARKERS = ("yes", "indeed", "confirmed", "proves", "supports", "correct")


def infer_stance(claim: str, quotes: list[str]) -> str:
    """启发式标注 support/refute/neutral——只用于冲突检测，不用于判定真伪。"""
    text = " ".join(quotes).lower()
    claim_lower = claim.lower()
    # 提取 claim 中的关键词（长度≥4 的词），看 quote 中是否带否定标记。
    keywords = [w for w in claim_lower.split() if len(w) >= 4][:6]
    if any(m in text for m in _REFUTE_MARKERS) and any(k in text for k in keywords):
        return "refute"
    if any(m in text for m in _SUPPORT_MARKERS):
        return "support"
    return "neutral"


def evaluate_grounding(
    *,
    claim: str,
    evidences: list[VerifiedEvidenceSchema],
    evidence_ids: dict[int, str],
) -> GroundingResultSchema:
    """对单个 claim 的已验证证据作状态判定。

    `evidence_ids` 用 id(evidence) 映射到持久化 ID（避免给 Schema 加可变字段）。
    """
    if not evidences:
        return GroundingResultSchema(
            claim=claim,
            evidence_status="unsupported",
            claim_confidence="low",
            reason="no evidence survived server-side verification",
        )

    # 先给每条证据标立场（不修改原对象，只重算 stance 供判定）
    stances = [infer_stance(claim, e.verified_quotes) for e in evidences]
    support = [e for e, s in zip(evidences, stances) if s == "support"]
    refute = [e for e, s in zip(evidences, stances) if s == "refute"]
    ids = [evidence_ids.get(id(e), "") for e in evidences]

    if support and refute:
        return GroundingResultSchema(
            claim=claim,
            evidence_status="conflicting",
            claim_confidence="low",
            reason=f"{len(support)} supporting and {len(refute)} refuting evidence kept; neither overwritten",
            evidence_ids=ids,
            conflicting_evidence_ids=[evidence_ids.get(id(e), "") for e in support + refute],
        )

    quotes = [q for e in evidences for q in e.verified_quotes]
    unique_quotes = {q.strip().lower() for q in quotes}
    high_trust = [e for e in evidences if e.source_trust >= TRUST_REPUTABLE]

    if not high_trust or len(unique_quotes) < 2:
        status: EvidenceStatus = "partially_supported"
        confidence: ClaimConfidence = "medium" if high_trust else "low"
        reason = (
            f"{len(evidences)} evidence(s) from trust "
            f"{min(e.source_trust for e in evidences)}..{max(e.source_trust for e in evidences)}, "
            f"{len(unique_quotes)} unique quote(s); need >=2 quotes and trust>={TRUST_REPUTABLE}"
        )
    else:
        status = "supported"
        confidence = "high"
        reason = (
            f"{len(high_trust)} high-trust evidence(s), {len(unique_quotes)} unique quote(s); "
            "rule thresholds met"
        )

    return GroundingResultSchema(
        claim=claim, evidence_status=status, claim_confidence=confidence,
        reason=reason, evidence_ids=ids,
    )


def group_groundings(
    *,
    claim: str,
    evidences: list[VerifiedEvidenceSchema],
    evidence_ids: dict[int, str],
) -> list[GroundingResultSchema]:
    """兼容入口：单 claim 判定。多 claim 由调用方分组循环。"""
    return [evaluate_grounding(claim=claim, evidences=evidences, evidence_ids=evidence_ids)]


__all__ = ["evaluate_grounding", "group_groundings", "infer_stance"]
