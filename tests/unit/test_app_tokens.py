"""Tokens do app móvel (D098): JWT HS256 de 15 min, etapas de 5 min e refresh com prefixo."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core import app_tokens
from app.core.app_tokens import (
    ACCESS_TTL,
    REFRESH_TTL,
    STEP_TTL,
    AppTokens,
    TokenError,
    jwt_key,
    parse_refresh,
)
from tests.conftest import make_settings

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
KEY = b"k" * 48


def _tokens(at: datetime = NOW, key: bytes = KEY) -> AppTokens:
    return AppTokens(key, issuer="rental-desk-ai", clock=lambda: at)


def _ids() -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    return uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def test_session_limits_follow_the_product_decision() -> None:
    assert timedelta(minutes=15) == ACCESS_TTL
    assert timedelta(days=30) == REFRESH_TTL
    assert timedelta(minutes=5) == STEP_TTL


def test_access_token_round_trip_carries_only_ids_and_role() -> None:
    user, tenant, sid = _ids()
    token, expires_in = _tokens().access(user_id=user, tenant_id=tenant, role="gestor", sid=sid)
    assert expires_in == 900
    claims = _tokens(NOW + timedelta(minutes=14)).verify_access(token)
    assert (claims.user_id, claims.tenant_id, claims.role, claims.sid) == (user, tenant, "gestor",
                                                                            sid)  # fmt: skip
    payload = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
    assert set(payload) == {"iss", "aud", "sub", "tid", "sid", "role", "iat", "exp", "jti"}


def test_access_token_expires_after_15_minutes() -> None:
    user, tenant, sid = _ids()
    token, _ = _tokens().access(user_id=user, tenant_id=tenant, role="corretor", sid=sid)
    with pytest.raises(TokenError) as error:
        _tokens(NOW + ACCESS_TTL + timedelta(seconds=1)).verify_access(token)
    assert error.value.code == "UNAUTHENTICATED"


def test_tampered_or_foreign_tokens_are_refused() -> None:
    user, tenant, sid = _ids()
    token, _ = _tokens().access(user_id=user, tenant_id=tenant, role="corretor", sid=sid)
    header, payload, signature = token.split(".")
    forged = json.loads(base64.urlsafe_b64decode(payload + "=="))
    forged["role"] = "gestor"
    raw = base64.urlsafe_b64encode(json.dumps(forged).encode()).rstrip(b"=").decode()
    for bad in (
        f"{header}.{raw}.{signature}",  # papel trocado
        token[:-2] + ("AA" if token[-2:] != "AA" else "BB"),  # assinatura mexida
        "não-é-jwt",
        "",
    ):
        with pytest.raises(TokenError):
            _tokens().verify_access(bad)
    with pytest.raises(TokenError):
        _tokens(key=b"z" * 48).verify_access(token)  # outra chave


def test_alg_none_is_refused() -> None:
    header = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode()
    user, tenant, sid = _ids()
    token, _ = _tokens().access(user_id=user, tenant_id=tenant, role="gestor", sid=sid)
    _, payload, _ = token.split(".")
    with pytest.raises(TokenError):
        _tokens().verify_access(f"{header}.{payload}.")


def test_step_tokens_last_5_minutes_and_do_not_mix() -> None:
    user = uuid.uuid4()
    mfa = _tokens().mfa(user)
    assert _tokens(NOW + timedelta(minutes=4)).verify_mfa(mfa) == user
    with pytest.raises(TokenError) as error:
        _tokens(NOW + STEP_TTL + timedelta(seconds=1)).verify_mfa(mfa)
    assert error.value.code == "MFA_EXPIRED"
    choice = _tokens().choice(user)
    assert _tokens().verify_choice(choice) == user
    with pytest.raises(TokenError):
        _tokens().verify_choice(mfa)  # a etapa da senha não pula a do código
    with pytest.raises(TokenError):
        _tokens().verify_mfa(choice)
    user2, tenant, sid = _ids()
    access, _ = _tokens().access(user_id=user2, tenant_id=tenant, role="gestor", sid=sid)
    with pytest.raises(TokenError):
        _tokens().verify_mfa(access)
    with pytest.raises(TokenError):
        _tokens().verify_access(mfa)


def test_issuer_must_match() -> None:
    user, tenant, sid = _ids()
    token, _ = _tokens().access(user_id=user, tenant_id=tenant, role="gestor", sid=sid)
    other = AppTokens(KEY, issuer="outro-servidor", clock=lambda: NOW)
    with pytest.raises(TokenError):
        other.verify_access(token)


def test_refresh_carries_the_tenant_prefix_and_only_the_hash_is_kept() -> None:
    tenant = uuid.uuid4()
    token, secret_hash = app_tokens.new_refresh(tenant)
    prefix, secret = token.split(".", 1)
    assert prefix == str(tenant)
    assert len(secret) >= 43  # 32 bytes em base64url
    assert secret not in secret_hash
    assert parse_refresh(token) == (tenant, secret_hash)
    other, other_hash = app_tokens.new_refresh(tenant)
    assert other != token
    assert other_hash != secret_hash


@pytest.mark.parametrize(
    "bad", ["", "sem-ponto", "nao-uuid.segredo", f"{uuid.uuid4()}.", f"{uuid.uuid4()}.curto"]
)
def test_malformed_refresh_is_invalid(bad: str) -> None:
    with pytest.raises(TokenError) as error:
        parse_refresh(bad)
    assert error.value.code == "REFRESH_INVALID"


def test_jwt_key_uses_dedicated_secret_or_derives_from_secret_key() -> None:
    dedicated = jwt_key(make_settings(app_jwt_secret="d" * 40))
    assert dedicated == b"d" * 40
    derived = jwt_key(make_settings())
    assert len(derived) == 32
    assert derived != make_settings().secret_key.get_secret_value().encode()
    assert jwt_key(make_settings()) == derived  # estável entre processos
