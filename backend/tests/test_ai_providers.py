"""Provider layer: OpenRouter client behaviour (mocked HTTP), strict schemas, and configuration rules."""
import json

import httpx
import pytest

from app.core.config import ConfigError, Settings
from app.integrations.ai import openrouter_provider as orp
from app.integrations.ai.base import AIConfigError, AIOutputError, AIOutputTruncated, AITransientError
from app.integrations.ai.schemas import CvExtractionOutput, GradeOutput
from app.integrations.ai.structured import strict_schema

KEY = "sk-or-test-not-a-real-key"
VALID = {
    "profile": {"headline": "Data engineer", "summary": None, "years_experience": 8,
                "skills": [{"name": "Python", "evidence": "Built Python data pipelines"}], "domains": [],
                "education": [], "employment": []},
    "analysis": {"seniority": "senior", "strengths": [], "gaps": [], "best_fit_domains": [], "flags": []},
}


AI_ENV = ["AI_PROVIDER", "LLM_PROVIDER", "EMBEDDING_PROVIDER", "CV_PARSER_MODEL", "GRADING_MODEL", "EMBEDDING_MODEL",
          "EMBEDDING_DIMENSIONS", "AI_TEMPERATURE", "AI_MAX_RETRIES", "ENVIRONMENT"]


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch):
    """Settings here come only from each test's arguments, never from a developer's shell or .env."""
    import os

    # pydantic-settings matches env names case-insensitively, so clear every spelling of every AI setting.
    ai_fields = {n.upper() for n in Settings.model_fields if n.startswith(("ai_", "openrouter_", "llm_", "embedding_"))}
    ai_fields |= {"CV_PARSER_MODEL", "GRADING_MODEL", *AI_ENV}
    for name in [k for k in os.environ if k.upper() in ai_fields or k.upper().startswith(("OPENROUTER_", "AI_"))]:
        monkeypatch.delenv(name, raising=False)


