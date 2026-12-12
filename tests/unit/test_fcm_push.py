"""FCM HTTP v1 (D099): OAuth2 da conta de serviço, cache do token, payload sem PII, aparelho
descartado só quando o FCM aponta o token, erro passageiro sem derrubar nada e falha rápida
de configuração."""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from pydantic import ValidationError

from app.adapters.factory import build_push
from app.adapters.push import (
    SCOPE,
    FakePushSender,
    FcmPushSender,
    PushConfigError,
    PushError,
    PushMessage,
)
from app.core.config import PushProvider
from tests.conftest import make_settings

TOKEN_URI = "https://oauth2.exemplo.test/token"
PROJECT = "assistente-certo-teste"
SEND = f"https://fcm.googleapis.com/v1/projects/{PROJECT}/messages:send"
DEVICE = "token-do-aparelho-" + "a" * 40
CONVERSATION = str(uuid.uuid4())
HANDOFF = str(uuid.uuid4())
MESSAGE = PushMessage(
    "Nova passagem", "Um cliente quer falar com a equipe. Abra o app.",
    {"type": "passagem.criada", "handoff_id": HANDOFF, "conversation_id": CONVERSATION},
)  # fmt: skip


@pytest.fixture(scope="module")
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()  # fmt: skip


@pytest.fixture
def credentials(key: rsa.RSAPrivateKey) -> str:
    return json.dumps({
        "project_id": PROJECT, "token_uri": TOKEN_URI,
        "client_email": "push@assistente-certo-teste.iam.gserviceaccount.com",
        "private_key": _pem(key),
    })  # fmt: skip


class Google:
    """Servidor falso do OAuth2 e do FCM: guarda os pedidos e responde o que o teste mandar."""

    def __init__(self) -> None:
        self.token_calls: list[dict[str, str]] = []
        self.sends: list[httpx2.Request] = []
        self.send_reply: Callable[[httpx2.Request], httpx2.Response] = lambda _: httpx2.Response(
            200, json={"name": f"projects/{PROJECT}/messages/1"}
        )
        self.token_status = 200
        self.counter = 0

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == TOKEN_URI:
            form = dict(part.split("=", 1) for part in request.content.decode().split("&"))
            self.token_calls.append(form)
            self.counter += 1
            if self.token_status != 200:
                return httpx2.Response(self.token_status, json={"error": "invalid_grant"})
            return httpx2.Response(
                200, json={"access_token": f"acesso-falso-{self.counter}", "expires_in": 3600}
            )
        assert str(request.url) == SEND
        self.sends.append(request)
        return self.send_reply(request)


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


def _sender(credentials: str, google: Google, clock: Clock | None = None) -> FcmPushSender:
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(google))
    return FcmPushSender(
        project_id=PROJECT, credentials_json=credentials, client=client, clock=clock or Clock()
    )


def _fcm_error(
    status: int, code: str, *, field: str | None = None, msg: str = ""
) -> Callable[[httpx2.Request], httpx2.Response]:
    details: list[dict[str, Any]] = [
        {"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": code}
    ]
    if field:
        violation = {"field": field, "description": "inválido"}
        details.append(
            {"@type": "type.googleapis.com/google.rpc.BadRequest", "fieldViolations": [violation]}
        )
    body = {"error": {"code": status, "message": msg, "status": code, "details": details}}
    return lambda _: httpx2.Response(status, json=body)


def _jwt_part(token: str, index: int) -> dict[str, Any]:
    part = token.split(".")[index]
    return dict(json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))))


# --- OAuth2 --------------------------------------------------------------------------------


async def test_assertion_is_signed_by_the_service_account(
    credentials: str, key: rsa.RSAPrivateKey
) -> None:
    google = Google()
    clock = Clock()
    assert await _sender(credentials, google, clock).send(DEVICE, MESSAGE)
    form = google.token_calls[0]
    assert form["grant_type"] == "urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Ajwt-bearer"
    assertion = form["assertion"]
    claims = _jwt_part(assertion, 1)
    assert claims["scope"] == SCOPE
    assert claims["aud"] == TOKEN_URI
    assert claims["iss"].endswith(".iam.gserviceaccount.com")
    assert claims["exp"] - claims["iat"] == 3600
    assert claims["iat"] == int(clock.now)
    header, payload, signature = assertion.split(".")
    key.public_key().verify(
        base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4)),
        f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256(),
    )  # fmt: skip


