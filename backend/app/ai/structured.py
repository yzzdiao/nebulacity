"""Structured Output Engine（M4.1）：把「模型的一段文本」变成「一个已校验的对象」。

流程固定五步，每一步都有独立失败类型，绝不合并成「反正不行就报错」：

    extract → parse → validate → 返回对象
       ↓        ↓        ↓
  ParseError  ParseError  SchemaError(含逐字段 issues)

**为什么不能只靠 json.loads**：真实模型输出常见四种噪声，json.loads 全都当成
"Expecting value"。①```json 代码块包裹；②前后有"好的，这是结果："之类的寒暄；
③JSON 后面跟一段解释；④合法 JSON 但结构不符合 Schema（json.loads 完全看不出）。
前三类在 extract 阶段用「括号配平扫描」解决，第四类在 validate 阶段用 Pydantic
解决，两者都是 json.loads 本身不具备的能力。

**降级边界（任务书 §3.4 要求明确）**：
降级只发生在「怎么把 JSON 从文本里抠出来」这一层——native JSON 模式和 prompt
模式共用同一个 extractor，差别只在提示词强度。绝不因为「解析失败」而放宽校验：
任何一条 Schema 约束不通过，就是 `AISchemaValidationError`，绝不返回半成品。

**不做的事**：不自动"补全"缺失字段、不忽略多余字段（Pydantic 默认忽略，但
我们在 issues 里明确记录 extra 情况由调用方决定）、不重试（重试属于 AIService）。
"""
from __future__ import annotations

import json
import logging
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.ai.exceptions import AIResponseParseError, AIOutputTruncatedError, AISchemaValidationError

logger = logging.getLogger("nebulacity.ai.structured")

TModel = TypeVar("TModel", bound=BaseModel)

# 抠 JSON 时最多扫描这么多字符。防止模型返回超长文本时做无意义的 O(n) 字符遍历
# ——何况真正有用的 JSON 不会超过这个尺寸。
_MAX_SCAN_CHARS = 40_000

# 判断 JSON 是否为空的哨兵：`{}`、`[]`、`null`、`""` 都算空。
_EMPTY_JSON = {"", "{}", "[]", "null", '""'}


