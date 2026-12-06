"""网页正文提取：优先保留标题层级、段落、代码块和链接上下文。

用标准库 HTMLParser，不引入 bs4/lxml（C 盘约束）。
输入是不可信网页内容：**只提取文本与结构，不执行任何脚本**。
"""
from __future__ import annotations

from html.parser import HTMLParser
from typing import Any

_SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "iframe", "form"})
_HEADING_TAGS = {f"h{i}": i for i in range(1, 7)}
_BLOCK_TAGS = frozenset({"p", "li", "blockquote", "pre", "tr", "section", "article", "br"})
_CODE_TAGS = frozenset({"code", "pre"})


class _DocumentParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.blocks: list[dict[str, Any]] = []
        self._skip_depth = 0
        self._in_title = False
        self._stack: list[tuple[str, int]] = []
        self._buf: list[str] = []
        self._block_tag = ""
        self._block_level = 0
        self._code_depth = 0
        self._meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_map = {k.lower(): (v or "") for k, v in attrs}
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = True
            return
        if tag == "meta":
            name = attrs_map.get("name", "").lower() or attrs_map.get("property", "").lower()
            content = attrs_map.get("content", "")
            if name in {"description", "author", "article:published_time"} and content:
                self._meta[name] = content[:500]
            return
        if tag in _HEADING_TAGS:
            self._flush()
            level = _HEADING_TAGS[tag]
            while self._stack and self._stack[-1][1] >= level:
                self._stack.pop()
            self._block_tag = "heading"
            self._block_level = level
            self._buf = []
            self._stack.append((f"heading-{level}", level))
            return
        if tag in _CODE_TAGS:
            self._code_depth += 1
        if tag in _BLOCK_TAGS and not self._block_tag:
            self._flush()
            self._block_tag = "code" if tag in _CODE_TAGS else "paragraph"
            self._block_level = 0
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = False
            return
        if tag in _CODE_TAGS:
            self._code_depth = max(0, self._code_depth - 1)
        if tag in _HEADING_TAGS or tag in _BLOCK_TAGS:
            self._flush()
        if self._stack and tag in _HEADING_TAGS:
            self._stack.pop()

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        text = " ".join(data.split())
        if not text:
            return
        if self._in_title:
            self.title_parts.append(text)
            return
        self._buf.append(text)

    def _flush(self) -> None:
        if not self._buf:
            self._block_tag = ""
            return
        content = " ".join(self._buf).strip()
        self._buf = []
        if not content:
            self._block_tag = ""
            return
        section_path = [f"{label}" for label, _ in self._stack]
        kind = self._block_tag or "paragraph"
        self.blocks.append(
            {
                "kind": "code" if self._code_depth else kind,
                "content": content[:4000],
                "section_path": section_path,
                "heading_level": self._block_level or (section_path and len(section_path)) or None,
            }
        )
        self._block_tag = ""
        self._block_level = 0

    def finish(self) -> tuple[str, list[dict[str, Any]], dict[str, str]]:
        self._flush()
        return " ".join(self.title_parts).strip()[:512], self.blocks, self._meta


def extract_html(html: str) -> tuple[str, list[dict[str, Any]], dict[str, str]]:
    """返回 (title, blocks, meta)。blocks 形如：
    `{"kind": "heading"|"paragraph"|"code", "content":..., "section_path":[...], "heading_level":int|None}`
    """
    parser = _DocumentParser()
    parser.feed(html[:8 * 1024 * 1024])  # 防御性：上游已有大小限制，这里再兜一层
    parser.close()
    return parser.finish()


__all__ = ["extract_html"]
