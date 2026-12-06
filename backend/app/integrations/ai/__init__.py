"""Factories for the configured LLM and embedding providers (chosen independently, see app.core.config)."""
from functools import lru_cache

from app.core.config import get_settings
from app.integrations.ai.base import EmbeddingProvider, LLMProvider


@lru_cache
def get_llm() -> LLMProvider:
    name = get_settings().resolved_llm_provider
    if name == "openrouter":
        from app.integrations.ai.openrouter_provider import OpenRouterLLM

        return OpenRouterLLM()
    if name == "bedrock":
        from app.integrations.ai.bedrock_provider import BedrockLLM

        return BedrockLLM()
    from app.integrations.ai.fixture_provider import FixtureLLM

    return FixtureLLM()


@lru_cache
def get_embedder() -> EmbeddingProvider:
    name = get_settings().resolved_embedding_provider
    if name == "openrouter":
        from app.integrations.ai.openrouter_provider import OpenRouterEmbedder

        return OpenRouterEmbedder()
    if name == "bedrock":
        from app.integrations.ai.bedrock_provider import BedrockEmbedder

        return BedrockEmbedder()
    from app.integrations.ai.fixture_provider import FixtureEmbedder

    return FixtureEmbedder()
