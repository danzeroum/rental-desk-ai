"""Bateria do piloto, pilar 4: prova de **zero PII** numa jornada inteira do app.

Um cliente com nome, telefone e CPF na conversa. A equipe registra o aparelho, a passagem
nasce (push), o corretor assume, responde com texto que repete o CPF, manda uma foto com GPS e
devolve para a IA. Durante tudo isso são capturados:
- todo log de aplicação (structlog);
- todo evento do tempo real (SSE, o que vai para o Redis);
- todo push (FCM fake).

Nenhum deles pode conter o nome, o telefone, o CPF ou o texto das mensagens. O `audit_log`
guarda o texto enviado (regra 8), mas nunca o telefone nem o nome. A rota da imagem responde
`no-store`.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, update
from structlog.testing import capture_logs

from app.adapters.push import FakePushSender
from app.core import app_events
from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import AuditLog, Contact
from tests.integration.app_client import (
    AppClient,
    Sessions,
    app_client,
    create_chat,
    create_team,
)
from tests.integration.test_chat_midia_e_endereco import _whatsapp, photo, upload
from tests.integration.test_push_delivery import _register

pytestmark = pytest.mark.integration
PHONE = "+5511976543210"
NAME = "Mariana Pires Sobrinho"
CPF = "123.456.789-09"
REPLY = f"Recebi seu CPF {CPF}, Mariana. Vou reservar."
SECRETS = (PHONE, PHONE.lstrip("+"), "976543210", NAME, "Mariana", CPF, "12345678909", REPLY)


class RecordingSink:
    """Grava cada evento como sai para o Redis e repassa ao sink real (SSE + push)."""

    def __init__(self, real: app_events.EventSink | None) -> None:
        self.real = real
        self.raw: list[str] = []

    async def publish(self, event: app_events.AppEvent) -> None:
        self.raw.append(event.encode())
        if self.real is not None:
            await self.real.publish(event)


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


def _leaks(text: str) -> list[str]:
    return [s for s in SECRETS if s in text]


async def test_whole_journey_leaks_no_personal_data(
    client: AppClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    team = await create_team(ops_sessions, app_sessions)
    await _whatsapp(app_sessions, team.tenant_id)  # número real: o envio passa pelo gateway
    state: Any = client.http.app.state  # type: ignore[attr-defined]
    assert isinstance(state.push, FakePushSender)
    sink = RecordingSink(app_events.current_sink())
    app_events.configure(sink)
    try:
        with capture_logs() as logs:
            _register(client, team)
            chat = await create_chat(
                app_sessions, team.tenant_id, phone=PHONE, last_inbound=datetime.now(UTC)
            )
            async with tenant_session(app_sessions, team.tenant_id) as session:
                await session.execute(
                    update(Contact).where(Contact.id == chat.contact_id).values(profile_name=NAME)
                )
            client.login(team.corretor)
            assert client.get("/passagens").status_code == 200
            assert client.post(f"/passagens/{chat.handoff_id}/assumir").status_code == 200
            sent = client.post(
                f"/conversas/{chat.conversation_id}/mensagens",
                {"text": REPLY, "client_id": str(uuid.uuid4())},
            )
            assert sent.status_code in {200, 201}, sent.text
            image = upload(client, chat.conversation_id, photo(), caption=f"CPF {CPF}")
            assert image.status_code in {200, 201}, image.text
            media_url = image.json()["image"]["url"].removeprefix("/api/v1/app")
            served = client.get(media_url)
            assert served.status_code == 200
            assert "no-store" in served.headers["cache-control"]
            assert served.headers["cache-control"].startswith("private")
            listed = client.get(f"/conversas/{chat.conversation_id}/mensagens")
            assert REPLY in listed.text  # a equipe vê o texto (é o trabalho dela)…
            assert client.post(f"/conversas/{chat.conversation_id}/devolver-ia").status_code in {
                200,
                204,
            }
            await app_events.drain()
    finally:
        app_events.configure(sink.real)

    assert sink.raw, "nenhum evento de tempo real capturado"
    for raw in sink.raw:  # …mas o tempo real leva só ids
        assert _leaks(raw) == [], raw
        assert set(json.loads(raw)["data"]) <= {
            "conversation_id",
            "message_id",
            "handoff_id",
            "from",
            "status",
            "visit_id",
            "assumed_by",
            "outcome",
            "user_id",
            "reason",
        }, raw
    for _token, message in state.push.sent:
        payload = json.dumps({"title": message.title, "body": message.body, "data": message.data})
        assert _leaks(payload) == [], payload
    assert logs, "nenhum log capturado"
    assert _leaks(json.dumps(logs, default=str)) == []

    async with tenant_session(app_sessions, team.tenant_id) as session:
        trail = list(await session.scalars(
            select(AuditLog).where(AuditLog.conversation_id == chat.conversation_id)
        ))  # fmt: skip
    assert trail
    flat = json.dumps([a.payload for a in trail], default=str, ensure_ascii=False)
    for secret in (PHONE, PHONE.lstrip("+"), NAME):  # regra 8: texto sim, contato nunca
        assert secret not in flat
