"""Push do app móvel (D098, D099): Firebase Cloud Messaging HTTP v1, ou o fake que só registra.

O conteúdo é o mesmo mínimo do tempo real: tipo do evento e ids, com título e corpo genéricos.
Nunca leva nome, telefone ou texto do cliente: o app busca o resto pela API com o token.
`PushMessage` recusa, já na criação, qualquer chave fora da lista e qualquer id que não seja
UUID: um dado pessoal não chega nem a ser montado.

Credencial: JSON da conta de serviço do Firebase num arquivo montado no contêiner
(`FCM_CREDENTIALS_FILE`), fora do Git. `PUSH_PROVIDER=fcm` com arquivo ausente ou inválido não
sobe (`PushConfigError`); `fake` (padrão) não sai da máquina.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Protocol

import httpx2
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.core.logging import get_logger

log = get_logger(__name__)

SCOPE: Final = "https://www.googleapis.com/auth/firebase.messaging"
SEND_URL: Final = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
DEFAULT_TOKEN_URI: Final = "https://oauth2.googleapis.com/token"  # noqa: S105 - URL pública
# Curto de propósito: o push roda depois do commit, fora da resposta, mas não pode prender o
# processo; quem não respondeu em 5 s fica para o próximo evento.
TIMEOUT: Final = httpx2.Timeout(5.0, connect=3.0)
ASSERTION_SECONDS: Final = 3600
TOKEN_REFRESH_MARGIN_SECONDS: Final = 300
# Aparelho que não existe mais (app desinstalado, token de outro projeto): apagar.
STALE_CODES: Final = frozenset({"UNREGISTERED", "SENDER_ID_MISMATCH"})
INVALID_ARGUMENT: Final = "INVALID_ARGUMENT"
TOKEN_FIELD: Final = "message.token"  # noqa: S105 - nome do campo
STALE_HTTP: Final = frozenset({400, 403, 404})
UNAUTHORIZED: Final = 401

ID_KEYS: Final = frozenset({"conversation_id", "handoff_id", "visit_id"})
DATA_KEYS: Final = ID_KEYS | {"type"}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class PushError(Exception):
    """Falha passageira (rede, 429, 5xx) ou credencial recusada: o aparelho fica."""


class PushConfigError(PushError):
    """`PUSH_PROVIDER=fcm` mal configurado: o processo não sobe."""


@dataclass(frozen=True)
class PushMessage:
    """Só ids e textos fixos. `data` tem `type` e, quando houver, `conversation_id`,
    `handoff_id` ou `visit_id` (UUIDs)."""

    title: str
    body: str
    data: dict[str, str]

    def __post_init__(self) -> None:
        extra = set(self.data) - DATA_KEYS
        if extra or not self.data.get("type"):
            raise ValueError(f"push só leva type e ids; recusado: {sorted(extra) or ['type']}")
        for key in ID_KEYS & set(self.data):
            uuid.UUID(self.data[key])  # ValueError se não for um id


class PushSender(Protocol):
    async def send(self, token: str, message: PushMessage) -> bool:
        """`False` quando o aparelho não existe mais (token a descartar); `PushError` quando
        a entrega falhou mas o aparelho continua válido."""
        ...

    async def aclose(self) -> None: ...


@dataclass
class FakePushSender:
    """Guarda o que seria enviado (testes) e registra no log sem o token."""

    sent: list[tuple[str, PushMessage]] = field(default_factory=list)
    stale: set[str] = field(default_factory=set)
    """Tokens que o fake trata como desinstalados (testes da limpeza)."""

    async def send(self, token: str, message: PushMessage) -> bool:
        if token in self.stale:
            return False
        self.sent.append((token, message))
        log.info("push_simulado", tipo=message.data.get("type"))
        return True

    async def aclose(self) -> None:
        return None


@dataclass(frozen=True)
class _ServiceAccount:
    email: str
    token_uri: str
    key: rsa.RSAPrivateKey


def _service_account(credentials_json: str) -> _ServiceAccount:
    try:
        info = json.loads(credentials_json)
        email = str(info["client_email"])
        token_uri = str(info.get("token_uri") or DEFAULT_TOKEN_URI)
        key = serialization.load_pem_private_key(info["private_key"].encode(), password=None)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise PushConfigError(
            "FCM_CREDENTIALS_FILE não é o JSON de uma conta de serviço do Firebase "
            "(faltam client_email ou private_key)"
        ) from exc
    if not isinstance(key, rsa.RSAPrivateKey):
        raise PushConfigError("a chave da conta de serviço do Firebase precisa ser RSA")
    if not token_uri.startswith("https://"):
        raise PushConfigError("token_uri da conta de serviço precisa ser https")
    return _ServiceAccount(email, token_uri, key)


class FcmPushSender:
    """FCM HTTP v1 com OAuth2 da conta de serviço (JWT assinado → access token em cache)."""

    def __init__(
        self, *, project_id: str, credentials_json: str,
        client: httpx2.AsyncClient | None = None, clock: Callable[[], float] = time.time,
    ) -> None:  # fmt: skip
        if not project_id.strip():
            raise PushConfigError("PUSH_PROVIDER=fcm precisa de FCM_PROJECT_ID")
        self._account = _service_account(credentials_json)
        self._project = project_id.strip()
        self._client = client or httpx2.AsyncClient(timeout=TIMEOUT)
        self._owns_client = client is None
        self._clock = clock
        self._token: tuple[str, float] | None = None
        self._lock = asyncio.Lock()

    @classmethod
    def from_file(
        cls, *, project_id: str, path: str, client: httpx2.AsyncClient | None = None
    ) -> FcmPushSender:
        if not path.strip():
            raise PushConfigError("PUSH_PROVIDER=fcm precisa de FCM_CREDENTIALS_FILE")
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise PushConfigError(
                f"não consegui ler FCM_CREDENTIALS_FILE ({type(exc).__name__}): confira o "
                "caminho dentro do contêiner e a permissão de leitura do usuário app"
            ) from exc
        return cls(project_id=project_id, credentials_json=raw, client=client)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _assertion(self, now: float) -> str:
        header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        claims = _b64(json.dumps({
            "iss": self._account.email, "scope": SCOPE, "aud": self._account.token_uri,
            "iat": int(now), "exp": int(now) + ASSERTION_SECONDS,
        }).encode())  # fmt: skip
        signature = self._account.key.sign(
            f"{header}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256()
        )
        return f"{header}.{claims}.{_b64(signature)}"

    async def _access_token(self) -> str:
        """Um pedido por vez: envios simultâneos esperam o mesmo token novo."""
        async with self._lock:
            now = self._clock()
            if self._token and self._token[1] - TOKEN_REFRESH_MARGIN_SECONDS > now:
                return self._token[0]
            response = await self._client.post(self._account.token_uri, data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": self._assertion(now),
            })  # fmt: skip
            if response.is_error:
                raise PushError(
                    f"o Google recusou a conta de serviço (HTTP {response.status_code})"
                )
            try:
                body: dict[str, Any] = response.json()
                token = str(body["access_token"])
                expires = now + float(body.get("expires_in", ASSERTION_SECONDS))
            except (ValueError, KeyError, TypeError) as exc:
                raise PushError("resposta de token do Google sem access_token") from exc
            self._token = (token, expires)
            return token

    async def send(self, token: str, message: PushMessage) -> bool:
        payload = {"message": {
            "token": token,
            "notification": {"title": message.title, "body": message.body},
            "data": message.data,
            "android": {"priority": "high"},
            "apns": {"headers": {"apns-priority": "10"},
                     "payload": {"aps": {"sound": "default"}}},
        }}  # fmt: skip
        try:
            access = await self._access_token()
            response = await self._client.post(
                SEND_URL.format(project=self._project), json=payload,
                headers={"Authorization": f"Bearer {access}"},
            )  # fmt: skip
        except httpx2.HTTPError as exc:
            raise PushError(f"o Firebase não respondeu ({type(exc).__name__})") from exc
        if response.is_success:
            return True
        if is_stale_token(response):
            return False
        if response.status_code == UNAUTHORIZED:  # token de acesso revogado: pede outro
            self._token = None
        raise PushError(f"o Firebase respondeu com erro {response.status_code}")


def _error(response: httpx2.Response) -> dict[str, Any]:
    try:
        error = response.json().get("error", {})
    except (ValueError, AttributeError):
        return {}
    return error if isinstance(error, dict) else {}


def _details(error: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in error.get("details") or [] if isinstance(item, dict)]


def _names_token_field(error: dict[str, Any]) -> bool:
    """`INVALID_ARGUMENT` também é payload malformado (erro nosso): só descarta o aparelho
    quando o FCM aponta o campo do token."""
    for item in _details(error):
        for violation in item.get("fieldViolations") or []:
            if isinstance(violation, dict) and violation.get("field") == TOKEN_FIELD:
                return True
    return "registration token" in str(error.get("message", "")).lower()


def is_stale_token(response: httpx2.Response) -> bool:
    if response.status_code not in STALE_HTTP:
        return False
    error = _error(response)
    codes = {str(item.get("errorCode")) for item in _details(error) if item.get("errorCode")}
    if codes & STALE_CODES:
        return True
    if INVALID_ARGUMENT in codes or error.get("status") == INVALID_ARGUMENT:
        return _names_token_field(error)
    return False