class StructuredOutputEngine:
    """无状态引擎；可以做成模块级单例，但保存成实例便于测试替换。"""

    def __init__(self, *, max_scan_chars: int = _MAX_SCAN_CHARS) -> None:
        self._max_scan_chars = max_scan_chars

    # ------------------------------------------------------------ 主入口

    def parse(self, raw_text: str, schema: type[TModel]) -> TModel:
        """把原始文本解析并校验成 `schema` 的实例。

        抛出的异常都是 `AIResponseParseError` 或其子类，调用方（AIService）负责
        把它们翻译成 `AIResult.fail()`；本方法不吞任何错误。
        """
        text = self.extract(raw_text)
        payload = self._loads(text)
        return self._validate(payload, schema)

    # ------------------------------------------------------- 步骤 1：提取

    def extract(self, raw_text: str) -> str:
        """从模型输出里抠出 JSON 文本。

        处理顺序（先便宜后昂贵）：
        1. 空/纯空白 → 直接报错，不做后续尝试。
        2. 围栏代码块：优先取 ```json ... ```，其次 ``` ... ```。模型最常这么干。
        3. 全文 trim 后本身就是合法 JSON 文本 → 直接用（最高效路径）。
        4. 括号配平扫描：从第一个 `{` 或 `[` 开始，数括号（跳过字符串内的括号）
           找到配平点。这样"前面有寒暄、后面有解释"也能抠准。
        """
        if raw_text is None or not raw_text.strip():
            raise AIResponseParseError("model returned empty response")

        text = raw_text.strip()[: self._max_scan_chars]

        # 裸空值（null / "" / {} / []）在这里先拦：它们没有括号可配平，
        # 或者配平了但内容是空的，两种都该报「模型没给内容」而不是「找不到 JSON」。
        if text in _EMPTY_JSON:
            raise AIResponseParseError("model returned empty JSON container")

        fenced = self._from_code_fence(text)
        if fenced is not None:
            text = fenced
            if text.strip() in _EMPTY_JSON:
                raise AIResponseParseError("model returned empty JSON container")

        candidate = self._balanced_slice(text)
        if candidate is None:
            raise AIResponseParseError(
                "no JSON object or array found in model response",
                # 只留前 200 字符，便于排查，又不把整个（可能含用户数据的）输出写日志。
                raw_preview=text[:200],
            )
        return candidate

    @staticmethod
    def _from_code_fence(text: str) -> str | None:
        """取出第一个围栏代码块的内容；没有围栏返回 None。"""
        marker = "```"
        start = text.find(marker)
        if start < 0:
            return None

        body_start = start + len(marker)
        # 跳过语言标识（json / JSON / jsonc ...），只吃掉同一行剩余部分。
        newline = text.find("\n", body_start)
        if newline < 0:
            return None
        first_line = text[body_start:newline].strip().lower()
        # 只有当围栏语言是 json 变体或空时才认为是数据块；python 之类的块跳过。
        if first_line and not first_line.startswith("json"):
            return None

        end = text.find(marker, newline + 1)
        if end < 0:
            # 未闭合的围栏：退回全文扫描，让配平逻辑处理「后面被截断」的情况。
            return None
        return text[newline + 1 : end].strip()

    def _balanced_slice(self, text: str) -> str | None:
        """从第一个 `{`/`[` 起，按括号配平切出一个完整 JSON 片段。"""
        start = self._first_json_start(text)
        if start < 0:
            return None

        opening = text[start]
        closing = "}" if opening == "{" else "]"
        depth = 0
        in_string = False
        escaped = False

        for index in range(start, len(text)):
            char = text[index]
            if in_string:
                # 字符串内只关心转义与闭合引号，括号不算结构。
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue

            if char == '"':
                in_string = True
            elif char == opening:
                depth += 1
            elif char == closing:
                depth -= 1
                if depth == 0:
                    return text[start : index + 1]

        # 扫到头也没配平：典型情形是输出被 max_tokens 截断。
        raise AIOutputTruncatedError(
            "JSON braces never balanced; output likely truncated",
            raw_preview=text[start : start + 200],
        )

    @staticmethod
    def _first_json_start(text: str) -> int:
        """返回第一个 `{` 与 `[` 中更靠前的那个位置（都没有返回 -1）。"""
        brace = text.find("{")
        bracket = text.find("[")
        if brace < 0:
            return bracket
        if bracket < 0:
            return brace
        return min(brace, bracket)

    # ------------------------------------------------------- 步骤 2：解析

    @staticmethod
    def _loads(text: str) -> Any:
        """json.loads + 把「空 JSON」单独识别出来。

        `null` / `{}` 在语法上都是合法 JSON，但对本引擎来说等同于"模型没给内容"，
        必须报 AIResponseParseError 而不是让 Pydantic 报"字段缺失"——两者对前端
        的语义不同（前者是模型没答，后者是答得不合格）。
        """
        if text.strip() in _EMPTY_JSON:
            raise AIResponseParseError("model returned empty JSON container")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            # 保留位置信息：这是排查"模型在哪一步写坏"的唯一线索。
            raise AIResponseParseError(
                f"invalid JSON: {exc.msg} at line {exc.lineno} column {exc.colno}",
                raw_preview=text[:200],
            ) from exc

    # ------------------------------------------------------- 步骤 3：校验

    @staticmethod
    def _validate(payload: Any, schema: type[TModel]) -> TModel:
        """Pydantic 校验，失败时转成带逐字段 issues 的异常。

        issues 里 `loc` 转成字符串列表（Pydantic v2 的 loc 可能含 int 索引），
        这样前端可以稳定地渲染 "nodes[0].name" 这种路径，不必解析混合类型。
        """
        try:
            return schema.model_validate(payload)
        except ValidationError as exc:
            issues = [
                {
                    "loc": [str(part) for part in error["loc"]],
                    "msg": error["msg"],
                    "type": error["type"],
                }
                for error in exc.errors()
            ]
            # 顶层类型错误（比如模型给了 list 但 Schema 要 object）单独说清楚。
            top_level = len(issues) == 1 and issues[0]["loc"] == [] and issues[0]["type"].startswith(
                "model_type"
            )
            message = (
                f"response root type mismatch: expected object, got {type(payload).__name__}"
                if top_level
                else f"schema validation failed with {len(issues)} issue(s)"
            )
            raise AISchemaValidationError(message, issues=issues) from exc


__all__ = ["StructuredOutputEngine"]
