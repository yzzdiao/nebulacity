"""M4.3 测试：Discovery / Fetch / SSRF / 文件 / Chunking / Evidence / Grounding / Job / API / Migration。"""
from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.acquisition.chunking.splitter import (
    ParsedDocument,
    StructuredChunker,
    estimate_tokens,
)
from app.acquisition.config import TRUST_ACADEMIC, TRUST_OFFICIAL
from app.acquisition.discovery.base import MockDiscoveryProvider
from app.acquisition.discovery.registry import (
    DiscoveryRegistry,
    classify_source,
    normalize_url,
)
from app.acquisition.evidence.verifier import (
    location_matches,
    normalise,
    quote_in_chunk,
    verify_candidates,
)
from app.acquisition.exceptions import (
    AcquisitionConflictError,
    AcquisitionNotFoundError,
    AcquisitionStateError,
    ParserUnavailableError,
)
from app.acquisition.fetching.fetcher import SourceFetcher
from app.acquisition.fetching.url_guard import UrlPolicy, check_redirect, validate_url
from app.acquisition.files.parsers import inspect_file, parse_file
from app.acquisition.grounding.evaluator import evaluate_grounding
from app.acquisition.schemas import (
    ChunkSchema,
    CreateAcquisitionRequest,
    EvidenceCandidateSchema,
    FetchResultSchema,
    ParsedDocumentSchema,
    SourceCandidateSchema,
    VerifiedEvidenceSchema,
)
from app.acquisition.service import AcquisitionService
from app.acquisition.store import InMemoryAcquisitionStore, StoredEvidence
from app.acquisition.worker import AcquisitionWorker
from app.ai.providers.mock import MockAIProvider
from app.ai.services.ai_service import AIService
from app.core.config import get_settings
from app.main import app

# ---------------------------------------------------------------- helpers


def _candidate(url: str, title: str = "t", source_type: str = "web_search") -> SourceCandidateSchema:
    from urllib.parse import urlsplit
    return SourceCandidateSchema(
        title=title, url=url, domain=(urlsplit(url).hostname or "").lower(),
        source_type=source_type,  # type: ignore[arg-type]
    )


def _chunk(source_id: str, content: str, ordinal: int = 0, path: list[str] | None = None) -> ChunkSchema:
    return ChunkSchema(
        chunk_id=f"chunk-{source_id}-{ordinal}", source_id=source_id, ordinal=ordinal,
        content=content, content_hash=hashlib.sha256(content.encode()).hexdigest()[:24],
        section_path=path or [], processing_version="m4.3.v1",
    )


class _NoDNS:
    """固定 DNS 解析器，测试不依赖真实网络。"""

    def __init__(self, mapping: dict[str, list[str]] | None = None) -> None:
        self.mapping = mapping or {}

    def __call__(self, host: str, *args: Any) -> list[tuple]:
        ips = self.mapping.get(host, ["93.184.216.34"])
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 80)) for ip in ips]


import socket  # noqa: E402

# ---------------------------------------------------------------- 1-2 Discovery


def test_discovery_normalizes_and_dedups_urls() -> None:
    registry = DiscoveryRegistry([
        MockDiscoveryProvider([_candidate("https://example.com/a#frag", "A")]),
        MockDiscoveryProvider([
            _candidate("https://example.com/a", "A again"),
            _candidate("https://docs.python.org/3/", "Docs"),
        ]),
    ])
    found = registry.discover(goal="python")
    urls = [c.url.split("#")[0].rstrip("/") for c in found]
    assert len(urls) == len(set(urls)) == 2
    assert found[0].source_type == "official_docs"  # 优先级排序生效
    assert normalize_url("HTTPS://Example.COM/path#x") == "https://example.com/path"


def test_discovery_mock_is_labelled_not_real_search() -> None:
    provider = MockDiscoveryProvider([_candidate("https://example.invalid/x", "X")])
    found = provider.discover(goal="anything")
    assert found[0].source_type == "mock"
    assert found[0].metadata["mock"] is True
    assert classify_source("https://arxiv.org/abs/1")[0] == "academic"
    assert classify_source("https://example.com")[0] == "web_search"


# ---------------------------------------------------------------- 3-8 Fetch / SSRF


def test_fetch_success_with_injected_transport() -> None:
    transport = httpx.MockTransport(lambda req: httpx.Response(
        200, text="<html><head><title>Hi</title></head><body><h1>Intro</h1><p>Hello world.</p></body></html>",
        headers={"content-type": "text/html; charset=utf-8"},
    ))
    fetcher = SourceFetcher(transport=transport, policy=UrlPolicy(allow_private=True))
    result = fetcher.fetch("https://example.com/doc")
    assert result.fetch_error == ""
    assert result.title == "Hi"
    assert "Hello world" in result.content
    assert result.bytes_read > 0


