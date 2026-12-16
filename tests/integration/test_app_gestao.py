"""Catálogo, agenda, equipe, plantão, push e configurações no app móvel (D098)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx2 import Response
from sqlalchemy import select

from app.adapters.push import FakePushSender
from app.core.app_events import CONVERSATION, HANDOFF_CREATED, MESSAGE_NEW, TEAM, AppEvent
from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import AppDevice, AuditLog, Booking, Consent, Resource, TenantMember
from app.models.enums import ConsentPurpose, MemberRole
from app.workers.app_push import PushDispatcher
from app.workers.brokers import brokers_on_duty
from tests.factories import create_tenant
from tests.integration.app_client import (
    KEYRING,
    LEAD_PHONES,
    AppClient,
    Sessions,
    Team,
    add_member,
    app_client,
    create_chat,
    create_team,
    seed_catalog,
)

pytestmark = pytest.mark.integration
FCM_TOKEN = "fcm-token-de-teste-" + "x" * 30


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


def _code(response: Response) -> str:
    return str(response.json()["error"]["code"])


async def _audit(app: Sessions, tenant_id: uuid.UUID) -> list[str]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(select(AuditLog.event_type)))


# --- Catálogo e bloqueios -------------------------------------------------------------------


async def test_catalog_search_detail_and_availability(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await seed_catalog(ops_sessions, app_sessions, team.tenant_id)
    client.login(team.corretor)
    listed = client.get("/imoveis", params={"q": "casa de teste"}).json()
    assert [item["code"] for item in listed["items"]] == ["CASA01"]
    assert "R$" in (listed["items"][0]["price_label"] or "")
    assert client.get("/imoveis", params={"q": "inexistente"}).json()["items"] == []
    detail = client.get("/imoveis/casa01").json()
    assert detail["code"] == "CASA01"
    assert any("CASA01" in line for line in detail["ficha_lines"])
    month = client.get("/imoveis/CASA01/disponibilidade", params={"mes": "2026-12"}).json()
    assert len(month["days"]) == 31
    assert month["days"][27] == {"date": "2026-12-28", "status": "blocked"}
    assert month["days"][26]["status"] == "free"
    assert month["can_block"] is False  # corretor só consulta
    assert month["blocks"][0]["source_label"] == "Bloqueio manual"
    assert client.get("/imoveis/NADA").status_code == 404
    bad = client.get("/imoveis/CASA01/disponibilidade", params={"mes": "2026-13"})
    assert _code(bad) == "VALIDATION_ERROR"


async def test_blocks_are_manager_only_and_validated(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await seed_catalog(ops_sessions, app_sessions, team.tenant_id)
    body = {"start_date": "2027-01-10", "end_date": "2027-01-12", "note": "Manutenção"}
    client.login(team.corretor)
    assert client.post("/imoveis/CASA01/bloqueios", body).status_code == 403
    assert client.post("/datas/confirmar").status_code == 403
    client.login(team.gestor)
    created = client.post("/imoveis/CASA01/bloqueios", body)
    assert created.status_code == 201, created.text
    block = created.json()
    assert block["note"] == "Manutenção"
    assert block["can_remove"] is True
    clash = client.post("/imoveis/CASA01/bloqueios", {**body, "end_date": "2027-01-11"})
    assert clash.status_code == 409
    same_day = {"start_date": "2027-02-01", "end_date": "2027-02-01"}
    assert _code(client.post("/imoveis/CASA01/bloqueios", same_day)) == "VALIDATION_ERROR"
    # Check-out exclusivo: começar no dia da saída de outro bloqueio não conflita.
    touching = {"start_date": "2027-01-12", "end_date": "2027-01-13"}
    assert client.post("/imoveis/CASA01/bloqueios", touching).status_code == 201
    assert client.delete(f"/bloqueios/{block['id']}").status_code == 204
    assert client.delete(f"/bloqueios/{block['id']}").status_code == 404
    assert client.post("/datas/confirmar").status_code == 204
    events = await _audit(app_sessions, team.tenant_id)
    assert {"block_added", "block_removed", "availability_confirmed"} <= set(events)
    month = client.get("/imoveis/CASA01/disponibilidade", params={"mes": "2027-01"}).json()
    assert month["stale"] is False


# --- Agenda ---------------------------------------------------------------------------------


async def _visit(app: Sessions, team: Team, owner: uuid.UUID) -> uuid.UUID:
    chat = await create_chat(app, team.tenant_id)
    now = datetime.now(UTC)
    async with tenant_session(app, team.tenant_id) as session:
        member_id = await session.scalar(
            select(TenantMember.id).where(TenantMember.user_id == owner)
        )
        resource = Resource(tenant_id=team.tenant_id, name="Agenda", member_id=member_id)
        session.add(resource)
        await session.flush()
        booking = Booking(
            tenant_id=team.tenant_id, resource_id=resource.id, property_code="CASA01",
            conversation_id=chat.conversation_id, starts_at=now + timedelta(hours=2),
            ends_at=now + timedelta(hours=3), status="hold",
            hold_expires_at=now + timedelta(hours=1),
        )  # fmt: skip
        session.add(booking)
        await session.flush()
        return booking.id


async def test_visits_scope_and_confirm(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    mine = await _visit(app_sessions, team, team.corretor.user_id)
    theirs = await _visit(app_sessions, team, team.outro.user_id)
    client.login(team.corretor)
    week = client.get("/visitas", params={"periodo": "semana", "escopo": "todas"}).json()
    assert [v["id"] for v in week] == [str(mine)]  # corretor sempre vê só as dele
    assert week[0]["can_act"] is True
    assert client.post(f"/visitas/{theirs}/confirmar").status_code == 404
    confirmed = client.post(f"/visitas/{mine}/confirmar")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "confirmed"
    again = client.post(f"/visitas/{mine}/confirmar")
    assert again.status_code == 409
    client.login(team.gestor)
    everyone = client.get("/visitas", params={"periodo": "semana", "escopo": "todas"}).json()
    assert {v["id"] for v in everyone} == {str(mine), str(theirs)}
    assert client.get("/visitas", params={"escopo": "minhas"}).json() == []


# --- Equipe, plantão e push -----------------------------------------------------------------


async def test_team_management_is_manager_only(client: AppClient, team: Team) -> None:
    client.login(team.corretor)
    for response in (
        client.get("/equipe"),
        client.get("/configuracoes"),
        client.post("/assistente/pausa", {"paused": True}),
        client.put(f"/equipe/{team.outro.user_id}/plantao", {"status": "pausa"}),
        client.post(f"/equipe/{team.outro.user_id}/sessoes/revogar"),
    ):
        assert response.status_code == 403, response.text
        assert _code(response) == "FORBIDDEN"
    client.login(team.gestor)
    members = client.get("/equipe").json()
    assert {m["name"] for m in members} == {team.gestor.name, team.corretor.name, team.outro.name}
    invited = client.post(
        "/equipe", {"name": "Nova Pessoa", "email": "nova-app@exemplo.com", "role": "corretor"}
    )
    assert invited.status_code == 201, invited.text
    assert invited.json()["role"] == "corretor"
    dup = client.post(
        "/equipe", {"name": "Nova Pessoa", "email": "nova-app@exemplo.com", "role": "corretor"}
    )
    assert dup.status_code in {409, 422}
    assert client.delete(f"/equipe/{team.gestor.user_id}").status_code in {409, 422}
    assert client.get("/resultados", params={"periodo": "30d"}).status_code == 200
    client.login(team.corretor)
    own = client.get("/resultados").json()
    assert own["scope"] == "me"  # corretor vê só os próprios números
    assert own["team"] == []


async def test_settings_pause_and_hours(client: AppClient, team: Team) -> None:
    client.login(team.gestor)
    current = client.get("/configuracoes").json()
    assert {c["channel"] for c in current["channels"]} == {"whatsapp", "telegram", "web"}
    assert len(current["broker_hours"]) == 7
    paused = client.post("/assistente/pausa", {"paused": True})
    assert paused.status_code == 200, paused.text
    assert client.get("/auth/me").json()["tenant"]["assistant_paused"] is True
    client.post("/assistente/pausa", {"paused": False})
    assert client.get("/auth/me").json()["tenant"]["assistant_paused"] is False
    hours = {str(d): [["09:00", "18:00"]] for d in range(5)}
    saved = client.put("/configuracoes/horario", {"broker_hours": hours})
    assert saved.status_code == 200, saved.text
    assert saved.json()["broker_hours"]["0"] == [["09:00", "18:00"]]
    empty = client.put("/configuracoes/horario", {"broker_hours": {}})
    assert _code(empty) == "VALIDATION_ERROR"
    wrong = client.put("/configuracoes/horario", {"broker_hours": {"0": [["18:00", "09:00"]]}})
    assert _code(wrong) == "VALIDATION_ERROR"


async def test_pause_duty_leaves_only_new_handoff_alerts(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    async with tenant_session(app_sessions, team.tenant_id) as session:
        for i, person in enumerate((team.corretor, team.outro)):
            phone = f"+551199990000{i}"
            member = await session.scalar(
                select(TenantMember).where(TenantMember.user_id == person.user_id)
            )
            assert member is not None
            member.whatsapp_phone = phone
            session.add(Consent(
                tenant_id=team.tenant_id, user_id=person.user_id, phone_e164=phone,
                purpose=ConsentPurpose.HANDOFF_ALERT, granted_at=datetime.now(UTC),
                evidence="aceite no painel",
            ))  # fmt: skip
    client.login(team.corretor)
    paused = client.put("/me/plantao", {"status": "pausa"})
    assert paused.status_code == 200, paused.text
    assert paused.json()["duty_status"] == "pausa"
    async with tenant_session(app_sessions, team.tenant_id) as session:
        on_duty = await brokers_on_duty(session, datetime.now(UTC))
    assert [b.user_id for b in on_duty] == [team.outro.user_id]
    client.login(team.gestor)
    back = client.put(f"/equipe/{team.corretor.user_id}/plantao", {"status": "online"})
    assert back.status_code == 200
    assert "duty_status_changed" in await _audit(app_sessions, team.tenant_id)


async def test_push_goes_only_to_online_devices_without_pii(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    tokens = {}
    for person in (team.gestor, team.corretor, team.outro):
        client.login(person)
        token = f"{FCM_TOKEN}-{person.user_id.hex[:6]}"
        assert client.post("/devices", {"platform": "android", "token": token}).status_code == 204
        tokens[person.user_id] = token
    client.login(team.outro)
    client.put("/me/plantao", {"status": "pausa"})
    async with tenant_session(app_sessions, team.tenant_id) as session:
        stored = list(await session.scalars(select(AppDevice.token_cipher)))
    assert all(FCM_TOKEN.encode() not in cipher for cipher in stored)  # cifrado no banco

    chat = await create_chat(app_sessions, team.tenant_id, phone=next(LEAD_PHONES))
    sender = FakePushSender()
    dispatcher = PushDispatcher(sessions=app_sessions, keyring=KEYRING, sender=sender)
    conversation = str(chat.conversation_id)
    created = AppEvent(
        team.tenant_id, HANDOFF_CREATED, audience=TEAM,
        data={"handoff_id": str(chat.handoff_id), "conversation_id": conversation},
    )  # fmt: skip
    await dispatcher.dispatch(created)
    assert {t for t, _ in sender.sent} == {
        tokens[team.gestor.user_id],
        tokens[team.corretor.user_id],
    }
    for _, message in sender.sent:
        assert set(message.data) == {"type", "handoff_id", "conversation_id"}
        assert "Cliente Teste" not in message.title + message.body
        assert "+55" not in message.title + message.body

    sender.sent.clear()
    lead = AppEvent(
        team.tenant_id, MESSAGE_NEW, audience=CONVERSATION, ref=conversation,
        data={"conversation_id": conversation, "from": "lead"},
    )  # fmt: skip
    await dispatcher.dispatch(lead)
    assert {t for t, _ in sender.sent} == {tokens[team.gestor.user_id]}  # ninguém assumiu
    sender.sent.clear()
    agent = AppEvent(
        team.tenant_id, MESSAGE_NEW, audience=CONVERSATION, ref=conversation,
        data={"conversation_id": conversation, "from": "agent"},
    )  # fmt: skip
    await dispatcher.dispatch(agent)
    assert sender.sent == []

    client.login(team.corretor)
    assert client.delete(f"/devices/{tokens[team.corretor.user_id]}").status_code == 204
    async with tenant_session(app_sessions, team.tenant_id) as session:
        left = await session.scalar(
            select(AppDevice.id).where(AppDevice.user_id == team.corretor.user_id)
        )
    assert left is None


async def test_removed_member_devices_are_dropped(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    client.login(team.outro)
    client.post("/devices", {"platform": "ios", "token": FCM_TOKEN})
    client.login(team.gestor)
    assert client.delete(f"/equipe/{team.outro.user_id}").status_code == 204
    async with tenant_session(app_sessions, team.tenant_id) as session:
        left = await session.scalar(
            select(AppDevice.id).where(AppDevice.user_id == team.outro.user_id)
        )
    assert left is None


async def test_manager_of_one_broker_of_another(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    """O papel vale por imobiliária: gestor numa, corretor noutra."""
    other = await create_tenant(ops_sessions, "Segunda")
    await add_member(app_sessions, other, team.gestor, MemberRole.CORRETOR)
    client.login(team.gestor, tenant_id=other)
    assert client.get("/equipe").status_code == 403
    client.login(team.gestor, tenant_id=team.tenant_id)
    assert client.get("/equipe").status_code == 200
