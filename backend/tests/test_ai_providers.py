"""Provider layer: OpenRouter client behaviour (mocked HTTP), strict schemas, and configuration rules."""
import json

import httpx
import pytest

from app.core.config import ConfigError, Settings
from app.integrations.ai import openrouter_provider as orp
from app.integrations.ai.base import AIConfigError, AIOutputError, AITransientError
from app.integrations.ai.schemas import CvExtractionOutput, GradeOutput
from app.integrations.ai.structured import strict_schema

KEY = "sk-or-test-not-a-real-key"
VALID = {
    "profile": {"headline": "Data engineer", "summary": None, "years_experience": 8,
                "skills": [{"name": "Python", "evidence": "Built Python data pipelines"}], "domains": [],
                "education": [], "employment": []},
    "analysis": {"seniority": "senior", "strengths": [], "gaps": [], "best_fit_domains": [], "flags": []},
}


def settings(**kw) -> Settings:
    base = dict(llm_provider="openrouter", embedding_provider="openrouter", openrouter_api_key=KEY, ai_max_retries=2)
    base.update(kw)
    return Settings(**base)


def chat(content, finish="stop", **extra):
    return {"id": "gen-1", "model": "anthropic/claude-haiku-5.5", "provider": "Anthropic",
            "choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 300, "total_tokens": 1500, "cost": 0.00027}, **extra}


@pytest.fixture
def mock(monkeypatch):
    """Returns (install, calls): install(responses, **settings) builds an LLM and embedder over a mock transport."""
    calls: list[httpx.Request] = []

    def install(responses, **kw):
        s = settings(**kw)
        monkeypatch.setattr(orp, "get_settings", lambda: s)
        queue = list(responses)

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            item = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(item, Exception):
                raise item
            status, body = item
            return httpx.Response(status, json=body, headers={"retry-after": "0"} if status == 429 else {})

        client = orp.OpenRouterClient(transport=httpx.MockTransport(handler), sleep=lambda _: None)
        return orp.OpenRouterLLM(client), orp.OpenRouterEmbedder(client)

    return install, calls


def test_strict_schema_closes_every_object():
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert sorted(node["required"]) == sorted(node["properties"])
            assert not {"default", "minimum", "maximum"} & node.keys()
            if "$ref" in node:
                assert list(node) == ["$ref"]
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for model in (CvExtractionOutput, GradeOutput):
        walk(strict_schema(model))


def test_extraction_success_sends_strict_request_and_tracks_usage(mock):
    install, calls = mock
    llm, _ = install([(200, chat(json.dumps(VALID)))])
    res = llm.extract_cv("Ada Lovelace. Built Python data pipelines. " * 3)
    assert res.source == "ai" and res.model_id == "anthropic/claude-haiku-5.5"
    assert res.output.profile.skills[0].name == "Python"
    assert res.usage["cost_usd"] == 0.00027 and res.usage["prompt_tokens"] == 1200 and res.usage["upstream"] == "Anthropic"
    assert res.usage["attempts"] == 1 and res.usage["latency_ms"] >= 0
    req = calls[0]
    assert req.url.path.endswith("/chat/completions")
    assert req.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(req.content)
    assert body["response_format"]["type"] == "json_schema" and body["response_format"]["json_schema"]["strict"] is True
    assert body["provider"] == {"require_parameters": True, "allow_fallbacks": False, "data_collection": "deny"}
    assert body["temperature"] == 0


def test_retries_rate_limit_then_succeeds(mock):
    install, calls = mock
    llm, _ = install([(429, {"error": {"code": 429, "message": "slow down"}}), (200, chat(json.dumps(VALID)))])
    assert llm.extract_cv("x" * 100).usage["attempts"] == 2
    assert len(calls) == 2


def test_timeouts_are_bounded(mock):
    install, calls = mock
    llm, _ = install([httpx.ReadTimeout("slow")])
    with pytest.raises(AITransientError, match="after 3 attempt"):
        llm.extract_cv("x" * 100)
    assert len(calls) == 3  # first try + AI_MAX_RETRIES=2


def test_server_errors_exhaust_retries(mock):
    install, calls = mock
    llm, _ = install([(503, {"error": {"code": 503, "message": "overloaded"}})])
    with pytest.raises(AITransientError):
        llm.grade_answer("Q", [{"criterion": "Accuracy"}], "answer")
    assert len(calls) == 3


@pytest.mark.parametrize("status", [401, 402, 404])
def test_auth_and_credit_errors_fail_fast_without_leaking_the_key(mock, status):
    install, calls = mock
    llm, _ = install([(status, {"error": {"code": status, "message": "nope"}})])
    with pytest.raises(AIConfigError) as exc:
        llm.extract_cv("x" * 100)
    assert len(calls) == 1 and KEY not in str(exc.value)


def test_invalid_structured_output_is_rejected(mock):
    install, _ = mock
    llm, _ = install([(200, chat('{"profile": {"skills": "not a list"}}'))])
    with pytest.raises(AIOutputError, match="validation"):
        llm.extract_cv("x" * 100)
    llm, _ = install([(200, chat("not json at all"))])
    with pytest.raises(AIOutputError):
        llm.extract_cv("x" * 100)


def test_truncated_output_is_rejected(mock):
    install, _ = mock
    llm, _ = install([(200, chat(json.dumps(VALID)[:50], finish="length"))])
    with pytest.raises(AIOutputError, match="truncated"):
        llm.extract_cv("x" * 100)


def test_error_inside_200_response(mock):
    install, _ = mock
    llm, _ = install([(200, {"error": {"code": 400, "message": "provider rejected schema"}})])
    with pytest.raises(AIOutputError, match="provider rejected schema"):
        llm.extract_cv("x" * 100)


def test_embeddings_validate_dimensions_and_use_their_own_space(mock):
    install, calls = mock
    _, emb = install([(200, {"data": [{"embedding": [0.1] * 1024}], "model": "amazon/titan-embed-text-v2", "usage": {"prompt_tokens": 5, "total_tokens": 5}})])
    assert len(emb.embed("hello")) == 1024
    assert emb.space_id == "openrouter:amazon/titan-embed-text-v2:1024"
    assert "dimensions" not in json.loads(calls[-1].content)
    _, emb = install([(200, {"data": [{"embedding": [0.1] * 1536}]})])
    with pytest.raises(AIOutputError, match="1536"):
        emb.embed("hello")


def test_llm_and_embedding_providers_are_independent():
    s = Settings(llm_provider="openrouter", openrouter_api_key=KEY, embedding_provider="fixture")
    assert (s.resolved_llm_provider, s.resolved_cv_parser_model) == ("openrouter", "anthropic/claude-haiku-5.5")
    assert (s.resolved_embedding_provider, s.resolved_embedding_model) == ("fixture", "fixture-lexical-v1")
    s = Settings(ai_provider="bedrock")  # legacy single switch still works
    assert s.resolved_llm_provider == s.resolved_embedding_provider == "bedrock"
    assert s.resolved_cv_parser_model == "eu.anthropic.claude-haiku-5-5"


@pytest.mark.parametrize("kw, message", [
    (dict(llm_provider="openrouter", openrouter_api_key=KEY, cv_parser_model="eu.anthropic.claude-haiku-5-5"), "not an OpenRouter model id"),
    (dict(llm_provider="bedrock", grading_model="anthropic/claude-haiku-5.5"), "looks like an OpenRouter id"),
    (dict(llm_provider="openrouter"), "OPENROUTER_API_KEY is required"),
    (dict(embedding_dimensions=1536), "EMBEDDING_DIMENSIONS must be 1024"),
])
def test_invalid_ai_configuration_fails_at_startup(kw, message):
    with pytest.raises(ConfigError, match=message) as exc:
        Settings(**kw)
    assert KEY not in str(exc.value)


def test_blank_compose_values_mean_default():
    s = Settings(llm_provider="", cv_parser_model="", embedding_model="")
    assert s.resolved_llm_provider == "fixture"
