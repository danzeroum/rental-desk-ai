"""Tokens do app móvel da equipe (D098).

- Access token: JWT HS256 de 15 min com `sub` (pessoa), `tid` (imobiliária), `role` e `sid`
  (família da sessão). O `sid` é conferido no banco a cada requisição: encerrar a sessão vale
  na hora, sem esperar o JWT vencer.
- Etapas do login (`mfa_token`, `choice_token`): JWT de 5 min com público próprio; um não
  serve no lugar do outro nem do access token.
- Refresh: `<tenant_id>.<segredo de 32 bytes>`. O prefixo diz a imobiliária (RLS antes da
  consulta, sem BYPASSRLS); o banco guarda só o SHA-256 do segredo.

JWT com a biblioteca padrão (`hmac`): só HS256, cabeçalho conferido, sem `alg: none`.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from app.core.config import Settings

ACCESS_TTL: Final = timedelta(minutes=15)
REFRESH_TTL: Final = timedelta(days=30)
STEP_TTL: Final = timedelta(minutes=5)

AUD_ACCESS: Final = "app-access"
AUD_MFA: Final = "app-mfa"
AUD_CHOICE: Final = "app-choice"
_HEADER: Final = {"alg": "HS256", "typ": "JWT"}
_REFRESH_SECRET_BYTES: Final = 32
_MIN_REFRESH_SECRET: Final = 40

Clock = Callable[[], datetime]


class TokenError(Exception):
    """Token recusado. `code` é o código do contrato da API."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class AccessClaims:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str
    sid: uuid.UUID


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _utcnow() -> datetime:
    return datetime.now(UTC)


def jwt_key(settings: Settings) -> bytes:
    """Chave própria (`APP_JWT_SECRET`) ou, sem ela, derivada do SECRET_KEY por HMAC: uma chave
    vazada do app não abre o cookie do painel, e vice-versa."""
    if settings.app_jwt_secret is not None and settings.app_jwt_secret.get_secret_value():
        return settings.app_jwt_secret.get_secret_value().encode()
    base = settings.secret_key.get_secret_value().encode()
    return hmac.new(base, b"rental-desk-ai/app-jwt/v1", hashlib.sha256).digest()


class AppTokens:
    def __init__(self, key: bytes, *, issuer: str, clock: Clock = _utcnow) -> None:
        self._key, self.issuer, self.clock = key, issuer, clock

    # --- JWT ----------------------------------------------------------------------------

    def _sign(self, signing_input: bytes) -> str:
        return _b64(hmac.new(self._key, signing_input, hashlib.sha256).digest())

    def _encode(self, audience: str, ttl: timedelta, claims: dict[str, Any]) -> str:
        now = self.clock()
        body = {
            "iss": self.issuer, "aud": audience, "iat": int(now.timestamp()),
            "exp": int((now + ttl).timestamp()), "jti": secrets.token_urlsafe(12), **claims,
        }  # fmt: skip
        head = _b64(json.dumps(_HEADER, separators=(",", ":")).encode())
        payload = _b64(json.dumps(body, separators=(",", ":")).encode())
        signing_input = f"{head}.{payload}".encode()
        return f"{head}.{payload}.{self._sign(signing_input)}"

    def _decode(self, token: str, audience: str, *, expired_code: str) -> dict[str, Any]:
        invalid = TokenError("UNAUTHENTICATED")
        parts = token.split(".") if token else []
        if len(parts) != 3:  # noqa: PLR2004 - cabeçalho, corpo e assinatura
            raise invalid
        head, payload, signature = parts
        if not hmac.compare_digest(self._sign(f"{head}.{payload}".encode()), signature):
            raise invalid
        try:
            header = json.loads(_unb64(head))
            body = json.loads(_unb64(payload))
        except (ValueError, binascii.Error) as exc:
            raise invalid from exc
        if header != _HEADER or not isinstance(body, dict):
            raise invalid
        if body.get("iss") != self.issuer or body.get("aud") != audience:
            raise invalid
        exp = body.get("exp")
        if not isinstance(exp, int) or self.clock().timestamp() >= exp:
            raise TokenError(expired_code)
        return body

    # --- Access token ---------------------------------------------------------------------

    def access(
        self, *, user_id: uuid.UUID, tenant_id: uuid.UUID, role: str, sid: uuid.UUID
    ) -> tuple[str, int]:
        token = self._encode(
            AUD_ACCESS, ACCESS_TTL,
            {"sub": str(user_id), "tid": str(tenant_id), "sid": str(sid), "role": role},
        )  # fmt: skip
        return token, int(ACCESS_TTL.total_seconds())

    def verify_access(self, token: str) -> AccessClaims:
        body = self._decode(token, AUD_ACCESS, expired_code="UNAUTHENTICATED")
        try:
            return AccessClaims(
                user_id=uuid.UUID(str(body["sub"])), tenant_id=uuid.UUID(str(body["tid"])),
                role=str(body["role"]), sid=uuid.UUID(str(body["sid"])),
            )  # fmt: skip
        except (KeyError, ValueError) as exc:
            raise TokenError("UNAUTHENTICATED") from exc

    # --- Etapas do login ------------------------------------------------------------------

    def mfa(self, user_id: uuid.UUID) -> str:
        return self._encode(AUD_MFA, STEP_TTL, {"sub": str(user_id)})

    def verify_mfa(self, token: str) -> uuid.UUID:
        return self._step_user(token, AUD_MFA)

    def choice(self, user_id: uuid.UUID) -> str:
        return self._encode(AUD_CHOICE, STEP_TTL, {"sub": str(user_id)})

    def verify_choice(self, token: str) -> uuid.UUID:
        return self._step_user(token, AUD_CHOICE)

    def _step_user(self, token: str, audience: str) -> uuid.UUID:
        try:
            body = self._decode(token, audience, expired_code="MFA_EXPIRED")
        except TokenError as exc:
            raise TokenError("MFA_EXPIRED") from exc
        try:
            return uuid.UUID(str(body["sub"]))
        except (KeyError, ValueError) as exc:
            raise TokenError("MFA_EXPIRED") from exc


# --- Refresh token --------------------------------------------------------------------------


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def new_refresh(tenant_id: uuid.UUID) -> tuple[str, str]:
    """Novo refresh (`<tenant_id>.<segredo>`) e o hash que vai para o banco."""
    secret = secrets.token_urlsafe(_REFRESH_SECRET_BYTES)
    return f"{tenant_id}.{secret}", hash_secret(secret)


def parse_refresh(token: str) -> tuple[uuid.UUID, str]:
    """Imobiliária do prefixo e hash do segredo. Formato errado → `REFRESH_INVALID`."""
    prefix, _, secret = (token or "").partition(".")
    if len(secret) < _MIN_REFRESH_SECRET:
        raise TokenError("REFRESH_INVALID")
    try:
        tenant_id = uuid.UUID(prefix)
    except ValueError as exc:
        raise TokenError("REFRESH_INVALID") from exc
    return tenant_id, hash_secret(secret)
