from functools import lru_cache

from app.core.config import get_settings
from app.integrations.ai.base import AIProvider


@lru_cache
def get_ai() -> AIProvider:
    if get_settings().ai_provider == "bedrock":
        from app.integrations.ai.bedrock_provider import BedrockProvider

        return BedrockProvider()
    from app.integrations.ai.fixture_provider import FixtureProvider

    return FixtureProvider()
