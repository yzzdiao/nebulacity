"""学习记录 Schema：学习状态与复习计数（当前为 Mock 派生，非真实后端状态）。"""
from __future__ import annotations

from typing import Literal

from app.schemas._base import CamelModel
from app.schemas.building import MasteryStatus


class LearningRecordSchema(CamelModel):
    id: str
    knowledge_id: str
    status: MasteryStatus
    reviewed_count: int
    # isoformat 字符串，避免 datetime 序列化口径分歧；无记录时为 None。
    last_reviewed_at: str | None
