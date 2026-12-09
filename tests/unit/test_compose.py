"""O docker-compose leva ao contêiner as variáveis de que a aplicação depende (D061/D062)."""

from __future__ import annotations

from pathlib import Path

import yaml

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def test_app_env_carries_telegram_settings() -> None:
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    env = compose["x-app-env"]
    assert env["TELEGRAM_PROVIDER"] == "${TELEGRAM_PROVIDER:-bot_api}"
    assert {"TELEGRAM_API_BASE_URL", "TELEGRAM_TIMEOUT_SECONDS"} <= env.keys()
    example = (ROOT / ".env.example").read_text()
    assert all(f"{name}=" in example for name in env if name.startswith("TELEGRAM_"))


def test_app_env_carries_every_llm_setting() -> None:
    """D079: sem LLM_BASE_URL no Compose, o contêiner com `openai_compatible` não sobe
    ("LLM_BASE_URL e LLM_MODEL são obrigatórios"). Todo campo `llm_*` da configuração chega ao
    contêiner e está documentado no .env.example."""
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    env = compose["x-app-env"]
    fields = {name.upper() for name in Settings.model_fields if name.startswith("llm_")}
    missing = fields - env.keys()
    assert not missing, f"faltam no docker-compose: {sorted(missing)}"
    assert env["LLM_BASE_URL"] == "${LLM_BASE_URL:-}"
    assert env["LLM_REASONING_EFFORT"] == "${LLM_REASONING_EFFORT:-none}"
    assert env["LLM_TIMEOUT_SECONDS"] == "${LLM_TIMEOUT_SECONDS:-20}"
    example = (ROOT / ".env.example").read_text()
    for name in ("LLM_BASE_URL", "LLM_REASONING_EFFORT", "LLM_TIMEOUT_SECONDS"):
        assert f"\n{name}=" in example


def test_app_env_carries_webchat_limits() -> None:
    """D082: limites do chat do site chegam ao contêiner e estão no .env.example."""
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    env = compose["x-app-env"]
    fields = {name.upper() for name in Settings.model_fields if name.startswith("webchat_")}
    assert fields and fields <= env.keys()
    example = (ROOT / ".env.example").read_text()
    assert all(f"{name}=" in example for name in fields)
