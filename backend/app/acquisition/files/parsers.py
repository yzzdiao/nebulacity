"""用户文件解析：扩展接口 + MD/TXT 实装，PDF/DOCX 明示 unimplemented。

不装第三方库（C 盘约束），因此 PDF/DOCX 返回 `ParserUnavailableError`（501）。
这不是"暂不支持"的托词，是明确的能力边界：系统不会拿一个假解析器去读 PDF。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from app.acquisition.config import DEFAULT_MAX_FILE_BYTES
from app.acquisition.exceptions import ParserUnavailableError
from app.acquisition.schemas import ParsedDocumentSchema

SUPPORTED_EXTENSIONS = frozenset({".txt", ".md", ".markdown"})
DECLARED_EXTENSIONS = frozenset({".pdf", ".docx"})


@dataclass(slots=True)
class FileInfo:
    filename: str
    content_type: str
    size: int
    sha256: str
    uploaded_at: str
    parse_status: str
    parse_error: str = ""


@runtime_checkable
class FileParser(Protocol):
    extensions: tuple[str, ...]

    def parse(self, *, filename: str, data: bytes) -> ParsedDocumentSchema: ...


class TextMarkdownParser:
    """TXT / Markdown：按标题与段落切块，保留标题路径。"""

    extensions = (".txt", ".md", ".markdown")

    def parse(self, *, filename: str, data: bytes) -> ParsedDocumentSchema:
        text = data.decode("utf-8", errors="replace")
        blocks: list[dict[str, object]] = []
        heading_stack: list[str] = []
        buf: list[str] = []
        heading_re = re.compile(r"^(#{1,6})\s+(.+?)\s*$")

        def flush() -> None:
            if not buf:
                return
            content = " ".join(x.strip() for x in buf if x.strip())
            buf.clear()
            if content:
                blocks.append(
                    {
                        "kind": "paragraph",
                        "content": content[:4000],
                        "section_path": list(heading_stack),
                        "heading_level": None,
                    }
                )

        for line in text.splitlines():
            m = heading_re.match(line)
            if m:
                flush()
                level = len(m.group(1))
                title = m.group(2).strip()
                while len(heading_stack) >= level:
                    heading_stack.pop()
                heading_stack.append(title)
                blocks.append(
                    {
                        "kind": "heading",
                        "content": title,
                        "section_path": list(heading_stack),
                        "heading_level": level,
                    }
                )
            elif not line.strip():
                flush()
            else:
                buf.append(line)
        flush()

        return ParsedDocumentSchema(
            title=Path(filename).stem[:256],
            sections=blocks,
            plain_text=text,
            metadata={"filename": Path(filename).name, "parser": "text_markdown"},
        )


def inspect_file(*, filename: str, data: bytes, max_bytes: int = DEFAULT_MAX_FILE_BYTES) -> FileInfo:
    """文件元数据 + 限制检查。文件名只保留 basename，防路径注入。"""
    from datetime import datetime, timezone

    safe_name = Path(filename).name[:255]
    ext = Path(safe_name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS | DECLARED_EXTENSIONS:
        raise ParserUnavailableError(ext or "(none)", "extension not allowed")
    if len(data) > max_bytes:
        raise ParserUnavailableError(ext, f"file exceeds {max_bytes} bytes")
    return FileInfo(
        filename=safe_name,
        content_type=ext,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        uploaded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        parse_status="pending",
    )


def parse_file(*, filename: str, data: bytes, max_bytes: int = DEFAULT_MAX_FILE_BYTES) -> ParsedDocumentSchema:
    """按扩展名分派。PDF/DOCX 抛 ParserUnavailableError，由 API 翻 501。"""
    info = inspect_file(filename=filename, data=data, max_bytes=max_bytes)
    ext = info.content_type
    if ext in DECLARED_EXTENSIONS and ext not in SUPPORTED_EXTENSIONS:
        raise ParserUnavailableError(
            ext, "parser not installed; install pypdf/python-docx and register a FileParser"
        )
    parser = TextMarkdownParser()
    doc = parser.parse(filename=info.filename, data=data)
    doc.metadata.update(
        {
            "file_hash": info.sha256,
            "file_size": info.size,
            "uploaded_at": info.uploaded_at,
            "file_type": ext,
        }
    )
    return doc


__all__ = [
    "DECLARED_EXTENSIONS",
    "FileInfo",
    "FileParser",
    "SUPPORTED_EXTENSIONS",
    "TextMarkdownParser",
    "inspect_file",
    "parse_file",
]