def test_fetch_timeout_is_data_not_exception() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated")
    fetcher = SourceFetcher(transport=httpx.MockTransport(handler), policy=UrlPolicy(allow_private=True))
    result = fetcher.fetch("https://example.com/slow")
    assert result.fetch_error_code == "timeout"
    assert result.content == ""


def test_validate_url_rejects_non_http_and_credentials() -> None:
    with pytest.raises(Exception):
        validate_url("file:///etc/passwd")
    with pytest.raises(Exception):
        validate_url("https://user:pass@example.com")


def test_ssrf_blocks_private_loopback_and_metadata() -> None:
    policy = UrlPolicy(resolver=_NoDNS({"a.test": ["127.0.0.1"], "b.test": ["10.0.0.5"], "c.test": ["169.254.169.254"]}))
    for host in ("a.test", "b.test", "c.test"):
        with pytest.raises(Exception):
            validate_url(f"http://{host}/", policy=policy)


def test_ssrf_rejects_numeric_host_literal() -> None:
    with pytest.raises(Exception):
        validate_url("http://2130706433/", policy=UrlPolicy(resolver=_NoDNS()))


def test_redirect_to_private_ip_blocked() -> None:
    policy = UrlPolicy(resolver=_NoDNS({"good.test": ["93.184.216.34"], "evil.test": ["192.168.1.1"]}))
    with pytest.raises(Exception):
        check_redirect("https://good.test/", "https://evil.test/admin", policy=policy)


def test_fetch_rejects_unsupported_content_type() -> None:
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"}))
    fetcher = SourceFetcher(transport=transport, policy=UrlPolicy(allow_private=True))
    result = fetcher.fetch("https://example.com/a.pdf")
    assert result.fetch_error_code == "unsupported_content_type"


# ---------------------------------------------------------------- 9 Files


def test_file_inspector_records_hash_and_size() -> None:
    info = inspect_file(filename="notes.md", data=b"# Title\n\ntext", max_bytes=1000)
    assert info.sha256 == hashlib.sha256(b"# Title\n\ntext").hexdigest()
    assert info.size == len(b"# Title\n\ntext")


def test_text_markdown_parser_extracts_sections() -> None:
    doc = parse_file(filename="notes.md", data=b"# Chapter\n\nSome paragraph.\n\n## Sub\n\nMore text.")
    assert "Chapter" in doc.title or "Chapter" in str(doc.sections)
    assert doc.plain_text


def test_pdf_docx_are_explicitly_unsupported() -> None:
    with pytest.raises(ParserUnavailableError):
        parse_file(filename="paper.pdf", data=b"%PDF-1.4 mock")
    with pytest.raises(ParserUnavailableError):
        parse_file(filename="report.docx", data=b"PK mock")


def test_oversized_file_rejected() -> None:
    with pytest.raises(Exception):
        inspect_file(filename="big.txt", data=b"x" * 100, max_bytes=10)


# ---------------------------------------------------------------- 10-11 Chunking


def test_chunking_keeps_section_path_and_locations() -> None:
    doc = ParsedDocument(
        source_id="src-1", title="Doc",
        blocks=[
            {"kind": "paragraph", "content": "first paragraph", "section_path": ["1 Intro"], "heading_level": 1},
            {"kind": "paragraph", "content": "second paragraph", "section_path": ["1 Intro"], "heading_level": 1},
        ],
    )
    chunks, dedup = StructuredChunker(chunk_size=64).chunk(doc)
    assert len(chunks) >= 1
    assert chunks[0].section_path == ["1 Intro"]
    assert chunks[0].char_end > 0
    assert dedup == 0


def test_chunking_dedups_identical_content_and_stable_ids() -> None:
    blocks = [
        {"kind": "code", "content": "same code " * 40, "section_path": []},
        {"kind": "code", "content": "same code " * 40, "section_path": []},
    ]
    doc = ParsedDocument(source_id="src-1", blocks=blocks)
    chunker = StructuredChunker(chunk_size=64, overlap_paragraphs=0)
    chunks, dedup = chunker.chunk(doc)
    assert dedup == 1
    assert len(chunks) == 1
    again, _ = chunker.chunk(doc)
    assert again[0].chunk_id == chunks[0].chunk_id
    assert estimate_tokens("hello") > 0


# ---------------------------------------------------------------- 12-13 Evidence verification