async def test_access_token_is_cached_until_close_to_expiry(credentials: str) -> None:
    google, clock = Google(), Clock()
    sender = _sender(credentials, google, clock)
    for _ in range(3):
        assert await sender.send(DEVICE, MESSAGE)
    assert len(google.token_calls) == 1
    assert {r.headers["authorization"] for r in google.sends} == {"Bearer acesso-falso-1"}

    clock.now += 3600 - 301  # ainda fora da margem de 5 min
    await sender.send(DEVICE, MESSAGE)
    assert len(google.token_calls) == 1
    clock.now += 2  # entrou na margem: renova antes de vencer
    await sender.send(DEVICE, MESSAGE)
    assert len(google.token_calls) == 2
    assert google.sends[-1].headers["authorization"] == "Bearer acesso-falso-2"


async def test_concurrent_sends_share_one_token_request(credentials: str) -> None:
    google = Google()
    sender = _sender(credentials, google)
    results = await asyncio.gather(*(sender.send(f"{DEVICE}{i}", MESSAGE) for i in range(8)))
    assert all(results)
    assert len(google.token_calls) == 1


async def test_refused_service_account_is_a_push_error(credentials: str) -> None:
    google = Google()
    google.token_status = 400
    with pytest.raises(PushError, match="HTTP 400"):
        await _sender(credentials, google).send(DEVICE, MESSAGE)
    assert google.sends == []


async def test_unauthorized_send_drops_the_cached_token(credentials: str) -> None:
    google = Google()
    sender = _sender(credentials, google)
    google.send_reply = _fcm_error(401, "UNAUTHENTICATED")
    with pytest.raises(PushError, match="401"):
        await sender.send(DEVICE, MESSAGE)
    google.send_reply = Google().send_reply
    assert await sender.send(DEVICE, MESSAGE)
    assert len(google.token_calls) == 2


# --- Envio e privacidade -------------------------------------------------------------------


async def test_payload_carries_only_type_ids_and_fixed_text(credentials: str) -> None:
    google = Google()
    assert await _sender(credentials, google).send(DEVICE, MESSAGE)
    body = json.loads(google.sends[0].content)
    message = body["message"]
    assert message["token"] == DEVICE
    assert message["data"] == {
        "type": "passagem.criada", "handoff_id": HANDOFF, "conversation_id": CONVERSATION,
    }  # fmt: skip
    assert message["notification"] == {"title": MESSAGE.title, "body": MESSAGE.body}
    assert message["android"]["priority"] == "high"
    assert message["apns"]["headers"]["apns-priority"] == "10"
    raw = google.sends[0].content.decode()
    for pii in ("+55", "@", "Cliente", "R$"):
        assert pii not in raw.replace(DEVICE, "")


