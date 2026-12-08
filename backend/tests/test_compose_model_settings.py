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
