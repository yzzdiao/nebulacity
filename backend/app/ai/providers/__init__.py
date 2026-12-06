"""Provider 包出口（M4.1）。"""
from app.ai.providers.base import AICompletion, AIProvider, AIRequest
from app.ai.providers.factory import SUPPORTED_PROVIDERS, build_provider
from app.ai.providers.mock import DEFAULT_MOCK_JSON, MockAIProvider, make_mock_provider
from app.ai.providers.openai_compatible import OpenAICompatibleProvider

__all__ = [
    "AICompletion",
    "AIProvider",
    "AIRequest",
    "DEFAULT_MOCK_JSON",
    "MockAIProvider",
    "OpenAICompatibleProvider",
    "SUPPORTED_PROVIDERS",
    "build_provider",
    "make_mock_provider",
]