def test_evidence_rejects_nonexistent_chunk() -> None:
    candidates = [EvidenceCandidateSchema(
        claim="X is true", evidence_quotes=["X is true"], source_id="s1", chunk_id="missing",
    )]
    accepted, issues = verify_candidates(
        candidates=candidates, chunks_by_id={}, valid_source_ids={"s1"},
        source_trust={"s1": (TRUST_OFFICIAL, "official")},
    )
    assert accepted == []
    assert any(i.code == "chunk_not_found" for i in issues)


def test_evidence_rejects_quote_not_in_chunk() -> None:
    chunk = _chunk("s1", "The sky is blue.")
    candidates = [EvidenceCandidateSchema(
        claim="The sky is green", evidence_quotes=["The sky is green"], source_id="s1", chunk_id=chunk.chunk_id,
    )]
    accepted, issues = verify_candidates(
        candidates=candidates, chunks_by_id={chunk.chunk_id: chunk.model_dump()},
        valid_source_ids={"s1"}, source_trust={"s1": (TRUST_ACADEMIC, "academic")},
    )
    assert accepted == []
    assert any(i.code == "insufficient_evidence" for i in issues)
    assert quote_in_chunk("sky is blue", chunk.content)
    assert not quote_in_chunk("sky is green", chunk.content)
    assert normalise("A  B") == "ab"
    assert location_matches({}, {"section_path": [], "page": None})


# ---------------------------------------------------------------- 14-16 Grounding


def _verified(claim: str, quote: str, trust: int, source: str) -> VerifiedEvidenceSchema:
    return VerifiedEvidenceSchema(
        candidate=EvidenceCandidateSchema(claim=claim, evidence_quotes=[quote], source_id=source, chunk_id="c1"),
        source_trust=trust, trust_reason="test", verified_quotes=[quote],
    )


def test_grounding_supported_with_high_trust_two_quotes() -> None:
    claim = "Python supports async programming"
    e1 = _verified(claim, "Python supports async programming indeed", TRUST_OFFICIAL, "s1")
    e2 = _verified(claim, "async programming is supported in Python", TRUST_OFFICIAL, "s2")
    ids = {id(e1): "e1", id(e2): "e2"}
    result = evaluate_grounding(claim=claim, evidences=[e1, e2], evidence_ids=ids)
    assert result.evidence_status == "supported"
    assert result.claim_confidence == "high"


def test_grounding_unsupported_with_no_evidence() -> None:
    result = evaluate_grounding(claim="nothing here", evidences=[], evidence_ids={})
    assert result.evidence_status == "unsupported"
    assert result.claim_confidence == "low"


def test_grounding_conflicting_keeps_both_sides() -> None:
    claim = "RAG improves accuracy"
    e1 = _verified(claim, "yes RAG improves accuracy", TRUST_OFFICIAL, "s1")
    e2 = _verified(claim, "no RAG does not improve accuracy", TRUST_OFFICIAL, "s2")
    ids = {id(e1): "e1", id(e2): "e2"}
    result = evaluate_grounding(claim=claim, evidences=[e1, e2], evidence_ids=ids)
    assert result.evidence_status == "conflicting"
    assert len(result.conflicting_evidence_ids) == 2


# ---------------------------------------------------------------- 17-19 Job / isolation / retry


def _mock_provider() -> MockAIProvider:
    payload = (
        '{"claims":[{"claim":"Python supports async",'
        '"explanation":"doc says so","evidence_quotes":["Python supports async"],'
        '"source_id":"{sid}","chunk_id":"{cid}","location":{},"evidence_type":"direct"}]}'
    )
    return MockAIProvider(default_text=payload)


def test_job_full_lifecycle_and_retry() -> None:
    store = InMemoryAcquisitionStore()
    provider = _mock_provider()
    ai = AIService(provider, settings=get_settings())
    registry = DiscoveryRegistry([MockDiscoveryProvider([_candidate("https://example.invalid/a", "A")])])
    fetcher = SourceFetcher(transport=httpx.MockTransport(lambda req: httpx.Response(
        200, text="<html><body><p>Python supports async</p></body></html>",
        headers={"content-type": "text/html"},
    )), policy=UrlPolicy(allow_private=True))
    worker = AcquisitionWorker(store, discovery=registry, fetcher=fetcher, extractor=__import__(
        "app.acquisition.evidence.extractor", fromlist=["EvidenceExtractor"]
    ).EvidenceExtractor(ai), chunker=StructuredChunker(chunk_size=64))
    service = AcquisitionService(store=store, worker=worker)

    req = CreateAcquisitionRequest(goal="Learn Python async", knowledge_node_id=None, idempotency_key="k1")
    created = service.create_job(owner="alice", request=req)
    assert created.status == "pending" and created.reused is False
    again = service.create_job(owner="alice", request=req)
    assert again.reused is True and again.job_id == created.job_id
    asyncio.run(worker.run(created.job_id))
    detail = service.get_job(owner="alice", job_id=created.job_id)
    assert detail.status == "completed"
    assert service.get_grounding(owner="alice", job_id=created.job_id)
    sources = service.list_sources(owner="alice", job_id=created.job_id, limit=10, offset=0)
    assert sources and sources[0].source_type == "mock"
    chunks = service.list_chunks(owner="alice", source_id=sources[0].source_id, limit=10, offset=0)
    assert chunks and chunks[0].processing_version == "m4.3.v1"
    # 终态不可重试
    with pytest.raises(AcquisitionStateError):
        service.retry(owner="alice", job_id=created.job_id)


