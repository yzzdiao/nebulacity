"""AI 层包出口（M4.1）。

对外只暴露「业务要用的东西」：异常、Provider 协议与工厂、结构化引擎、Service、
以及两个通用 Schema。具体实现细节（httpx 客户端、退避常数）留在子模块内。
"""
from app.ai.exceptions import (
    AIAuthenticationError,
    AIConfigurationError,
    AIModelUnavailableError,
    AIOutputTruncatedError,
    AIProviderError,
    AIRateLimitError,
    AIRefusalError,
    AIResponseParseError,
    AISchemaValidationError,
    AITimeoutError,
)
from app.ai.providers.base import AICompletion, AIProvider, AIRequest
from app.ai.providers.factory import build_provider
from app.ai.providers.mock import MockAIProvider
from app.ai.providers.openai_compatible import OpenAICompatibleProvider
from app.ai.schemas.base import AIResult, TokenUsage
from app.ai.schemas.common import (
    SCHEMA_REGISTRY,
    KnowledgeNodeDraft,
    KnowledgePlanDraft,
    NodeType,
    resolve_schema,
)
from app.ai.services.ai_service import AIService
from app.ai.structured import StructuredOutputEngine

__all__ = [
    "AIAuthenticationError",
    "AIConfigurationError",
    "AICompletion",
    "AIModelUnavailableError",
    "AIOutputTruncatedError",
    "AIProvider",
    "AIProviderError",
    "AIRateLimitError",
    "AIRefusalError",
    "AIRequest",
    "AIResponseParseError",
    "AIResult",
    "AISchemaValidationError",
    "AIService",
    "AITimeoutError",
    "KnowledgeNodeDraft",
    "KnowledgePlanDraft",
    "MockAIProvider",
    "NodeType",
    "OpenAICompatibleProvider",
    "SCHEMA_REGISTRY",
    "StructuredOutputEngine",
    "TokenUsage",
    "build_provider",
    "resolve_schema",
]
