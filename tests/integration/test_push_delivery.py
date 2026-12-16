"""Entrega do push contra o banco real (D099): FCM HTTP v1 simulado na camada HTTP, aparelho
morto apagado sob FORCE RLS sem BYPASSRLS, erro passageiro sem derrubar a ação, regra do
plantão e logs sem o token."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest
import structlog
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select, text

from app.adapters.push import FcmPushSender, PushSender
from app.core import app_events
from app.core.app_events import CONVERSATION, HANDOFF_CREATED, MESSAGE_NEW, TEAM, AppEvent
from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import AppDevice, AuditLog, Booking
from app.workers.app_push import PushDispatcher
from tests.factories import create_tenant
from tests.integration.app_client import (
    KEYRING,
    LEAD_PHONES,
    AppClient,
    Person,
    Sessions,
    Team,
    app_client,
    create_chat,
    create_team,
)
from tests.integration.test_app_gestao import _visit

pytestmark = pytest.mark.integration
PROJECT = "assistente-certo-teste"
TOKEN_URI = "https://oauth2.exemplo.test/token"
SEND = f"https://fcm.googleapis.com/v1/projects/{PROJECT}/messages:send"
UNREGISTERED = {"error": {"code": 404, "status": "NOT_FOUND", "details": [
    {"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": "UNREGISTERED"},
]}}  # fmt: skip


class Fcm:
    """FCM falso: responde por token (padrão 200) e guarda cada `message` recebida."""

    def __init__(self) -> None:
        self.delivered: list[dict[str, Any]] = []
        self.replies: dict[str, Callable[[], httpx2.Response]] = {}
        self.default: Callable[[], httpx2.Response] = lambda: httpx2.Response(200, json={})

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == TOKEN_URI:
            return httpx2.Response(200, json={"access_token": "acesso-falso", "expires_in": 3600})
        assert str(request.url) == SEND
        message = json.loads(request.content)["message"]
        reply = self.replies.get(message["token"], self.default)()
        if reply.status_code == 200:
            self.delivered.append(message)
        return reply

    def to(self) -> set[str]:
        return {m["token"] for m in self.delivered}


@pytest.fixture(scope="module")
def credentials() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()  # fmt: skip
    return json.dumps({"client_email": "push@teste.iam.gserviceaccount.com",
                       "private_key": pem, "token_uri": TOKEN_URI})  # fmt: skip


@pytest.fixture
def fcm() -> Fcm:
    return Fcm()


@pytest.fixture
def sender(fcm: Fcm, credentials: str) -> FcmPushSender:
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(fcm))
    return FcmPushSender(project_id=PROJECT, credentials_json=credentials, client=client)


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


def _register(client: AppClient, team: Team) -> dict[uuid.UUID, str]:
    tokens: dict[uuid.UUID, str] = {}
    for person in (team.gestor, team.corretor, team.outro):
        client.login(person)
        token = f"fcm-{person.user_id.hex}-" + "t" * 20
        assert client.post("/devices", {"platform": "android", "token": token}).status_code == 204
        tokens[person.user_id] = token
    return tokens


def _pause(client: AppClient, person: Person) -> None:
    client.login(person)
    assert client.put("/me/plantao", {"status": "pausa"}).status_code == 200


def _dispatcher(app: Sessions, sender: PushSender) -> PushDispatcher:
    return PushDispatcher(sessions=app, keyring=KEYRING, sender=sender)


def _handoff_created(team: Team, conversation: uuid.UUID, handoff: uuid.UUID) -> AppEvent:
    data = {"handoff_id": str(handoff), "conversation_id": str(conversation)}
    return AppEvent(team.tenant_id, HANDOFF_CREATED, audience=TEAM, data=data)


def _lead_message(team: Team, conversation: uuid.UUID) -> AppEvent:
    return AppEvent(team.tenant_id, MESSAGE_NEW, audience=CONVERSATION, ref=str(conversation),
                    data={"conversation_id": str(conversation), "from": "lead"})  # fmt: skip


async def _same_agenda(app: Sessions, tenant_id: uuid.UUID, visit: uuid.UUID) -> uuid.UUID:
    """Outra visita na agenda do mesmo corretor, um dia depois."""
    async with tenant_session(app, tenant_id) as session:
        base = await session.get(Booking, visit)
        assert base is not None
        booking = Booking(
            tenant_id=tenant_id, resource_id=base.resource_id, property_code="CASA01",
            conversation_id=base.conversation_id, status="hold",
            starts_at=base.starts_at + timedelta(days=1), ends_at=base.ends_at + timedelta(days=1),
            hold_expires_at=datetime.now(UTC) + timedelta(hours=1),
        )  # fmt: skip
        session.add(booking)
        await session.flush()
        return booking.id


async def _devices(app: Sessions, tenant_id: uuid.UUID) -> set[uuid.UUID]:
    async with tenant_session(app, tenant_id) as session:
        return set(await session.scalars(select(AppDevice.user_id)))


async def test_unregistered_token_is_removed_under_force_rls(
    client: AppClient, team: Team, app_sessions: Sessions, fcm: Fcm, sender: FcmPushSender
) -> None:
    tokens = _register(client, team)
    dead = tokens[team.corretor.user_id]
    fcm.replies[dead] = lambda: httpx2.Response(404, json=UNREGISTERED)
    chat = await create_chat(app_sessions, team.tenant_id, phone=next(LEAD_PHONES))

    with structlog.testing.capture_logs() as logs:
        await _dispatcher(app_sessions, sender).dispatch(
            _handoff_created(team, chat.conversation_id, chat.handoff_id)
        )

    assert fcm.to() == {tokens[team.gestor.user_id], tokens[team.outro.user_id]}
    assert await _devices(app_sessions, team.tenant_id) == {team.gestor.user_id, team.outro.user_id}
    assert any(entry["event"] == "aparelhos_descartados" for entry in logs)
    assert all(token not in repr(logs) for token in tokens.values())  # log sem o token
    async with tenant_session(app_sessions, team.tenant_id) as session:
        bypass = await session.scalar(
            text("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user")
        )
        forced = await session.scalar(
            text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'app_device'")
        )
    assert bypass is False
    assert forced is True


async def test_push_payload_has_no_personal_data(
    client: AppClient, team: Team, app_sessions: Sessions, fcm: Fcm, sender: FcmPushSender
) -> None:
    _register(client, team)
    chat = await create_chat(app_sessions, team.tenant_id, phone="+5511987654321")
    await _dispatcher(app_sessions, sender).dispatch(
        _handoff_created(team, chat.conversation_id, chat.handoff_id)
    )
    assert fcm.delivered
    for message in fcm.delivered:
        assert message["data"] == {
            "type": HANDOFF_CREATED, "handoff_id": str(chat.handoff_id),
            "conversation_id": str(chat.conversation_id),
        }  # fmt: skip
        raw = json.dumps({k: v for k, v in message.items() if k != "token"})
        for pii in ("987654321", "Cliente", "@exemplo"):
            assert pii not in raw


async def test_transient_fcm_error_does_not_break_the_action(
    client: AppClient, team: Team, app_sessions: Sessions, fcm: Fcm, sender: FcmPushSender
) -> None:
    """O gestor confirma a visita do corretor com o FCM fora do ar: a visita fica confirmada,
    o aparelho fica; com o FCM de volta, o dono da visita é avisado e quem confirmou não."""
    tokens = _register(client, team)
    sink = app_events.current_sink()
    assert isinstance(sink, app_events.RedisEventSink)
    assert isinstance(sink.push, PushDispatcher)
    sink.push.sender = sender

    fcm.default = lambda: httpx2.Response(503, headers={"retry-after": "10"})
    first = await _visit(app_sessions, team, team.corretor.user_id)
    client.login(team.gestor)
    confirmed = client.post(f"/visitas/{first}/confirmar", {})
    assert confirmed.status_code == 200, confirmed.text
    async with tenant_session(app_sessions, team.tenant_id) as session:
        assert (await session.get(Booking, first)).status == "confirmed"  # type: ignore[union-attr]
    assert len(await _devices(app_sessions, team.tenant_id)) == 3
    assert fcm.delivered == []

    fcm.default = lambda: httpx2.Response(200, json={})
    second = await _same_agenda(app_sessions, team.tenant_id, first)
    assert client.post(f"/visitas/{second}/confirmar", {}).status_code == 200
    assert fcm.to() == {tokens[team.corretor.user_id]}
    assert fcm.delivered[0]["data"] == {"type": "visita.atualizada", "visit_id": str(second)}


async def test_pause_only_cuts_new_handoff_alerts(
    client: AppClient, team: Team, app_sessions: Sessions, fcm: Fcm, sender: FcmPushSender
) -> None:
    tokens = _register(client, team)
    chat = await create_chat(app_sessions, team.tenant_id, phone=next(LEAD_PHONES))
    client.login(team.corretor)
    assert client.post(f"/passagens/{chat.handoff_id}/assumir", {}).status_code == 200
    _pause(client, team.corretor)
    dispatcher = _dispatcher(app_sessions, sender)

    await dispatcher.dispatch(_handoff_created(team, chat.conversation_id, chat.handoff_id))
    assert fcm.to() == {tokens[team.gestor.user_id], tokens[team.outro.user_id]}

    fcm.delivered.clear()
    await dispatcher.dispatch(_lead_message(team, chat.conversation_id))
    # a conversa é dela: chega mesmo em pausa; o outro corretor não a assumiu
    assert fcm.to() == {tokens[team.corretor.user_id], tokens[team.gestor.user_id]}

    fcm.delivered.clear()
    _pause(client, team.gestor)
    await dispatcher.dispatch(_lead_message(team, chat.conversation_id))
    assert fcm.to() == {tokens[team.corretor.user_id]}


async def test_other_tenant_events_never_reach_this_team(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions, fcm: Fcm,
    sender: FcmPushSender,
) -> None:  # fmt: skip
    _register(client, team)
    rival = await create_tenant(ops_sessions, name="Rival Push")
    chat = await create_chat(app_sessions, rival)
    event = AppEvent(rival, HANDOFF_CREATED, audience=TEAM,
                     data={"handoff_id": str(chat.handoff_id),
                           "conversation_id": str(chat.conversation_id)})  # fmt: skip
    await _dispatcher(app_sessions, sender).dispatch(event)
    assert fcm.delivered == []


async def test_logout_removes_the_device_by_body_and_audits(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    tokens = _register(client, team)
    client.login(team.corretor)
    # token de outra pessoa: nada acontece (cada um só apaga o seu)
    assert client.delete("/devices", {"token": tokens[team.gestor.user_id]}).status_code == 204
    assert client.delete("/devices", {"token": tokens[team.corretor.user_id]}).status_code == 204
    assert await _devices(app_sessions, team.tenant_id) == {team.gestor.user_id, team.outro.user_id}
    client.login(team.outro)
    assert client.delete(f"/devices/{tokens[team.outro.user_id]}").status_code == 204
    assert client.delete("/devices", {"token": "curto"}).status_code == 422
    async with tenant_session(app_sessions, team.tenant_id) as session:
        removed = list(await session.scalars(
            select(AuditLog.payload).where(AuditLog.event_type == "app_device_removed")
        ))  # fmt: skip
    assert len(removed) == 2
    assert all(set(p) == {"user_id", "platform"} for p in removed)
    assert await _devices(app_sessions, team.tenant_id) == {team.gestor.user_id}
