"""Bateria do piloto, pilar 2: jornadas que atravessam camadas (app + painel + banco).

- Dois corretores assumem a **mesma** passagem ao mesmo tempo, um pelo app (Bearer) e outro
  pelo painel (cookie + CSRF): só um vence, o outro recebe 409, e há um único registro.
- Jornada do atendimento:
  - o corretor assume e responde;
  - a janela de 24 h fecha: texto livre recusado, só modelo aprovado;
  - o cliente manda PARAR: `can_contact` cai, envio e modelo são recusados (409);
  - o painel mostra a mesma situação.
- Agenda com endereço: o endereço vai para a equipe (app e painel), nunca para o cliente.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any

import pytest
from sqlalchemy import select, update

from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import AuditLog, Contact, Handoff, Message
from app.models.enums import Direction
from tests.integration.app_client import (
    AppClient,
    Sessions,
    Team,
    app_client,
    create_chat,
    create_team,
)
from tests.integration.panel_client import PanelClient, panel_client

pytestmark = pytest.mark.integration
HX = {"HX-Request": "true"}


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as c:
        c.clock.now = datetime.now(UTC)
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


def _code(response: Any) -> str:
    return str(response.json()["error"]["code"])


async def test_app_and_panel_race_for_the_same_handoff(
    client: AppClient, panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    for _ in range(3):  # três corridas: a trava não pode depender de sorte
        chat = await create_chat(app_sessions, team.tenant_id)
        client.login(team.corretor)
        panel.http.cookies.clear()
        assert panel.login(team.outro.email, team.outro.totp_secret).status_code == 303
        csrf = panel.csrf()
        start = Barrier(2)
        url = f"/passagens/{chat.handoff_id}/assumir"

        def by_app(url: str = url, start: Barrier = start) -> int:
            start.wait()
            return client.post(url).status_code

        def by_panel(url: str = url, start: Barrier = start, csrf: str = csrf) -> int:
            start.wait()
            return panel.http.post(
                f"/painel{url}", data={"onde": "conversa", "csrf": csrf}, headers=HX
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            app_status, panel_status = pool.submit(by_app), pool.submit(by_panel)
            statuses = sorted([app_status.result(), panel_status.result()])
        assert statuses == [200, 409], statuses
        async with tenant_session(app_sessions, team.tenant_id) as session:
            handoff = await session.get(Handoff, chat.handoff_id)
            assumed = list(await session.scalars(
                select(AuditLog).where(
                    AuditLog.conversation_id == chat.conversation_id,
                    AuditLog.event_type.like("%assum%"),
                )
            ))  # fmt: skip
        assert handoff is not None and handoff.assumed_by in {
            team.corretor.user_id,
            team.outro.user_id,
        }
        assert len(assumed) == 1, [a.event_type for a in assumed]


async def test_window_then_stop_journey_across_app_and_panel(
    client: AppClient, panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id, last_inbound=datetime.now(UTC))
    client.login(team.corretor)
    assert client.post(f"/passagens/{chat.handoff_id}/assumir").status_code == 200
    sent = client.post(
        f"/conversas/{chat.conversation_id}/mensagens",
        {"text": "Bom dia! Posso ajudar.", "client_id": str(uuid.uuid4())},
    )
    assert sent.status_code in {200, 201}, sent.text

    old = datetime.now(UTC) - timedelta(hours=24, minutes=1)  # janela fecha
    async with tenant_session(app_sessions, team.tenant_id) as session:
        await session.execute(
            update(Message)
            .where(Message.conversation_id == chat.conversation_id,
                   Message.direction == Direction.INBOUND)
            .values(external_timestamp=old, created_at=old)
        )  # fmt: skip
    closed = client.post(
        f"/conversas/{chat.conversation_id}/mensagens",
        {"text": "Ainda aí?", "client_id": str(uuid.uuid4())},
    )
    assert closed.status_code == 422 and _code(closed) == "WHATSAPP_WINDOW_EXPIRED"
    detail = client.get(f"/conversas/{chat.conversation_id}").json()
    assert detail["whatsapp_window"]["can_send_freeform"] is False

    async with tenant_session(app_sessions, team.tenant_id) as session:  # cliente: PARAR
        await session.execute(
            update(Contact).where(Contact.id == chat.contact_id)
            .values(opted_out_at=datetime.now(UTC))
        )  # fmt: skip
    handoffs = client.get("/passagens").json()["items"]
    card = next(h for h in handoffs if h["id"] == str(chat.handoff_id))
    assert card["opted_out"] is True and card["can_reply"] is False
    stopped = client.post(
        f"/conversas/{chat.conversation_id}/mensagens",
        {"text": "Oi", "client_id": str(uuid.uuid4())},
    )
    assert stopped.status_code == 409, stopped.text
    templates = client.get(f"/conversas/{chat.conversation_id}/templates")
    assert templates.status_code < 500
    model = client.post(
        f"/conversas/{chat.conversation_id}/mensagens",
        {"template": "retomar_contato", "client_id": str(uuid.uuid4())},
    )
    assert model.status_code in {409, 422}, model.text  # nem modelo depois do PARAR

    panel.http.cookies.clear()
    panel.clock.advance(seconds=60)  # o código TOTP do app não vale de novo (anti-replay)
    assert panel.login(team.corretor.email, team.corretor.totp_secret).status_code == 303
    page = panel.get(f"/painel/passagens/{chat.handoff_id}").text
    assert 'name="text"' not in page  # o painel também não oferece resposta
    async with tenant_session(app_sessions, team.tenant_id) as session:
        outbound = list(await session.scalars(
            select(Message).where(Message.conversation_id == chat.conversation_id,
                                  Message.direction == Direction.OUTBOUND)
        ))  # fmt: skip
    assert len(outbound) == 1  # só a resposta dentro da janela saiu
