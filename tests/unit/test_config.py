import pytest
from pydantic import ValidationError

from app.core.config import TIMEZONE, Environment, Settings, get_settings
from tests.conftest import make_settings, production_settings


def test_timezone_is_sao_paulo() -> None:
    assert TIMEZONE.key == "America/Sao_Paulo"


def test_short_secret_key_is_rejected() -> None:
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        make_settings(secret_key="curta")


def test_reads_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "s" * 40)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db:5432/x")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("DATA_ENCRYPTION_KEYS", "k1:" + "A" * 43 + "=")
    monkeypatch.setenv("ENV", "staging")
    get_settings.cache_clear()
    try:
        settings = get_settings()
    finally:
        get_settings.cache_clear()
    assert settings.env is Environment.STAGING
    assert settings.is_production_like
    assert "s" * 40 not in repr(settings)


def test_settings_are_immutable(settings: Settings) -> None:
    with pytest.raises(ValidationError):
        settings.log_level = "DEBUG"  # type: ignore[misc]


def test_production_refuses_fake_adapters() -> None:
    with pytest.raises(ValidationError, match="WHATSAPP_PROVIDER=fake"):
        make_settings(env=Environment.PRODUCTION)


def test_production_requires_secrets() -> None:
    with pytest.raises(ValidationError, match="TRANSCRIBER_API_KEY, LLM_API_KEY"):
        make_settings(
            env=Environment.PRODUCTION,
            whatsapp_provider="cloud_api",
            transcriber_provider="openai_compatible",
            llm_provider="anthropic",
            llm_model="claude-opus-5-5",
        )


def test_production_with_everything_configured() -> None:
    assert production_settings().is_production_like


def test_debounce_window_must_be_consistent() -> None:
    with pytest.raises(ValidationError, match="DEBOUNCE_MAX_SECONDS"):
        make_settings(debounce_quiet_seconds=10, debounce_max_seconds=5)


def test_production_refuses_fake_llm() -> None:
    with pytest.raises(ValidationError, match="LLM_PROVIDER=fake"):
        production_settings(llm_provider="fake")


def test_production_requires_the_erasure_ledger() -> None:
    with pytest.raises(ValidationError, match="ERASURE_LEDGER_PATH"):
        production_settings(erasure_ledger_path=None)


def test_tenant_rate_limit_defaults_to_off() -> None:
    """D066: a cota por imobiliária vem desligada (0) — zero impacto em dev/testes."""
    assert make_settings().tenant_rate_limit_per_minute == 0


@pytest.mark.parametrize(
    "url",
    [
        "https://localhost",
        "http://app.exemplo.com.br",
        "https://127.0.0.1:8443",
        "app",
        "",
        "https://[::1]",
        "https://0.0.0.0",
        "https://10.0.0.5",
        "https://painel.localhost",
    ],
)
def test_production_requires_a_public_https_base_url(url: str) -> None:
    """D090: em produção os links (convite, senha, Google, chat do site) saem do domínio público."""
    with pytest.raises(ValidationError, match="PUBLIC_BASE_URL"):
        production_settings(public_base_url=url)


def test_development_accepts_localhost_base_url() -> None:
    assert make_settings(public_base_url="https://localhost:8443").public_base_url


@pytest.mark.parametrize(
    ("client_id", "secret"), [("id.apps.googleusercontent.com", ""), ("", "segredo")]
)
def test_half_configured_google_oauth_is_refused(client_id: str, secret: str) -> None:
    """D090: cliente OAuth pela metade falharia só quando o corretor clicasse em conectar."""
    both = "GOOGLE_OAUTH_CLIENT_ID e GOOGLE_OAUTH_CLIENT_SECRET"
    with pytest.raises(ValidationError, match=both):
        make_settings(google_oauth_client_id=client_id, google_oauth_client_secret=secret or None)


def test_google_oauth_both_or_neither_is_accepted() -> None:
    assert make_settings().google_oauth_client_id == ""
    both = make_settings(google_oauth_client_id="id", google_oauth_client_secret="segredo")
    assert both.google_oauth_client_id == "id"


def test_production_requires_the_app_jwt_secret() -> None:
    """D098: em produção a chave dos tokens do app é própria, não derivada do SECRET_KEY."""
    with pytest.raises(ValidationError, match="APP_JWT_SECRET"):
        production_settings(app_jwt_secret=None)


def test_short_app_jwt_secret_is_rejected() -> None:
    with pytest.raises(ValidationError, match="APP_JWT_SECRET precisa ter"):
        make_settings(app_jwt_secret="curta")


def test_fcm_push_needs_project_and_credentials() -> None:
    with pytest.raises(ValidationError, match="FCM_PROJECT_ID e FCM_CREDENTIALS_FILE"):
        make_settings(push_provider="fcm", fcm_project_id="projeto")
    configured = make_settings(
        push_provider="fcm", fcm_project_id="projeto", fcm_credentials_file="/run/fcm.json"
    )
    assert configured.push_provider == "fcm"


def test_app_defaults_are_safe() -> None:
    settings = make_settings()
    assert settings.push_provider == "fake"
    assert settings.app_jwt_issuer == "rental-desk-ai"
    assert settings.app_jwt_secret is None