@pytest.mark.parametrize(
    "data",
    [
        {"type": "passagem.criada", "guest_name": "Maria"},
        {"type": "mensagem.nova", "conversation_id": "+5511999990000"},
        {"type": "mensagem.nova", "text": "oi, quero a casa"},
        {"conversation_id": str(uuid.uuid4())},
    ],
)
def test_message_refuses_anything_but_type_and_ids(data: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        PushMessage("t", "b", data)


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_transient_errors_raise_and_keep_the_device(credentials: str, status: int) -> None:
    google = Google()
    google.send_reply = lambda _: httpx2.Response(status, headers={"retry-after": "30"})
    with pytest.raises(PushError, match=str(status)):
        await _sender(credentials, google).send(DEVICE, MESSAGE)


async def test_network_failure_is_a_push_error(credentials: str) -> None:
    def timeout(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectTimeout("lento", request=request)

    sender = FcmPushSender(
        project_id=PROJECT, credentials_json=credentials,
        client=httpx2.AsyncClient(transport=httpx2.MockTransport(timeout)),
    )  # fmt: skip
    with pytest.raises(PushError, match="ConnectTimeout"):
        await sender.send(DEVICE, MESSAGE)


@pytest.mark.parametrize(
    ("reply", "stale"),
    [
        (_fcm_error(404, "UNREGISTERED"), True),
        (_fcm_error(403, "SENDER_ID_MISMATCH"), True),
        (_fcm_error(400, "INVALID_ARGUMENT", field="message.token"), True),
        (_fcm_error(400, "INVALID_ARGUMENT",
                    msg="The registration token is not a valid FCM registration token"), True),
    ],
)  # fmt: skip
async def test_dead_tokens_are_reported_for_removal(
    credentials: str, reply: Callable[[httpx2.Request], httpx2.Response], stale: bool
) -> None:
    google = Google()
    google.send_reply = reply
    assert await _sender(credentials, google).send(DEVICE, MESSAGE) is (not stale)


async def test_invalid_argument_about_the_payload_keeps_the_device(credentials: str) -> None:
    """Payload malformado é erro nosso: apagar todos os aparelhos seria pior."""
    google = Google()
    google.send_reply = _fcm_error(400, "INVALID_ARGUMENT", field="message.data", msg="bad data")
    with pytest.raises(PushError, match="400"):
        await _sender(credentials, google).send(DEVICE, MESSAGE)


async def test_fake_sender_records_and_can_simulate_dead_tokens() -> None:
    fake = FakePushSender(stale={"morto"})
    assert await fake.send(DEVICE, MESSAGE)
    assert not await fake.send("morto", MESSAGE)
    assert fake.sent == [(DEVICE, MESSAGE)]
    await fake.aclose()


# --- Configuração (falha rápida) ----------------------------------------------------------


def test_from_file_requires_a_readable_file(tmp_path: Path) -> None:
    with pytest.raises(PushConfigError, match="FCM_CREDENTIALS_FILE"):
        FcmPushSender.from_file(project_id=PROJECT, path="")
    with pytest.raises(PushConfigError, match="não consegui ler"):
        FcmPushSender.from_file(project_id=PROJECT, path=str(tmp_path / "nao-existe.json"))


@pytest.mark.parametrize(
    "content",
    ["nada", "{}", json.dumps({"client_email": "x@y", "private_key": "não é PEM"})],
)
def test_invalid_service_account_fails_fast(tmp_path: Path, content: str) -> None:
    path = tmp_path / "fcm.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(PushConfigError, match="conta de serviço"):
        FcmPushSender.from_file(project_id=PROJECT, path=str(path))


def test_non_rsa_key_and_empty_project_fail_fast(credentials: str) -> None:
    ec_key = ec.generate_private_key(ec.SECP256R1())
    bad = json.dumps({"client_email": "x@y", "private_key": _pem(ec_key)})
    with pytest.raises(PushConfigError, match="RSA"):
        FcmPushSender(project_id=PROJECT, credentials_json=bad)
    with pytest.raises(PushConfigError, match="FCM_PROJECT_ID"):
        FcmPushSender(project_id=" ", credentials_json=credentials)


def test_build_push_is_fake_by_default() -> None:
    assert isinstance(build_push(make_settings()), FakePushSender)


def test_build_push_fcm_without_file_refuses_to_start(tmp_path: Path) -> None:
    settings = make_settings(
        push_provider=PushProvider.FCM, fcm_project_id=PROJECT,
        fcm_credentials_file=str(tmp_path / "ausente.json"),
    )  # fmt: skip
    with pytest.raises(PushConfigError, match="não consegui ler"):
        build_push(settings)


async def test_build_push_fcm_with_valid_file(tmp_path: Path, credentials: str) -> None:
    path = tmp_path / "fcm.json"
    path.write_text(credentials, encoding="utf-8")
    sender = build_push(make_settings(
        push_provider=PushProvider.FCM, fcm_project_id=PROJECT, fcm_credentials_file=str(path),
    ))  # fmt: skip
    assert isinstance(sender, FcmPushSender)
    await sender.aclose()


@pytest.mark.parametrize("missing", ["fcm_project_id", "fcm_credentials_file"])
def test_settings_refuse_fcm_without_project_or_file(missing: str) -> None:
    values = {"fcm_project_id": PROJECT, "fcm_credentials_file": "/run/secrets/push/fcm.json"}
    values[missing] = " "
    with pytest.raises(ValidationError, match="PUSH_PROVIDER=fcm"):
        make_settings(push_provider=PushProvider.FCM, **values)
