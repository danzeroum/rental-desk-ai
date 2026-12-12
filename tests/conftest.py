"""Fixtures compartilhadas.

Testes de integração usam Postgres e Redis reais, apontados por
TEST_DATABASE_URL / TEST_DATABASE_ADMIN_URL / TEST_REDIS_URL
(padrão: `make test-deps-up`).
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from app.core.config import Environment, Settings

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://rentaldesk_app:app_pw@localhost:55432/rentaldesk_test"
)
TEST_DATABASE_MIGRATION_URL = os.environ.get(
    "TEST_DATABASE_MIGRATION_URL",
    "postgresql://rentaldesk_owner:owner_pw@localhost:55432/rentaldesk_test",
)
TEST_DATABASE_OPS_URL = os.environ.get(
    "TEST_DATABASE_OPS_URL", "postgresql://rentaldesk_ops:ops_pw@localhost:55432/rentaldesk_test"
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:56379/15")
TEST_SECRET_KEY = "x" * 48
TEST_ENCRYPTION_KEYS = "k1:QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE="  # 32 bytes "A", só testes


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "env": Environment.TEST,
        "secret_key": TEST_SECRET_KEY,
        "data_encryption_keys": TEST_ENCRYPTION_KEYS,
        "whatsapp_app_secret": "segredo-do-app-de-teste",
        "whatsapp_verify_token": "token-de-verificacao",
        "database_url": TEST_DATABASE_URL,
        "redis_url": TEST_REDIS_URL,
        "health_timeout_seconds": 1.0,
        "media_storage_dir": str(Path(tempfile.gettempdir()) / "rentaldesk-test-media"),
        # O relógio dos testes fica parado: o balde do app nunca recarregaria. Desligado aqui;
        # tests/integration/test_app_rate_limit.py liga e prova o limite.
        "app_api_rate_per_minute": 0,
    }
    values.update(overrides)
    return Settings.model_validate(values)


def production_settings(**overrides: object) -> Settings:
    """Produção com todos os obrigatórios preenchidos (provedores reais, segredos)."""
    values: dict[str, object] = {
        "env": Environment.PRODUCTION,
        "whatsapp_provider": "cloud_api",
        "transcriber_provider": "openai_compatible",
        "transcriber_api_key": "chave-de-teste",
        "llm_provider": "anthropic",
        "llm_model": "claude-opus-5-5",
        "llm_api_key": "chave-de-teste",
        "erasure_ledger_path": "/var/lib/rentaldesk/erasures/erasures.jsonl",
        "public_base_url": "https://app.exemplo.com.br",
        "app_jwt_secret": "j" * 48,
    }
    values.update(overrides)
    return make_settings(**values)


@pytest.fixture
def settings() -> Settings:
    return make_settings()
