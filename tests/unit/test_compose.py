"""O docker-compose leva ao contêiner as variáveis de que a aplicação depende (D061/D062)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_app_env_carries_telegram_settings() -> None:
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    env = compose["x-app-env"]
    assert env["TELEGRAM_PROVIDER"] == "${TELEGRAM_PROVIDER:-bot_api}"
    assert {"TELEGRAM_API_BASE_URL", "TELEGRAM_TIMEOUT_SECONDS"} <= env.keys()
    example = (ROOT / ".env.example").read_text()
    assert all(f"{name}=" in example for name in env if name.startswith("TELEGRAM_"))
