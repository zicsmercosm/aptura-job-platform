"""Every per-capability model setting must reach the containers: a setting missing from docker-compose.yml is
silently ignored when set in the root .env, and that capability falls back to the default model."""
from pathlib import Path

import yaml

from app.core.config import Settings

COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def test_every_model_setting_is_passed_to_compose_services():
    compose = yaml.safe_load(COMPOSE.read_text())
    backend_env = set(compose["x-backend-env"])
    agent_env = backend_env | set(compose["services"]["live-agent"]["environment"])
    models = {name.upper() for name in Settings.model_fields if name.endswith("_model")}
    assert models, "no *_model settings found"
    missing_backend = sorted(m for m in models if m not in backend_env and not m.startswith("LIVE_INTERVIEW_STT"))
    assert not missing_backend, f"api/worker never receive: {missing_backend}"
    assert not sorted(m for m in models if m not in agent_env), "live-agent misses a model setting"


def test_provider_cutover_stops_every_service_holding_the_openrouter_key():
    """The README's provider cutover must stop every Compose service that receives OPENROUTER_API_KEY, the live
    agent included, or an old process keeps calling OpenRouter after the switch."""
    compose = yaml.safe_load(COMPOSE.read_text())
    holders = {name for name, svc in compose["services"].items()
               if "OPENROUTER_API_KEY" in (svc.get("environment") or {})}
    assert {"api", "worker", "live-agent"} <= holders
    readme = (COMPOSE.parent / "README.md").read_text()
    cutover = readme[readme.index("**Switching away from OpenRouter**"):]
    stop = next(line for line in cutover.splitlines() if line.startswith("docker compose stop "))
    ps = next(line for line in cutover.splitlines() if line.startswith("docker compose ps --all "))
    for service in holders:
        assert service in stop.split("#")[0].split(), f"cutover does not stop {service}"
        assert service in ps.split("#")[0].split(), f"cutover does not check {service}"


def test_readme_live_setup_names_what_the_agent_and_checks_need():
    """The real-provider live interview setup must name the transport and LLM provider the agent's readiness check
    requires, and the live-check URLs must follow the Compose database's configurable host port."""
    readme = (COMPOSE.parent / "README.md").read_text()
    real = readme[readme.index("- **With real providers:**"):readme.index("docker compose --profile live up -d --build")]
    for setting in ("LIVE_INTERVIEW_ENABLED=true", "LIVE_INTERVIEW_TRANSPORT=daily", "LLM_PROVIDER=openrouter",
                    "DAILY_API_KEY", "DEEPGRAM_API_KEY", "OPENROUTER_API_KEY"):
        assert setting in real, f"real-provider setup misses {setting}"
    assert "synthetic" in real, "real-provider setup must warn that LLM_PROVIDER switches the whole stack"
    checks = [line for line in readme.splitlines() if "LIVE_CHECK_DATABASE_URL=postgresql" in line]
    assert checks and all("localhost:5432" not in line for line in checks), "live-check URLs hard-code port 5432"


def test_live_checks_do_not_leave_provider_overrides_in_the_shell():
    """Exported provider settings would override .env for later `docker compose` commands from the same shell, so a
    provider cutover could recreate the API and worker still on OpenRouter. The checks scope them per command, and
    the cutover checks for leftovers and confirms the effective providers."""
    readme = (COMPOSE.parent / "README.md").read_text()
    exports = [line for line in readme.splitlines() if line.strip().startswith("export ")
               and any(k in line for k in ("LLM_PROVIDER", "EMBEDDING_PROVIDER", "AI_PROVIDER", "OPENROUTER_API_KEY"))]
    assert not exports, f"README exports provider settings: {exports}"
    cutover = readme[readme.index("**Switching away from OpenRouter**"):readme.index("**Running the extraction eval live**")]
    assert "env | grep" in cutover and "resolved_llm_provider" in cutover
    config = cutover.index("docker compose config api worker")
    assert config < cutover.index("docker compose up -d --force-recreate api worker"), \
        "the effective configuration must be checked before the new api and worker start"
    assert "_MODEL" in cutover[:config], "cutover must clear model overrides that hold OpenRouter ids"
    env_check = next(line for line in cutover.splitlines() if line.startswith("env | grep"))
    assert "grep -oE" in env_check, "the shell-override check must print variable names, never a key value"
    assert "<set: remove it>" in cutover[config:], "the compose config check must hide the OpenRouter key value"
    assert "fixture mode refuses any explicit model id" in cutover
    guide = (COMPOSE.parent / "docs" / "live-interviews.md").read_text()
    start = guide.index("LIVE_INTERVIEW_ENABLED=true docker compose --profile live up -d --build")
    assert "synthetic" in guide[start - 600:start], "live guide's real-provider start lacks the isolation warning"


def test_demo_reset_stops_every_service_that_writes_demo_data():
    """A reset deletes rooms, attempts and queue state: every long-running backend service, the live agent included,
    must be stopped first, or a running call keeps writing to records the reset removed."""
    compose = yaml.safe_load(COMPOSE.read_text())
    backend = {name for name, svc in compose["services"].items()
               if "DATABASE_URL" in (svc.get("environment") or {}) and name != "minio-init"}
    readme = (COMPOSE.parent / "README.md").read_text()
    reset = readme[readme.index("Reset the demo data"):readme.index("python -m seed --reset")]
    stop = next(line for line in reset.splitlines() if line.startswith("docker compose stop "))
    assert backend - set(stop.split("#")[0].split()) == set(), f"reset leaves running: {backend - set(stop.split())}"


def test_readme_upgrade_note_names_every_newly_forwarded_model_setting():
    """CodeRabbit on the audit PR: Compose now forwards five model settings it used to drop, so a stale value in .env
    can stop the API on the first rollout. The README's upgrade note must name each of them."""
    readme = (COMPOSE.parent / "README.md").read_text()
    note = readme.split("**Upgrading an existing Compose deployment to this release:**")[1].split("\n\n")[0]
    for name in ("ASSESSMENT_GENERATION_MODEL", "ASSISTANT_MODEL", "INTERVIEW_EVALUATION_MODEL",
                 "INTEGRITY_FOLLOWUPS_MODEL", "COMPLIANCE_ASSISTANT_MODEL"):
        assert f"`{name}`" in note, name
    # The effective configuration, not only .env: a shell export overrides .env (CodeRabbit round 3).
    assert "docker compose config api worker" in note and "env | grep" in note
    # ...checked together with the effective provider (CodeRabbit round 4).
    assert "LLM_PROVIDER" in note and "grep -E 'PROVIDER|_MODEL'" in note
    # Startup validation is not a routing check: a model call is needed before traffic (CodeRabbit round 5).
    assert "live capability check" in note
    # ...with the model values Compose uses, since the check reads backend/.env, not the root .env (round 6).
    assert "reads `backend/.env`, not the root `.env`" in note and "same five model" in note
