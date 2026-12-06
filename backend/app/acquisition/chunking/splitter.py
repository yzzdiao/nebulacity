"""统一内容模型 + 结构化 Chunking。

切分顺序：标题/段落边界 → token 预算 → 代码块保护。
不做字符级滑窗（任务书明确禁止粗暴切割）。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from app.acquisition.config import (
    DEFAULT_CHUNK_OVERLAP_PARAGRAPHS,
    DEFAULT_CHUNK_SIZE,
    PROCESSING_VERSION,
)
from app.acquisition.schemas import ChunkSchema, ParsedDocumentSchema


@dataclass(slots=True)
class ParsedDocument:
    source_id: str = ""
    title: str = ""
    blocks: list[dict[str, object]] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)

    @classmethod
    def from_schema(cls, schema: ParsedDocumentSchema) -> "ParsedDocument":
        blocks = schema.sections or [
            {"kind": "paragraph", "content": schema.plain_text, "section_path": [], "heading_level": None}
        ]
        return cls(
            source_id=schema.source_id,
            title=schema.title,
            blocks=list(blocks),
            metadata=dict(schema.metadata),
        )


def estimate_tokens(text: str) -> int:
    """估算 token：中文按字、英文按 4 字符/token。不引入 tiktoken（C 盘约束）。"""
    chinese = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - chinese
    return chinese + (other + 3) // 4


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:24]


class StructuredChunker:
    def __init__(
        self,
        *,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        overlap_paragraphs: int = DEFAULT_CHUNK_OVERLAP_PARAGRAPHS,
        version: str = PROCESSING_VERSION,
    ) -> None:
        if chunk_size < 64:
            raise ValueError("chunk_size must be >= 64")
        if overlap_paragraphs < 0:
            raise ValueError("overlap_paragraphs must be >= 0")
        self.chunk_size = chunk_size
        self.overlap = overlap_paragraphs
        self.version = version

    def chunk(self, document: ParsedDocument) -> tuple[list[ChunkSchema], int]:
        """返回 (chunks, deduplicated_count)。稳定 ID 由 source/version/ordinal/path/hash 决定。"""
        units: list[dict[str, object]] = []
        for index, block in enumerate(document.blocks):
            content = str(block.get("content", "")).strip()
            if not content:
                continue
            kind = str(block.get("kind", "paragraph"))
            path = list(block.get("section_path") or [])
            tokens = estimate_tokens(content)
            units.append(
                {
                    "content": content,
                    "kind": kind,
                    "section_path": path,
                    "heading_level": block.get("heading_level"),
                    "block_index": index,
                    "tokens": tokens,
                    "page": block.get("page"),
                }
            )

        groups: list[list[dict[str, object]]] = []
        current: list[dict[str, object]] = []
        current_tokens = 0
        for unit in units:
            tokens = int(unit["tokens"])
            kind = unit["kind"]
            # 代码块不拆分；超预算也整块保留并标记。
            if kind == "code" and tokens > self.chunk_size:
                if current:
                    groups.append(current)
                    current, current_tokens = [], 0
                groups.append([{**unit, "oversized_code": True}])
                continue
            if current and current_tokens + tokens > self.chunk_size:
                groups.append(current)
                overlap = current[-self.overlap:] if self.overlap > 0 else []
                current = list(overlap)
                current_tokens = sum(int(u["tokens"]) for u in current)
            current.append(unit)
            current_tokens += tokens
        if current:
            groups.append(current)

        chunks: list[ChunkSchema] = []
        seen_hashes: set[str] = set()
        deduplicated = 0
        ordinal = 0
        for group in groups:
            text = "\n\n".join(str(u["content"]) for u in group)
            digest = _content_hash(text)
            if digest in seen_hashes:
                deduplicated += 1
                continue
            seen_hashes.add(digest)
            first = group[0]
            last = group[-1]
            path = list(first.get("section_path") or [])
            seed = "|".join(
                [
                    document.source_id,
                    self.version,
                    str(ordinal),
                    json.dumps(path, ensure_ascii=False),
                    digest,
                ]
            )
            chunk_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:20]
            chunks.append(
                ChunkSchema(
                    chunk_id=chunk_id,
                    source_id=document.source_id,
                    ordinal=ordinal,
                    content=text,
                    content_hash=digest,
                    section_path=path,
                    heading_level=first.get("heading_level"),
                    block_index=int(first.get("block_index", 0)),
                    page=first.get("page"),
                    char_start=int(first.get("char_start", 0)),
                    char_end=int(first.get("char_end", 0)) or len(text),
                    token_estimate=estimate_tokens(text),
                    processing_version=self.version,
                )
            )
            ordinal += 1
        return chunks, deduplicated


__all__ = ["ParsedDocument", "StructuredChunker", "estimate_tokens"]
