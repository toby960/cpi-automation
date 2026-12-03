from __future__ import annotations

from functools import lru_cache

from app.ai.providers.base import LLMProvider
from app.ai.providers.mock import MockLLMProvider
from app.ai.providers.openai_provider import OpenAIProvider
from app.core.config import LLMProviderName, get_settings


@lru_cache(maxsize=1)
def get_llm_provider() -> LLMProvider:
    settings = get_settings()
    if settings.llm_provider is LLMProviderName.OPENAI:
        return OpenAIProvider(
            api_key=settings.openai_api_key.get_secret_value(),
            model=settings.openai_model,
            timeout_seconds=settings.openai_timeout_seconds,
        )
    return MockLLMProvider()
