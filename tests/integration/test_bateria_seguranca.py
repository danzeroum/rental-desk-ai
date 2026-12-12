"""Bateria do piloto, pilar 1: matriz de segurança sobre **todas** as rotas com id.

Complementa `test_public_and_security.py` (que cobre "sem login": 303/401/CSRF) com o caso que
importa no piloto: alguém **autenticado** de uma imobiliária tentando os ids de outra.

- **FORCE RLS por rota:** a gestora da imobiliária A chama cada rota do app (Bearer) e do
  painel (cookie + CSRF) com os ids reais da imobiliária B. Nunca há sucesso nem 500, a
  resposta não traz o cliente de B e o estado de B não muda.
- **Credencial certa no lugar certo:** o Bearer não abre o painel; o cookie do painel não
  abre a API do app.
- **RBAC:** o corretor recebe 403 nas rotas só do gestor.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import func, select, update

from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import (
    AppDevice,
    Block,
    Contact,
    ConversationMedia,
    Handoff,
    Message,
    Property,
    Tenant,
    TenantMember,
)
from tests.integration.app_client import (
    API,
    AppClient,
    Chat,
    Sessions,
    Team,
    app_client,
    create_chat,
    create_team,
    seed_catalog,
)
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_public_and_security import _walk

pytestmark = pytest.mark.integration
OTHER_GUEST = "Hóspede-Da-Outra-Imobiliária"
METHODS = frozenset({"GET", "POST", "PUT", "DELETE"})


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as c:
        c.clock.now = datetime.now(UTC)
        yield c


class Other:
    """A imobiliária B, com tudo que tem id: passagem, conversa, imagem, imóvel, bloqueio,
    planilha e pessoas."""

    def __init__(self, team: Team, chat: Chat, ids: dict[str, str]) -> None:
        self.team, self.chat, self.ids = team, chat, ids

    @classmethod
    async def create(cls, ops: Sessions, app: Sessions, client: AppClient | None = None) -> Other:
        team = await create_team(ops, app)
        await seed_catalog(ops, app, team.tenant_id)
        chat = await create_chat(app, team.tenant_id)
        async with tenant_session(app, team.tenant_id) as session:
            await session.execute(
                update(Contact).where(Contact.id == chat.contact_id)
                .values(profile_name=OTHER_GUEST)
            )  # fmt: skip
            message_id = await session.scalar(
                select(Message.id).where(Message.conversation_id == chat.conversation_id)
            )
            media = ConversationMedia(
                tenant_id=team.tenant_id, conversation_id=chat.conversation_id,
                message_id=message_id, storage_key=f"{team.tenant_id}/{uuid.uuid4()}.jpg",
                mime_type="image/jpeg", size_bytes=10, sha256="0" * 64,
                expires_at=datetime(2099, 1, 1, tzinfo=UTC),
            )  # fmt: skip
            session.add(media)
            await session.flush()
            code = await session.scalar(select(Property.code).limit(1))
            block = await session.scalar(select(Block.id).limit(1))
        async with ops() as session:
            snapshot = await session.scalar(
                select(Tenant.active_snapshot_id).where(Tenant.id == team.tenant_id)
            )
        ids = {
            "handoff_id": str(chat.handoff_id), "conversation_id": str(chat.conversation_id),
            "media_id": str(media.id), "user_id": str(team.corretor.user_id),
            "code": str(code), "block_id": str(block), "snapshot_id": str(snapshot),
        }  # fmt: skip
        other = cls(team, chat, ids)
        if client is not None:  # um aparelho de B registrado de verdade
            client.login(team.corretor)
            token = "fcm-da-outra-" + "x" * 30
            assert (
                client.post("/devices", {"platform": "android", "token": token}).status_code == 204
            )
            ids["token"] = token
            client.tokens = {}
        return other

    def path(self, template: str) -> str:
        """Troca cada `{param}` pelo id de B; sem id conhecido, um UUID qualquer."""
        return re.sub(
            r"\{([^}]+)\}", lambda m: self.ids.get(m.group(1), str(uuid.uuid4())), template
        )

    async def state(self, app: Sessions) -> dict[str, Any]:
        tenant_id = self.team.tenant_id
        async with tenant_session(app, tenant_id) as session:
            handoff = await session.get(Handoff, self.chat.handoff_id)
            assert handoff is not None
            return {
                "handoff": (handoff.status, handoff.assumed_by, handoff.outcome),
                "messages": await session.scalar(select(func.count()).select_from(Message)),
                "blocks": await session.scalar(select(func.count()).select_from(Block)),
                "members": await session.scalar(select(func.count()).select_from(TenantMember)),
                "media": await session.scalar(select(func.count()).select_from(ConversationMedia)),
                "devices": await session.scalar(select(func.count()).select_from(AppDevice)),
                "contact": await session.scalar(
                    select(Contact.opted_out_at).where(Contact.id == self.chat.contact_id)
                ),
            }


def routes_with_ids(app: Any, prefix: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for path, route in _walk(app.routes):
        if isinstance(route, APIRoute) and path.startswith(prefix) and "{" in path:
            found += [(m, path) for m in sorted(route.methods or ()) if m in METHODS]
    return found


def assert_refused(method: str, path: str, status: int, text: str) -> None:
    assert status < 500, (method, path, status)
    assert not 200 <= status < 300, (method, path, status, text[:200])
    assert OTHER_GUEST not in text, (method, path)


async def test_app_api_never_reaches_another_tenant(
    client: AppClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    mine = await create_team(ops_sessions, app_sessions)
    other = await Other.create(ops_sessions, app_sessions, client)
    before = await other.state(app_sessions)
    client.login(mine.gestor)
    routes = routes_with_ids(client.http.app, API)
    assert len(routes) >= 20  # a lista não ficou vazia por engano
    body = {"text": "oi", "client_id": str(uuid.uuid4()), "outcome": "ganho",
            "property_code": other.ids["code"], "user_id": str(mine.corretor.user_id),
            "start_date": "2027-01-10", "end_date": "2027-01-12", "on_duty": True}  # fmt: skip
    for method, template in routes:
        path = other.path(template).removeprefix(API)
        response = client.http.request(
            method, API + path, headers=client._headers(None),
            json=body if method in {"POST", "PUT"} else None,
        )  # fmt: skip
        if (method, template) == ("DELETE", f"{API}/devices/{{token}}"):
            # Sair do aparelho é idempotente e só vale para o próprio usuário: 204 sem efeito
            # (o aparelho de B continua registrado, conferido no estado abaixo).
            assert response.status_code == 204
            continue
        assert_refused(method, template, response.status_code, response.text)
    assert await other.state(app_sessions) == before


async def test_panel_never_reaches_another_tenant(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    mine = await create_team(ops_sessions, app_sessions)
    other = await Other.create(ops_sessions, app_sessions)
    before = await other.state(app_sessions)
    assert panel.login(mine.gestor.email, mine.gestor.totp_secret).status_code == 303
    routes = routes_with_ids(panel.app, "/painel/")
    assert len(routes) >= 15
    form = {"texto": "oi", "client_id": str(uuid.uuid4()), "desfecho": "ganho",
            "codigo": other.ids["code"], "user_id": str(mine.corretor.user_id)}  # fmt: skip
    for method, template in routes:
        path = other.path(template)
        response = panel.get(path) if method == "GET" else panel.post(path, form)
        location = response.headers.get("location", "")
        # Painel sem JS: a ação recusada volta por PRG (303) para uma página da própria
        # imobiliária, nunca para a de B; o estado de B é conferido no fim.
        if response.status_code == 303:
            assert other.ids["conversation_id"] not in location, (template, location)
            continue
        assert_refused(method, template, response.status_code, response.text)
    assert await other.state(app_sessions) == before


async def test_each_credential_only_opens_its_own_door(
    client: AppClient, panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    team = await create_team(ops_sessions, app_sessions)
    client.login(team.gestor)
    bearer = {"Authorization": f"Bearer {client.tokens['access_token']}"}
    page = panel.http.get("/painel/passagens", headers=bearer, follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/login"

    panel.clock.advance(seconds=60)  # o código TOTP do app não vale de novo (anti-replay)
    assert panel.login(team.gestor.email, team.gestor.totp_secret).status_code == 303
    assert panel.get("/painel/passagens").status_code == 200  # o cookie vale no painel…
    api = panel.http.get(API + "/passagens", follow_redirects=False)
    assert api.status_code == 401  # …e não na API do app (sem CSRF, só Bearer)
    assert api.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_broker_gets_403_on_manager_only_routes(
    client: AppClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    team = await create_team(ops_sessions, app_sessions)
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.corretor)
    target = team.outro.user_id
    refused = [
        client.delete(f"/equipe/{target}"),
        client.post(f"/equipe/{target}/sessoes/revogar"),
        client.put(f"/equipe/{target}/plantao", {"on_duty": False}),
        client.post(f"/passagens/{chat.handoff_id}/reatribuir", {"user_id": str(target)}),
    ]
    for response in refused:
        assert response.status_code == 403, (response.request.url, response.text)
        assert response.json()["error"]["code"] == "FORBIDDEN"
    async with tenant_session(app_sessions, team.tenant_id) as session:
        members = await session.scalar(select(func.count()).select_from(TenantMember))
        handoff = await session.get(Handoff, chat.handoff_id)
    assert members == 3 and handoff is not None and handoff.assumed_by is None