def test_owner_isolation_and_not_found() -> None:
    store = InMemoryAcquisitionStore()
    service = AcquisitionService(store=store)
    created = service.create_job(owner="alice", request=CreateAcquisitionRequest(goal="Isolation test", idempotency_key="x"))
    with pytest.raises(AcquisitionNotFoundError):
        service.get_job(owner="bob", job_id=created.job_id)
    with pytest.raises(AcquisitionNotFoundError):
        service.get_job(owner="alice", job_id="nope")


def test_retry_failed_job_moves_to_pending() -> None:
    store = InMemoryAcquisitionStore()
    job, _ = store.acquire_job(owner="u", goal="g", idempotency_key="k", knowledge_node_id=None, discovery_mode="mock")
    store.transition(job.slug, status="running")
    store.transition(job.slug, status="failed", error_code="boom", error_message="boom")
    service = AcquisitionService(store=store)
    result = service.retry(owner="u", job_id=job.slug)
    assert result.status == "pending"
    # 已回到 pending，非失败态不可再重试
    with pytest.raises(AcquisitionStateError):
        service.retry(owner="u", job_id=job.slug)
    # failed 态但 attempt 达上限 → 409
    store.transition(job.slug, status="running")
    store.transition(job.slug, status="failed", error_code="boom", error_message="boom")
    store._jobs[job.slug].attempt = 99
    with pytest.raises(AcquisitionConflictError):
        service.retry(owner="u", job_id=job.slug)


# ---------------------------------------------------------------- API smoke


def test_api_job_flow_and_isolation() -> None:
    from app.api.v1.deps_acquisition import reset_acquisition_state
    reset_acquisition_state()
    client = TestClient(app)
    headers = {"X-Plan-Owner": "api-user"}
    r = client.post("/api/v1/acquisition-jobs", json={"goal": "HTTP smoke test"}, headers=headers)
    assert r.status_code == 202, r.text
    job_id = r.json()["data"]["jobId"]
    detail = client.get(f"/api/v1/acquisition-jobs/{job_id}", headers=headers)
    assert detail.status_code == 200 and detail.json()["data"]["jobId"] == job_id
    other = client.get(f"/api/v1/acquisition-jobs/{job_id}", headers={"X-Plan-Owner": "other"})
    assert other.status_code == 404
    listed = client.get("/api/v1/acquisition-jobs", headers=headers)
    assert listed.status_code == 200 and isinstance(listed.json()["data"], list)
    canceled = client.post(f"/api/v1/acquisition-jobs/{job_id}/cancel", headers=headers)
    # 默认无 discovery provider，后台任务可能已跑完：running/pending → 200 cancelled，
    # completed/cancelled → 409。两种都是合法语义，关键是状态机不越界。
    assert canceled.status_code in {200, 409}
    if canceled.status_code == 200:
        assert canceled.json()["data"]["status"] == "cancelled"
    else:
        assert "currentStatus" in canceled.json()["detail"]


def test_api_invalid_goal_returns_422() -> None:
    client = TestClient(app)
    r = client.post("/api/v1/acquisition-jobs", json={"goal": "x"})
    assert r.status_code == 422


# ---------------------------------------------------------------- Migration (PG)


@pytest.mark.integration
def test_migration_head_has_new_tables() -> None:
    import os
    from sqlalchemy import create_engine, inspect
    dsn = os.getenv("TEST_DATABASE_URL") or "postgresql+psycopg://nebulacity:local_dev_password@127.0.0.1:5434/nebulacity_test"
    engine = create_engine(dsn)
    with engine.connect() as conn:
        names = inspect(conn).get_table_names()
    assert {"acquisition_jobs", "source_chunks", "knowledge_evidence"}.issubset(set(names))
