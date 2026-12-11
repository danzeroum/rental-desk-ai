"""Isolamento entre imobiliárias em todas as rotas do app (RLS com FORCE) e tempo real (SSE)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import select

from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import Block
from tests.integration.app_client import (
    AppClient,
    Chat,
    Sessions,
    Team,
    app_client,
    create_chat,
    create_team,
    seed_catalog,
)
from tests.integration.test_app_gestao import _visit

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


# --- Isolamento -----------------------------------------------------------------------------


async def test_other_tenant_sees_and_touches_nothing(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await seed_catalog(ops_sessions, app_sessions, team.tenant_id)
    chat = await create_chat(app_sessions, team.tenant_id)
    visit = await _visit(app_sessions, team, team.corretor.user_id)
    async with tenant_session(app_sessions, team.tenant_id) as session:
        block_id = await session.scalar(select(Block.id).limit(1))
    rival = await create_team(ops_sessions, app_sessions)
    client.login(rival.gestor)

    conv, handoff = chat.conversation_id, chat.handoff_id
    member, card = team.corretor.user_id, {"property_code": "CASA01"}
    send = {"text": "oi", "client_id": str(uuid.uuid4())}
    block = {"start_date": "2027-05-01", "end_date": "2027-05-03"}
    not_found: list[Callable[[], Response]] = [
        lambda: client.post(f"/passagens/{handoff}/assumir"),
        lambda: client.post(f"/passagens/{handoff}/reatribuir", {"user_id": str(member)}),
        lambda: client.post(f"/passagens/{handoff}/desfecho", {"outcome": "won"}),
        lambda: client.get(f"/conversas/{conv}"),
        lambda: client.get(f"/conversas/{conv}/mensagens"),
        lambda: client.post(f"/conversas/{conv}/mensagens", send),
        lambda: client.get(f"/conversas/{conv}/templates"),
        lambda: client.post(f"/conversas/{conv}/fichas", card),
        lambda: client.post(f"/conversas/{conv}/devolver-ia"),
        lambda: client.post(f"/visitas/{visit}/confirmar"),
        lambda: client.post(f"/visitas/{visit}/recusar"),
        lambda: client.get("/imoveis/CASA01"),
        lambda: client.get("/imoveis/CASA01/disponibilidade", params={"mes": "2026-12"}),
        lambda: client.post("/imoveis/CASA01/bloqueios", block),
        lambda: client.delete(f"/bloqueios/{block_id}"),
        lambda: client.delete(f"/equipe/{member}"),
        lambda: client.post(f"/equipe/{member}/sessoes/revogar"),
        lambda: client.put(f"/equipe/{member}/plantao", {"status": "pausa"}),
    ]
    for call in not_found:
        response = call()
        assert response.status_code == 404, response.request.url
        assert response.json()["error"]["code"] == "NOT_FOUND"

    empty: list[tuple[str, Callable[[dict[str, Any] | list[Any]], Any]]] = [
        ("/passagens?filtro=todas", lambda b: b["items"]),  # type: ignore[call-overload]
        ("/imoveis", lambda b: b["items"]),  # type: ignore[call-overload]
        ("/visitas?periodo=semana&escopo=todas", lambda b: b),
    ]
    for path, items in empty:
        assert items(client.get(path).json()) == [], path
    names = {m["name"] for m in client.get("/equipe").json()}
    assert names == {rival.gestor.name, rival.corretor.name, rival.outro.name}

    # Nada mudou do lado da imobiliária A.
    client.login(team.gestor)
    mine = client.get(f"/conversas/{conv}").json()
    assert mine["handoff"]["status"] == "open"
    assert mine["muted_until"] is None


async def test_token_of_one_tenant_never_reads_other(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    """O tenant do token manda: não há parâmetro de tenant que o app possa trocar."""
    rival = await create_team(ops_sessions, app_sessions)
    await create_chat(app_sessions, rival.tenant_id)
    client.login(team.gestor)
    page = client.get("/passagens", params={"filtro": "todas"}).json()
    assert page["items"] == []
    assert page["counts"] == {"abertas": 0, "sem_desfecho": 0, "todas": 0}
    assert client.get("/auth/me").json()["tenant"]["id"] == str(team.tenant_id)


# --- Tempo real (SSE) -----------------------------------------------------------------------


def _stream(client: AppClient, token: str) -> tuple[str, float]:
    started = time.monotonic()
    response = client.http.get("/api/v1/app/stream", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return response.text, time.monotonic() - started


def _while_streaming(
    client: AppClient, token: str, action: Callable[[], Any], delay: float = 0.6
) -> tuple[str, float]:
    """Abre o stream e, com ele aberto, executa `action` noutro fio."""

    def later() -> Any:
        time.sleep(delay)
        return action()

    with ThreadPoolExecutor(max_workers=2) as pool:
        stream = pool.submit(_stream, client, token)
        done = pool.submit(later)
        done.result()
        return stream.result()


def _assume(client: AppClient, token: str, chat: Chat) -> Response:
    return client.post(f"/passagens/{chat.handoff_id}/assumir", token=token)


async def test_stream_filters_by_role(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    visible = await create_chat(app_sessions, team.tenant_id)
    hidden = await create_chat(app_sessions, team.tenant_id)
    broker = client.login(team.corretor)["access_token"]
    other = client.login(team.outro)["access_token"]
    manager = client.login(team.gestor)["access_token"]
    _assume(client, other, hidden)  # a passagem `hidden` é da colega

    def act() -> None:
        assert _assume(client, broker, visible).status_code == 200
        body = {"text": "Oi!", "client_id": str(uuid.uuid4())}
        client.post(f"/conversas/{hidden.conversation_id}/mensagens", body, token=other)

    text, _ = _while_streaming(client, broker, act)
    assert text.startswith(": conectado")
    assert "event: passagem.atualizada" in text
    assert str(visible.handoff_id) in text
    assert str(hidden.conversation_id) not in text  # mensagem da conversa da colega: não
    text, _ = _while_streaming(
        client, manager,
        lambda: client.post(f"/conversas/{hidden.conversation_id}/mensagens",
                            {"text": "De novo", "client_id": str(uuid.uuid4())}, token=other),
    )  # fmt: skip
    assert "event: mensagem.nova" in text  # gestor vê tudo
    assert str(hidden.conversation_id) in text
    assert "De novo" not in text  # o evento só avisa; o texto vem pela API


async def test_stream_closes_on_revocation(client: AppClient, team: Team) -> None:
    broker = client.login(team.corretor)["access_token"]
    manager = client.login(team.gestor)["access_token"]
    text, elapsed = _while_streaming(
        client, broker,
        lambda: client.post(f"/equipe/{team.corretor.user_id}/sessoes/revogar", token=manager),
    )  # fmt: skip
    assert "event: sessao.revogada" in text
    assert elapsed < client_stream_seconds(client) + 1
    refused = client.http.get("/api/v1/app/stream", headers={"Authorization": f"Bearer {broker}"})
    assert refused.status_code == 401
    assert refused.json()["error"]["code"] == "SESSION_REVOKED"


def client_stream_seconds(client: AppClient) -> float:
    state: Any = client.http.app.state  # type: ignore[attr-defined]
    return float(state.app_api.stream_seconds)


async def test_stream_of_other_tenant_hears_nothing(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    rival = await create_team(ops_sessions, app_sessions)
    chat = await create_chat(app_sessions, team.tenant_id)
    mine = client.login(team.gestor)["access_token"]
    theirs = client.login(rival.gestor)["access_token"]
    text, _ = _while_streaming(client, theirs, lambda: _assume(client, mine, chat))
    assert "event:" not in text
    assert ": ping" in text  # a conexão seguiu viva e conferida
