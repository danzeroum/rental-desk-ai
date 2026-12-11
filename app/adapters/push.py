"""Push do app móvel (D098): Firebase Cloud Messaging HTTP v1, ou o fake que só registra.

O conteúdo é o mesmo mínimo do tempo real: tipo do evento e id da conversa, com título e corpo
genéricos. Nunca leva nome, telefone ou texto do cliente: o app busca pela API com o token.
Credencial: JSON da conta de serviço do Firebase num arquivo montado no contêiner
(`FCM_CREDENTIALS_FILE`), fora do Git. Sem ela, fica o fake (pendência humana).
"""

from __future__ import annotations

import base64
import json
import time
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
TIMEOUT_SECONDS: Final = 10.0
UNREGISTERED: Final = frozenset({"UNREGISTERED", "INVALID_ARGUMENT"})


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class PushError(Exception):
    pass


@dataclass(frozen=True)
class PushMessage:
    """Só ids e textos fixos. `data` tem `type` e, quando houver, `conversation_id`."""

    title: str
    body: str
    data: dict[str, str]


class PushSender(Protocol):
    async def send(self, token: str, message: PushMessage) -> bool:
        """`False` quando o aparelho não existe mais (token a descartar)."""
        ...


@dataclass
class FakePushSender:
    """Guarda o que seria enviado (testes) e registra no log sem o token."""

    sent: list[tuple[str, PushMessage]] = field(default_factory=list)

    async def send(self, token: str, message: PushMessage) -> bool:
        self.sent.append((token, message))
        log.info("push_simulado", tipo=message.data.get("type"))
        return True


class FcmPushSender:
    def __init__(
        self, *, project_id: str, credentials_json: str,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:  # fmt: skip
        try:
            info = json.loads(credentials_json)
            self._email = str(info["client_email"])
            self._token_uri = str(info.get("token_uri", "https://oauth2.googleapis.com/token"))
            key = serialization.load_pem_private_key(info["private_key"].encode(), password=None)
        except (ValueError, KeyError, TypeError) as exc:
            raise PushError("FCM_CREDENTIALS_FILE inválido") from exc
        if not isinstance(key, rsa.RSAPrivateKey):
            raise PushError("a chave da conta de serviço do Firebase precisa ser RSA")
        self._key, self._project, self._transport = key, project_id, transport
        self._token: tuple[str, float] | None = None

    @classmethod
    def from_file(cls, *, project_id: str, path: str) -> FcmPushSender:
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise PushError("não consegui ler FCM_CREDENTIALS_FILE") from exc
        return cls(project_id=project_id, credentials_json=raw)

    def _assertion(self, now: float) -> str:
        header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        claims = _b64(json.dumps({
            "iss": self._email, "scope": SCOPE, "aud": self._token_uri,
            "iat": int(now), "exp": int(now) + 3600,
        }).encode())  # fmt: skip
        signature = self._key.sign(
            f"{header}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256()
        )
        return f"{header}.{claims}.{_b64(signature)}"

    async def _access_token(self, client: httpx2.AsyncClient) -> str:
        now = time.time()
        if self._token and self._token[1] - 60 > now:
            return self._token[0]
        response = await client.post(self._token_uri, data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": self._assertion(now),
        })  # fmt: skip
        if response.is_error:
            raise PushError("a conta de serviço do Firebase foi recusada")
        body: dict[str, Any] = response.json()
        self._token = (str(body["access_token"]), now + float(body.get("expires_in", 3600)))
        return self._token[0]

    async def send(self, token: str, message: PushMessage) -> bool:
        payload = {"message": {
            "token": token,
            "notification": {"title": message.title, "body": message.body},
            "data": message.data,
            "android": {"priority": "high"},
            "apns": {"headers": {"apns-priority": "10"}},
        }}  # fmt: skip
        try:
            async with httpx2.AsyncClient(
                transport=self._transport, timeout=TIMEOUT_SECONDS
            ) as client:
                access = await self._access_token(client)
                response = await client.post(
                    SEND_URL.format(project=self._project), json=payload,
                    headers={"Authorization": f"Bearer {access}"},
                )  # fmt: skip
        except httpx2.HTTPError as exc:
            raise PushError("o Firebase não respondeu") from exc
        if response.status_code in {400, 404} and _fcm_status(response) in UNREGISTERED:
            return False
        if response.is_error:
            raise PushError(f"o Firebase respondeu com erro {response.status_code}")
        return True


def _fcm_status(response: httpx2.Response) -> str:
    try:
        error = response.json().get("error", {})
    except ValueError:
        return ""
    details = error.get("details") or []
    for item in details:
        code = item.get("errorCode") if isinstance(item, dict) else None
        if code:
            return str(code)
    return str(error.get("status", ""))
