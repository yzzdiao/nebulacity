"""关系与学习记录的派生规则（M3.1B）。

**重要边界：种子 JSON 里没有手写的知识关系**，前端 types 也没有 relation 字段。
因此本模块用可解释的确定性规则从 72 个知识节点派生有向边，而不是编造一份
「作者没写过的知识图谱」。规则一旦变化，relation id 与数量都会变化——
所以 id 由 (source, target, type) 拼出，天然幂等、可复现。

派生规则（两条，互相不重叠）：
1. prerequisite —— 同 category 内按难度 foundation < intermediate < advanced
   排序，相邻两节点连一条前驱边：先学 foundation，再学 intermediate。
2. related —— 同 district + 同 category 内按 id 字典序相邻连一条语义边
   （存储为有向，id 里保留方向）。

权重含义（重要，别误读）：weight 是「这条边成立的置信度」，不是语义相似度。
规则命中本身给基础分（prerequisite 0.80 / related 0.40），keyPoints 的字面
重合只作为加成项——实测 72 个节点的 keyPoints 两两不重合，若只按 Jaccard
计算，所有边都会退化成同一个下限值，权重就失去区分度、前端线宽也无从映射。
"""
from __future__ import annotations

import re

from app.schemas.knowledge import KnowledgeNodeSchema
from app.schemas.relation import KnowledgeRelationSchema, RelationType

# 难度序：用于 prerequisite 的排序依据，数值只用于比较，不对外暴露。
_DIFFICULTY_ORDER = {"foundation": 0, "intermediate": 1, "advanced": 2}

# 规则基础分：规则命中即代表「至少有这么强」，再叠加字面重合加成。
_BASE_WEIGHT: dict[RelationType, float] = {"prerequisite": 0.80, "related": 0.40}

# 关系权重上限：避免 weight > 1，便于前端做线宽映射。
_MAX_WEIGHT = 1.0


def _relation_id(source: str, target: str, relation_type: RelationType) -> str:
    """确定性 id：同一对节点同一类型永远得到同一条边。"""
    return f"{source}--{relation_type}--{target}"


def _tokenize(node: KnowledgeNodeSchema) -> set[str]:
    """把节点的可读文本拆成词元集合：拉丁词 + 中文 2~3 字片段。

    为什么中文要切 n-gram 而不是按空格切：中文没有词边界，直接 split
    会把整句当成一个词元，任何两段中文都算「不同」，重合度恒为 0。
    2~3 字片段是很粗的近似，但至少能命中「向量」「检索」这类共享术语。
    """
    text = f"{node.title} {node.summary} {' '.join(node.key_points)}"
    latin = set(re.findall(r"[A-Za-z][A-Za-z0-9_.+-]{1,}", text.lower()))
    cjk = set(re.findall(r"[\u4e00-\u9fff]{2,3}", text))
    return latin | cjk


def _overlap_ratio(left: KnowledgeNodeSchema, right: KnowledgeNodeSchema) -> float:
    """词元 Jaccard；任一侧无词元时给 0，绝不臆造语义相似度。"""
    left_terms = _tokenize(left)
    right_terms = _tokenize(right)
    if not left_terms or not right_terms:
        return 0.0
    return len(left_terms & right_terms) / len(left_terms | right_terms)


def _weight_for(
    left: KnowledgeNodeSchema, right: KnowledgeNodeSchema, relation_type: RelationType
) -> float:
    """基础分 + 字面重合加成，截断到 1.0 并保留两位小数。"""
    base = _BASE_WEIGHT[relation_type]
    bonus = (1.0 - base) * _overlap_ratio(left, right)
    return round(min(_MAX_WEIGHT, base + bonus), 2)


def derive_relations(nodes: list[KnowledgeNodeSchema]) -> list[KnowledgeRelationSchema]:
    """从知识节点派生全部关系；输出顺序稳定（按 id 排序），便于断言。"""
    by_category: dict[tuple[str, str], list[KnowledgeNodeSchema]] = {}
    for node in nodes:
        by_category.setdefault((node.district_id, node.category), []).append(node)

    relations: list[KnowledgeRelationSchema] = []
    for (_district, _category), group in by_category.items():
        ordered = sorted(group, key=lambda item: item.id)

        # 规则 1：难度阶梯上的相邻节点，低难度 -> 高难度。
        ladder = sorted(
            ordered, key=lambda item: (_DIFFICULTY_ORDER[item.difficulty], item.id)
        )
        for lower, higher in zip(ladder, ladder[1:]):
            if _DIFFICULTY_ORDER[lower.difficulty] >= _DIFFICULTY_ORDER[higher.difficulty]:
                continue  # 同难度不算前驱关系，避免把并列知识强行串成链。
            relations.append(
                KnowledgeRelationSchema(
                    id=_relation_id(lower.id, higher.id, "prerequisite"),
                    source_id=lower.id,
                    target_id=higher.id,
                    relation_type="prerequisite",
                    weight=_weight_for(lower, higher, "prerequisite"),
                )
            )

        # 规则 2：同组内 id 相邻的节点互为相关。
        for left, right in zip(ordered, ordered[1:]):
            relations.append(
                KnowledgeRelationSchema(
                    id=_relation_id(left.id, right.id, "related"),
                    source_id=left.id,
                    target_id=right.id,
                    relation_type="related",
                    weight=_weight_for(left, right, "related"),
                )
            )

    # 去重 + 稳定排序：同一对节点可能同时命中两条规则，但类型不同应各留一条。
    unique = {item.id: item for item in relations}
    return [unique[key] for key in sorted(unique)]


def derive_learning_records(
    nodes: list[KnowledgeNodeSchema],
) -> dict[str, dict[str, object]]:
    """学习记录占位：只回传「无记录」状态，绝不伪造学习进度。

    真实系统中 reviewed_count / last_reviewed_at 来自用户行为写入；
    本阶段没有任何写入端点，因此这里统一给零值，并在 API 文档中注明。
    """
    return {
        node.id: {
            "id": f"learn-{node.id}",
            "knowledge_id": node.id,
            "status": "not-started",
            "reviewed_count": 0,
            "last_reviewed_at": None,
        }
        for node in nodes
    }