def S(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def settings(**kw) -> Settings:
    base = dict(llm_provider="openrouter", embedding_provider="openrouter", openrouter_api_key=KEY, ai_max_retries=2)
    base.update(kw)
    return S(**base)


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
    # No claude-haiku-5.5 endpoint lists temperature; sending it with require_parameters leaves no route (404).
    assert "temperature" not in body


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
    with pytest.raises(AIOutputTruncated, match="truncated"):  # its own type: callers may retry a smaller request
        llm.extract_cv("x" * 100)
    llm, _ = install([(200, chat("not json at all"))])
    with pytest.raises(AIOutputError) as bad:
        llm.extract_cv("x" * 100)
    assert not isinstance(bad.value, AIOutputTruncated)


def test_error_inside_200_response(mock):
    install, _ = mock
    llm, _ = install([(200, {"error": {"code": 400, "message": "upstream echoed: Ada Lovelace, Built Python"}})])
    with pytest.raises(AIOutputError, match="code 400") as exc:
        llm.extract_cv("x" * 100)
    assert "Ada" not in str(exc.value)  # provider text can echo CV content: never copied into errors


def test_embeddings_validate_dimensions_and_use_their_own_space(mock):
    install, calls = mock
    _, emb = install([(200, {"data": [{"embedding": [0.1] * 1024}], "model": "amazon/titan-embed-text-v2", "usage": {"prompt_tokens": 5, "total_tokens": 5}})])
    assert len(emb.embed("hello")) == 1024
    assert emb.space_id == "openrouter:amazon/titan-embed-text-v2:1024"
    sent = json.loads(calls[-1].content)
    assert "dimensions" not in sent
    assert sent["provider"] == {"allow_fallbacks": False, "data_collection": "deny"}
    _, emb = install([(200, {"data": [{"embedding": [0.1] * 1536}]})])
    with pytest.raises(AIOutputError, match="1536"):
        emb.embed("hello")


def test_llm_and_embedding_providers_are_independent():
    s = S(llm_provider="openrouter", openrouter_api_key=KEY, embedding_provider="fixture")
    assert (s.resolved_llm_provider, s.resolved_cv_parser_model) == ("openrouter", "anthropic/claude-haiku-5.5")
    assert (s.resolved_embedding_provider, s.resolved_embedding_model) == ("fixture", "fixture-lexical-v1")
    s = S(ai_provider="bedrock")  # legacy single switch still works
    assert s.resolved_llm_provider == s.resolved_embedding_provider == "bedrock"
    assert s.resolved_cv_parser_model == "eu.anthropic.claude-haiku-5-5"


@pytest.mark.parametrize("kw, message", [
    (dict(llm_provider="openrouter", openrouter_api_key=KEY, cv_parser_model="eu.anthropic.claude-haiku-5-5"), "not an OpenRouter model id"),
    (dict(llm_provider="bedrock", grading_model="anthropic/claude-haiku-5.5"), "looks like an OpenRouter id"),
    (dict(llm_provider="openrouter"), "OPENROUTER_API_KEY is required"),
    (dict(embedding_dimensions=1536), "EMBEDDING_DIMENSIONS must be 1024"),
    (dict(llm_provider="openrouter", openrouter_api_key=KEY, openrouter_base_url="http://openrouter.example/api/v1"), "must use https"),
    (dict(llm_provider="openrouter", openrouter_api_key=KEY, environment="production"), "trial-only provider"),
])
def test_invalid_ai_configuration_fails_at_startup(kw, message):
    with pytest.raises(ConfigError, match=message) as exc:
        S(**kw)
    assert KEY not in str(exc.value)


def test_blank_compose_values_mean_default():
    s = S(llm_provider="", cv_parser_model="", embedding_model="", ai_temperature="")
    assert s.resolved_llm_provider == "fixture" and s.ai_temperature is None


def test_valid_edge_configurations():
    arn = "arn:aws:bedrock:eu-west-2:123456789012:inference-profile/eu.anthropic.claude-haiku-5-5"
    assert S(llm_provider="bedrock", cv_parser_model=arn).resolved_cv_parser_model == arn
    S(llm_provider="openrouter", openrouter_api_key=KEY, openrouter_base_url="http://127.0.0.1:9999/api/v1")
    S(llm_provider="openrouter", openrouter_api_key=KEY, environment="trial")


def test_rejected_output_keeps_its_usage(mock):
    install, _ = mock
    llm, _ = install([(200, chat(json.dumps(VALID)[:50], finish="length"))])
    with pytest.raises(AIOutputError) as exc:
        llm.extract_cv("x" * 100)
    assert exc.value.usage["cost_usd"] == 0.00027 and "cost_usd=0.00027" in str(exc.value)


def test_validation_errors_do_not_quote_model_output(mock):
    install, _ = mock
    bad = {**VALID, "profile": {**VALID["profile"], "years_experience": "Ada Lovelace secret"}}
    llm, _ = install([(200, chat(json.dumps(bad)))])
    with pytest.raises(AIOutputError) as exc:
        llm.extract_cv("x" * 100)
    assert "Ada" not in str(exc.value)


def test_temperature_only_sent_when_configured(mock):
    install, calls = mock
    llm, _ = install([(200, chat(json.dumps(VALID)))], ai_temperature=0)
    llm.extract_cv("x" * 100)
    assert json.loads(calls[-1].content)["temperature"] == 0


def test_isolation_clears_lowercase_and_remaining_ai_settings():
    import os

    assert not [k for k in os.environ if k.upper() in {"OPENROUTER_API_KEY", "AI_TIMEOUT_SECONDS", "AI_MAX_OUTPUT_TOKENS"}]


@pytest.mark.parametrize("response", [
    (400, {"error": {"code": "Ada Lovelace built Python", "message": "x"}}),
    (200, {"error": {"code": "Ada Lovelace built Python"}}),
    (200, chat("", finish="Ada Lovelace built Python")),
    (200, chat("", finish=["Ada Lovelace"])),
    (200, chat("", finish={"Ada": "Lovelace"})),
])
def test_provider_controlled_codes_are_not_echoed_unless_they_look_like_codes(mock, response):
    install, _ = mock
    llm, _ = install([response])
    with pytest.raises((AIOutputError, AIConfigError)) as exc:
        llm.extract_cv("x" * 100)
    assert "Ada" not in str(exc.value) and "unrecognised" in str(exc.value)


def test_usage_keeps_only_identifier_shaped_ids_and_numeric_counts(mock):
    install, _ = mock
    junk = chat(json.dumps(VALID), model="Ada Lovelace wrote this", provider={"name": "Ada"}, id="gen 123 Ada")
    junk["usage"] = {"prompt_tokens": "1200 Ada", "completion_tokens": True, "total_tokens": -1, "cost": "0.1 Ada"}
    llm, _ = install([(200, junk)])
    usage = llm.extract_cv("x" * 100).usage
    assert usage["model"] is None and usage["upstream"] is None and usage["generation_id"] is None
    assert usage["prompt_tokens"] is None and usage["completion_tokens"] is None and usage["total_tokens"] is None
    assert usage["cost_usd"] is None and "Ada" not in json.dumps(usage)


def test_usage_tolerates_a_non_object_usage_field(mock):
    install, _ = mock
    llm, _ = install([(200, chat(json.dumps(VALID), usage="Ada Lovelace"))])
    usage = llm.extract_cv("x" * 100).usage
    assert usage["prompt_tokens"] is None and usage["model"] is not None
