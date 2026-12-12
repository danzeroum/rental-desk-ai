"""Bateria do piloto, pilar 3: ciclo de vida da sessão do app além do caminho feliz.

Sair só com o refresh (access vencido), refresh desconhecido ou de outra imobiliária, e
remoção da equipe levando junto os aparelhos (sem push para quem saiu da equipe).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import AppDevice, AppSession, AuditLog
from tests.integration.app_client import AppClient, Sessions, Team, app_client, create_team

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


def _code(response: object) -> str:
    return str(response.json()["error"]["code"])  # type: ignore[attr-defined]


async def _live_sessions(app: Sessions, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
    async with tenant_session(app, tenant_id) as session:
        found = await session.scalar(
            select(func.count()).select_from(AppSession).where(
                AppSession.user_id == user_id, AppSession.revoked_at.is_(None)
            )
        )  # fmt: skip
    return int(found or 0)


async def _audit(app: Sessions, tenant_id: uuid.UUID) -> list[str]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(select(AuditLog.event_type)))


async def test_logout_with_only_the_refresh_revokes_the_family(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    body = client.login(team.corretor)
    client.clock.advance(minutes=15, seconds=1)  # access vencido: sobra o refresh
    assert client.get("/auth/me").status_code == 401
    out = client.post("/auth/logout", {"refresh_token": body["refresh_token"]})
    assert out.status_code == 204
    assert await _live_sessions(app_sessions, team.tenant_id, team.corretor.user_id) == 0
    again = client.post("/auth/refresh", {"refresh_token": body["refresh_token"]})
    assert again.status_code == 401
    assert (await _audit(app_sessions, team.tenant_id)).count("app_logout") == 1


@pytest.mark.parametrize(
    "refresh",
    ["lixo", "", "00000000-0000-4000-8000-000000000000.segredo-que-nao-existe", "a.b.c.d"],
)
async def test_logout_with_unknown_refresh_is_quiet_and_harmless(
    client: AppClient, team: Team, app_sessions: Sessions, refresh: str
) -> None:
    client.login(team.corretor)
    client.clock.advance(minutes=15, seconds=1)
    out = client.post("/auth/logout", {"refresh_token": refresh})
    assert out.status_code == 204  # sair nunca falha nem diz se o token existia
    assert await _live_sessions(app_sessions, team.tenant_id, team.corretor.user_id) == 1


async def test_refresh_of_another_tenant_cannot_be_used_to_log_it_out(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    other = await create_team(ops_sessions, app_sessions)
    victim = client.login(other.corretor)
    client.login(team.corretor)
    _, secret = victim["refresh_token"].split(".", 1)
    forged = f"{team.tenant_id}.{secret}"  # segredo de B apontando para o tenant A
    assert client.post("/auth/logout", {"refresh_token": forged}, token="").status_code == 204
    assert client.post("/auth/refresh", {"refresh_token": forged}).status_code == 401
    assert await _live_sessions(app_sessions, other.tenant_id, other.corretor.user_id) == 1
    renewed = client.post("/auth/refresh", {"refresh_token": victim["refresh_token"]})
    assert renewed.status_code == 200


async def test_logout_with_valid_access_ignores_the_body_refresh(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    broker = client.login(team.corretor)
    manager = client.login(team.gestor)
    out = client.post(
        "/auth/logout",
        {"refresh_token": broker["refresh_token"]},
        token=manager["access_token"],
    )
    assert out.status_code == 204
    assert await _live_sessions(app_sessions, team.tenant_id, team.gestor.user_id) == 0
    assert await _live_sessions(app_sessions, team.tenant_id, team.corretor.user_id) == 1


async def test_removed_member_loses_sessions_and_devices(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    broker = client.login(team.outro)
    device = {"token": "fcm-do-corretor-" + "y" * 30, "platform": "android"}
    assert client.post("/devices", device, token=broker["access_token"]).status_code == 204
    manager = client.login(team.gestor)
    removed = client.delete(f"/equipe/{team.outro.user_id}", token=manager["access_token"])
    assert removed.status_code == 204
    async with tenant_session(app_sessions, team.tenant_id) as session:
        devices = await session.scalar(
            select(func.count()).select_from(AppDevice).where(
                AppDevice.user_id == team.outro.user_id
            )
        )  # fmt: skip
    assert devices == 0  # sem push para quem saiu da equipe (D098)
    assert await _live_sessions(app_sessions, team.tenant_id, team.outro.user_id) == 0
    assert client.get("/auth/me", token=broker["access_token"]).status_code == 401
