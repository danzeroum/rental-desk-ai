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


def test_app_env_carries_importer_limit() -> None:
    """D116 e D118: os limites do importador (imóveis da planilha e tamanho do feed XML) chegam
    ao contêiner e estão no .env.example."""
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    env = compose["x-app-env"]
    fields = {name.upper() for name in Settings.model_fields if name.startswith("importer_")}
    assert fields == {"IMPORTER_MAX_PROPERTIES", "IMPORTER_MAX_FEED_BYTES"}
    assert fields <= env.keys()
    assert env["IMPORTER_MAX_PROPERTIES"] == "${IMPORTER_MAX_PROPERTIES:-3000}"
    assert env["IMPORTER_MAX_FEED_BYTES"] == "${IMPORTER_MAX_FEED_BYTES:-31457280}"
    example = (ROOT / ".env.example").read_text()
    assert "\nIMPORTER_MAX_PROPERTIES=3000\n" in example
    assert "\nIMPORTER_MAX_FEED_BYTES=31457280\n" in example


def test_long_running_services_restart_and_report_health() -> None:
    """D087: todo serviço de longa duração volta sozinho se o processo cair, e os críticos têm
    healthcheck; o do app testa a prontidão (Postgres e Redis), não só o processo."""
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    common = compose["x-app-common"]
    services = compose["services"]
    for name in ("caddy", "app", "worker", "scheduler", "postgres", "redis", "backup"):
        restart = services[name].get("restart") or common.get("restart")
        assert restart == "unless-stopped", name
    for name in ("caddy", "app", "worker", "scheduler", "postgres", "redis"):
        assert services[name].get("healthcheck"), name
    probe = " ".join(services["app"]["healthcheck"]["test"])
    assert "/health'" in probe and "/health/live" not in probe
    assert services["worker"]["stop_grace_period"] == "30s"


# Só o agendador (papel de operação, D058) recebe esta; está no serviço, não no bloco comum.
SCHEDULER_ONLY = {"DATABASE_OPS_URL"}


def test_every_setting_reaches_the_container_and_is_documented() -> None:
    """D090: toda variável da configuração chega ao contêiner (x-app-env) e está no .env.example,
    ainda que comentada com o padrão. Uma variável nova sem isso falha aqui, não no piloto."""
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    env = compose["x-app-env"]
    fields = {name.upper() for name in Settings.model_fields} - SCHEDULER_ONLY
    assert not fields - env.keys(), f"faltam no docker-compose: {sorted(fields - env.keys())}"
    example = (ROOT / ".env.example").read_text()
    undocumented = sorted(name for name in fields if f"{name}=" not in example)
    assert not undocumented, f"faltam no .env.example: {undocumented}"
    scheduler = compose["services"]["scheduler"]["environment"]
    assert "DATABASE_OPS_URL" in scheduler


def test_app_env_carries_mobile_app_settings() -> None:
    """D098: chave dos tokens do app e push chegam ao contêiner e estão no .env.example."""
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    env = compose["x-app-env"]
    prefixes = ("app_jwt_", "push_", "fcm_")
    fields = {name.upper() for name in Settings.model_fields if name.startswith(prefixes)}
    assert fields == {
        "APP_JWT_SECRET", "APP_JWT_ISSUER", "PUSH_PROVIDER", "FCM_PROJECT_ID",
        "FCM_CREDENTIALS_FILE",
    }  # fmt: skip
    assert fields <= env.keys()
    assert env["PUSH_PROVIDER"] == "${PUSH_PROVIDER:-fake}"
    example = (ROOT / ".env.example").read_text()
    assert all(f"\n{name}=" in example for name in fields)


def test_media_lives_in_a_named_volume_for_every_app_service() -> None:
    """D101: as imagens do chat sobrevivem a `make up --build` (volume nomeado, não a camada
    do contêiner, que é `read_only`) e a API, o worker e o scheduler veem a mesma pasta."""
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    target = compose["x-app-env"]["MEDIA_STORAGE_DIR"]
    assert target == "/var/lib/rentaldesk/media"
    assert "media" in compose["volumes"]
    for name in ("app", "worker", "scheduler"):
        service = compose["services"][name]
        assert service.get("read_only") is True
        assert f"media:{target}" in service["volumes"], name
    dockerfile = (ROOT / "deploy" / "Dockerfile").read_text()
    assert f"install -d -o app -g app -m 0700 {target}" in dockerfile
    example = (ROOT / ".env.example").read_text()
    assert "\nMEDIA_STORAGE_DIR=" in example and "\nMEDIA_RETENTION_DAYS=" in example


def test_caddy_accepts_a_full_size_image_upload() -> None:
    """D101: 5 MB de imagem + o envelope multipart cabem no limite de corpo do Caddy."""
    import re  # noqa: PLC0415

    from app.domain.media import MAX_BYTES  # noqa: PLC0415

    caddyfile = (ROOT / "deploy" / "Caddyfile").read_text()
    found = re.search(r"max_size\s+(\d+)MB", caddyfile)
    assert found, "Caddyfile sem request_body max_size"
    assert int(found.group(1)) * 1024 * 1024 >= MAX_BYTES + 1024 * 1024


def test_backup_redis_url_names_the_default_user() -> None:
    """O `redis-cli -u` do Alpine (heartbeat do backup) dá WRONGPASS sem usuário explícito."""
    compose = yaml.safe_load((ROOT / "deploy" / "docker-compose.yml").read_text())
    url = compose["services"]["backup"]["environment"]["REDIS_URL"]
    assert url == "redis://default:${REDIS_PASSWORD:?}@redis:6379/0"
