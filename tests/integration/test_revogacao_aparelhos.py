"""Revogação de sessões leva junto os aparelhos de push (D098, adendo D103), sob FORCE RLS.

- gestor encerra as sessões (app ou painel) → sessões revogadas, `app_device` da pessoa
  nesta imobiliária apagados, `sessao.revogada` emitido, nenhum push sai para ela;
- quem está em duas imobiliárias perde só as sessões e aparelhos da que revogou;
- replay de refresh e saída apagam os aparelhos só quando não sobra sessão ativa ali;
- entrar de novo permite registrar o aparelho e voltar a receber push;
- trilha e logs com a contagem, nunca token, hash do token ou dado pessoal.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
import structlog
from sqlalchemy import func, select, text

from app.adapters.push import FakePushSender
from app.core import app_events
from app.core.app_events import HANDOFF_CREATED, SESSION_REVOKED, TEAM, AppEvent
from app.core.config import Settings
from app.core.rls import tenant_session
from app.core.security import hash_token
from app.models import AppDevice, AppSession, AuditLog
from app.models.enums import MemberRole
from app.workers.app_push import PushDispatcher
from tests.factories import create_tenant
from tests.integration.app_client import (
    KEYRING,
    LEAD_PHONES,
    AppClient,
    Person,
    Sessions,
    Team,
    add_member,
    app_client,
    create_chat,
    create_team,
)
from tests.integration.panel_client import PanelClient, panel_client

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


@pytest.fixture
def recorded() -> Iterator[app_events.RecordingSink]:
    """Troca o destino dos eventos por um gravador (restaura o anterior no fim)."""
    previous = app_events.current_sink()
    sink = app_events.RecordingSink()
    app_events.configure(sink)
    yield sink
    app_events.configure(previous)


def _device_token(person: Person, label: str = "a") -> str:
    return f"fcm-{label}-{person.user_id.hex}-" + "t" * 24


def _register(client: AppClient, token: str, access: str | None = None) -> None:
    body = {"platform": "android", "token": token}
    assert client.post("/devices", body, token=access).status_code == 204


async def _devices(app: Sessions, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
    async with tenant_session(app, tenant_id) as session:
        found = await session.scalar(
            select(func.count()).select_from(AppDevice).where(AppDevice.user_id == user_id)
        )
    return int(found or 0)


async def _live(app: Sessions, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
    async with tenant_session(app, tenant_id) as session:
        found = await session.scalar(
            select(func.count()).select_from(AppSession).where(
                AppSession.user_id == user_id, AppSession.revoked_at.is_(None)
            )
        )  # fmt: skip
    return int(found or 0)


async def _trail(app: Sessions, tenant_id: uuid.UUID, event_type: str) -> list[dict[str, Any]]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(
            select(AuditLog.payload).where(AuditLog.event_type == event_type)
        )
        return [dict(row) for row in rows]


async def _push_team(app: Sessions, tenant_id: uuid.UUID) -> FakePushSender:
    """Dispara `passagem.criada` para a equipe e devolve o que teria saído."""
    sender = FakePushSender()
    chat = await create_chat(app, tenant_id, phone=next(LEAD_PHONES))
    data = {"handoff_id": str(chat.handoff_id), "conversation_id": str(chat.conversation_id)}
    event = AppEvent(tenant_id, HANDOFF_CREATED, audience=TEAM, data=data)
    await PushDispatcher(sessions=app, keyring=KEYRING, sender=sender).dispatch(event)
    return sender


def _revoked_for(sink: app_events.RecordingSink, user_id: uuid.UUID) -> list[AppEvent]:
    return [e for e in sink.events if e.type == SESSION_REVOKED and e.ref == str(user_id)]


def _assert_secretless(blob: str, *secrets: str) -> None:
    for secret in secrets:
        assert secret not in blob
        assert hash_token(secret) not in blob


# --- Gestor encerra as sessões --------------------------------------------------------------


async def test_manager_ending_sessions_drops_devices_and_silences_push(
    client: AppClient, team: Team, app_sessions: Sessions, recorded: app_events.RecordingSink
) -> None:
    broker = client.login(team.corretor)
    phone, tablet = _device_token(team.corretor, "celular"), _device_token(team.corretor, "tablet")
    _register(client, phone, broker["access_token"])
    _register(client, tablet, broker["access_token"])
    client.login(team.outro)
    colleague = _device_token(team.outro)
    _register(client, colleague)
    manager = client.login(team.gestor)

    with structlog.testing.capture_logs() as logs:
        out = client.post(
            f"/equipe/{team.corretor.user_id}/sessoes/revogar", token=manager["access_token"]
        )
        client.run(app_events.drain)
    assert out.status_code == 204

    assert await _live(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    assert await _devices(app_sessions, team.tenant_id, team.outro.user_id) == 1  # colega fica
    assert _revoked_for(recorded, team.corretor.user_id)
    assert client.get("/auth/me", token=broker["access_token"]).status_code == 401

    sent = await _push_team(app_sessions, team.tenant_id)
    assert {token for token, _ in sent.sent} == {colleague}  # nada para quem foi encerrado

    trail = await _trail(app_sessions, team.tenant_id, "app_sessions_revoked")
    assert trail == [{
        "user_id": str(team.corretor.user_id), "by": str(team.gestor.user_id),
        "sessions": 1, "devices": 2,
    }]  # fmt: skip
    _assert_secretless(json.dumps(trail) + repr(logs), phone, tablet)
    _assert_secretless(repr(logs), team.corretor.email, team.corretor.name)


async def test_member_in_two_agencies_keeps_the_other_one_intact(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    other_tenant = await create_tenant(ops_sessions, "Imobiliária Vizinha")
    await add_member(app_sessions, other_tenant, team.corretor, MemberRole.CORRETOR)
    in_a = client.login(team.corretor, team.tenant_id)
    _register(client, _device_token(team.corretor, "a"), in_a["access_token"])
    in_b = client.login(team.corretor, other_tenant)
    token_b = _device_token(team.corretor, "b")
    _register(client, token_b, in_b["access_token"])
    manager = client.login(team.gestor)

    out = client.post(
        f"/equipe/{team.corretor.user_id}/sessoes/revogar", token=manager["access_token"]
    )
    assert out.status_code == 204

    assert await _live(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    assert await _live(app_sessions, other_tenant, team.corretor.user_id) == 1
    assert await _devices(app_sessions, other_tenant, team.corretor.user_id) == 1
    assert client.get("/auth/me", token=in_b["access_token"]).status_code == 200
    renewed = client.post("/auth/refresh", {"refresh_token": in_b["refresh_token"]})
    assert renewed.status_code == 200
    sent = await _push_team(app_sessions, other_tenant)
    assert [token for token, _ in sent.sent] == [token_b]


async def test_cleanup_runs_under_force_rls_without_bypass(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    client.login(team.corretor)
    _register(client, _device_token(team.corretor))
    manager = client.login(team.gestor)
    client.post(f"/equipe/{team.corretor.user_id}/sessoes/revogar", token=manager["access_token"])
    async with tenant_session(app_sessions, team.tenant_id) as session:
        bypass = await session.scalar(
            text("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user")
        )
        forced = await session.scalar(text(
            "SELECT bool_and(relforcerowsecurity) FROM pg_class "
            "WHERE relname IN ('app_device', 'app_session')"
        ))  # fmt: skip
    assert bypass is False
    assert forced is True


# --- Replay do refresh ----------------------------------------------------------------------


async def test_refresh_replay_without_other_session_drops_devices(
    client: AppClient, team: Team, app_sessions: Sessions, recorded: app_events.RecordingSink
) -> None:
    first = client.login(team.corretor)
    token = _device_token(team.corretor)
    _register(client, token)
    rotated = client.post("/auth/refresh", {"refresh_token": first["refresh_token"]})
    assert rotated.status_code == 200

    with structlog.testing.capture_logs() as logs:
        replay = client.post("/auth/refresh", {"refresh_token": first["refresh_token"]})
        client.run(app_events.drain)
    assert replay.json()["error"]["code"] == "REFRESH_REUSED"

    assert await _live(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    assert _revoked_for(recorded, team.corretor.user_id)
    trail = await _trail(app_sessions, team.tenant_id, "app_refresh_reused")
    assert len(trail) == 1 and trail[0]["devices"] == 1
    _assert_secretless(json.dumps(trail) + repr(logs), token, first["refresh_token"])
    sent = await _push_team(app_sessions, team.tenant_id)
    assert token not in {t for t, _ in sent.sent}


async def test_refresh_replay_keeps_devices_while_another_session_is_alive(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    stolen = client.login(team.corretor)  # aparelho antigo, cujo refresh foi copiado
    legit = client.login(team.corretor)  # aparelho atual, sessão legítima
    token = _device_token(team.corretor)
    _register(client, token, legit["access_token"])
    client.post("/auth/refresh", {"refresh_token": stolen["refresh_token"]})

    replay = client.post("/auth/refresh", {"refresh_token": stolen["refresh_token"]})
    assert replay.json()["error"]["code"] == "REFRESH_REUSED"
    assert await _live(app_sessions, team.tenant_id, team.corretor.user_id) == 1
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 1
    trail = await _trail(app_sessions, team.tenant_id, "app_refresh_reused")
    assert trail[0]["devices"] == 0

    assert client.post("/auth/logout", token=legit["access_token"]).status_code == 204
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 0


# --- Saída ----------------------------------------------------------------------------------


async def test_logout_of_last_session_clears_orphan_devices(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    phone = client.login(team.corretor)
    _register(client, _device_token(team.corretor, "celular"), phone["access_token"])
    tablet = client.login(team.corretor)
    _register(client, _device_token(team.corretor, "tablet"), tablet["access_token"])

    assert client.post("/auth/logout", token=phone["access_token"]).status_code == 204
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 2  # tablet vivo

    client.clock.advance(minutes=15, seconds=1)  # access vencido: sai só com o refresh
    out = client.post("/auth/logout", {"refresh_token": tablet["refresh_token"]}, token="")
    assert out.status_code == 204
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    trail = await _trail(app_sessions, team.tenant_id, "app_logout")
    assert sorted(t["devices"] for t in trail) == [0, 2]


async def test_logout_keeps_the_informed_device_removal(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    """Fluxo do app: apaga o próprio token (`DELETE /devices`) e depois sai."""
    client.login(team.corretor)
    token = _device_token(team.corretor)
    _register(client, token)
    assert client.delete("/devices", {"token": token}).status_code == 204
    assert client.post("/auth/logout").status_code == 204
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    trail = await _trail(app_sessions, team.tenant_id, "app_logout")
    assert trail[0]["devices"] == 0


# --- Volta legítima -------------------------------------------------------------------------


async def test_login_after_revocation_registers_again_and_gets_push(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    client.login(team.corretor)
    token = _device_token(team.corretor)
    _register(client, token)
    manager = client.login(team.gestor)
    client.post(f"/equipe/{team.corretor.user_id}/sessoes/revogar", token=manager["access_token"])
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 0

    back = client.login(team.corretor)
    _register(client, token, back["access_token"])  # mesmo aparelho, mesmo token do FCM
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 1
    sent = await _push_team(app_sessions, team.tenant_id)
    assert token in {t for t, _ in sent.sent}


# --- Pessoa fora da equipe ao renovar -------------------------------------------------------


async def test_refresh_after_removal_persists_the_revocation(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    """A revogação feita na recusa precisa sobreviver ao erro (antes era desfeita junto)."""
    body = client.login(team.outro)
    _register(client, _device_token(team.outro))
    async with tenant_session(app_sessions, team.tenant_id) as session:
        await session.execute(text(
            "DELETE FROM tenant_member WHERE user_id = :u"
        ), {"u": team.outro.user_id})  # fmt: skip
    refused = client.post("/auth/refresh", {"refresh_token": body["refresh_token"]})
    assert refused.json()["error"]["code"] == "SESSION_REVOKED"
    assert await _live(app_sessions, team.tenant_id, team.outro.user_id) == 0
    assert await _devices(app_sessions, team.tenant_id, team.outro.user_id) == 0
    trail = await _trail(app_sessions, team.tenant_id, "app_session_member_gone")
    assert trail == [{"user_id": str(team.outro.user_id), "sid": trail[0]["sid"], "devices": 1}]


# --- Painel web -----------------------------------------------------------------------------


@pytest.fixture
def panel(settings: Settings, client: AppClient) -> Iterator[PanelClient]:
    with panel_client(settings, flush=False) as p:
        p.app.state.auth.clock = client.clock
        p.clock = client.clock
        yield p


async def test_panel_ends_app_sessions_with_the_same_rule(
    client: AppClient, panel: PanelClient, team: Team, app_sessions: Sessions,
    ops_sessions: Sessions,
) -> None:  # fmt: skip
    broker = client.login(team.corretor)
    token = _device_token(team.corretor)
    _register(client, token, broker["access_token"])
    panel.login(team.gestor.email, team.gestor.totp_secret)

    page = panel.get("/painel/equipe")
    assert f"/painel/membros/{team.corretor.user_id}/sessoes/encerrar" in page.text
    out = panel.post(f"/painel/membros/{team.corretor.user_id}/sessoes/encerrar")
    assert out.status_code == 200
    assert "Sessões do app encerradas" in out.text

    assert await _live(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    assert await _devices(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    assert client.get("/auth/me", token=broker["access_token"]).status_code == 401
    trail = await _trail(app_sessions, team.tenant_id, "app_sessions_revoked")
    assert trail[0]["devices"] == 1 and trail[0]["by"] == str(team.gestor.user_id)
    _assert_secretless(json.dumps(trail), token)

    stranger = await create_team(ops_sessions, app_sessions)  # pessoa de outra imobiliária
    assert (
        panel.post(f"/painel/membros/{stranger.corretor.user_id}/sessoes/encerrar").status_code
        == 404
    )
    no_csrf = panel.http.post(f"/painel/membros/{team.outro.user_id}/sessoes/encerrar")
    assert no_csrf.status_code in {400, 403}


async def test_panel_member_removal_also_drops_app_devices(
    client: AppClient, panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    client.login(team.outro)
    _register(client, _device_token(team.outro))
    panel.login(team.gestor.email, team.gestor.totp_secret)
    assert panel.post(f"/painel/membros/{team.outro.user_id}/remover").status_code == 303
    assert await _live(app_sessions, team.tenant_id, team.outro.user_id) == 0
    assert await _devices(app_sessions, team.tenant_id, team.outro.user_id) == 0
