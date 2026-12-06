"""Knowledge Normalization（§2.2）。

把 M4.2 的 KnowledgeNodeDraft 规范成 CanonicalNode：
canonical_name / aliases / definition / explanation / category / difficulty / metadata。
纯规则，确定性，可单测；AI 只在 deduplicator 里做可选语义判断。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.knowledge_graph.schemas import CanonicalNode, Difficulty, NodeCategory
from app.knowledge_plans.schemas import KnowledgeNodeDraft

_WS = re.compile(r"\s+")
# 常见中英文后缀：去掉后得到 canonical 核心名，仅用于规则匹配，不改展示名。
_SUFFIX = re.compile(r"(（[^）]*）|\([^)]*\)|教程|入门|基础|详解|指南)$")


def normalize_name(value: str) -> str:
    """NFKC + 折叠空白 + 去尾缀，生成稳定的规则匹配键。"""
    text = unicodedata.normalize("NFKC", value or "").strip()
    text = _WS.sub(" ", text)
    # 去掉括号补充说明与教程类尾缀，得到核心概念名
    for _ in range(2):
        stripped = _SUFFIX.sub("", text).strip()
        if not stripped or stripped == text:
            break
        text = stripped
    return text.lower()


def name_key(value: str) -> str:
    """用于去重的规范化键；中文保留字符，英文小写。"""
    return normalize_name(value).replace(" ", "")


def _map_difficulty(value: Any) -> Difficulty:
    raw = getattr(value, "value", value)
    if raw in ("foundation", "basic", "初级", "基础"):
        return Difficulty.FOUNDATION
    if raw in ("advanced", "高级", "进阶"):
        return Difficulty.ADVANCED
    return Difficulty.INTERMEDIATE


def _map_category(value: Any) -> NodeCategory:
    raw = getattr(value, "value", value)
    if raw in {c.value for c in NodeCategory}:
        return NodeCategory(raw)
    return NodeCategory.CONCEPT


def canonicalize(
    draft: KnowledgeNodeDraft,
    *,
    source_ref: str | None = None,
) -> CanonicalNode:
    """把一个 plan 节点草稿规范成 CanonicalNode。

    字段映射全部显式，不依赖模型隐式行为：
    - title → canonical_name（去首尾空白）
    - description → definition
    - key_points → explanation 的素材（拼接）
    - category → node_category（对齐 DB node_type）
    - difficulty → 三值
    - 其余进 metadata，保留原始引用
    """
    # M4.2 真实字段：id / domain_id / name / description / category /
    # difficulty / learning_objectives / estimated_hours / prerequisites。
    # 没有 aliases / key_points 字段，这两个留空，从元数据或 description 抽。
    title = (getattr(draft, "name", "") or "").strip()
    raw_meta = getattr(draft, "metadata", None)
    if not isinstance(raw_meta, dict):
        raw_meta = {}
    aliases: list[str] = []
    for alias in (raw_meta.get("aliases") or []):
        if isinstance(alias, str) and alias.strip() and alias.strip() != title:
            aliases.append(alias.strip())

    objectives = list(getattr(draft, "learning_objectives", None) or [])
    description = (getattr(draft, "description", "") or "").strip()
    explanation_parts = [f"预计学时：{getattr(draft, 'estimated_hours', 0)} 小时"]
    if objectives:
        explanation_parts.append("学习目标：" + "；".join(str(o) for o in objectives))

    metadata: dict[str, Any] = {
        "plan_node_id": getattr(draft, "id", ""),
        "domain_id": getattr(draft, "domain_id", ""),
        "learning_objectives": objectives,
        "estimated_hours": getattr(draft, "estimated_hours", 0),
        "plan_prerequisites": list(getattr(draft, "prerequisites", None) or []),
    }
    metadata.update(raw_meta)

    return CanonicalNode(
        source_ref=source_ref or getattr(draft, "id", "") or title,
        canonical_name=title,
        aliases=aliases,
        definition=description,
        explanation="\n".join(explanation_parts),
        category=_map_category(getattr(draft, "category", None)),
        difficulty=_map_difficulty(getattr(draft, "difficulty", None)),
        metadata=metadata,
    )


def canonicalize_all(
    drafts: list[KnowledgeNodeDraft],
) -> list[CanonicalNode]:
    return [canonicalize(d) for d in drafts]
