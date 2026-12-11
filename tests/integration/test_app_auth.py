"""Login do app móvel (D098): 3 etapas, operador barrado, rotação do refresh e revogação."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import AppSession, AuditLog
from app.models.enums import MemberRole
from tests.factories import create_tenant
from tests.integration.app_client import (
    AppClient,
    Sessions,
    Team,
    add_member,
    app_client,
    create_person,
    create_team,
)
from tests.integration.panel_client import PASSWORD

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


def _code(response: object) -> str:
    body = response.json()  # type: ignore[attr-defined]
    return str(body["error"]["code"])


async def test_three_step_login_returns_session_and_me(client: AppClient, team: Team) -> None:
    body = client.login(team.gestor)
    assert body["expires_in"] == 900
    assert body["refresh_token"].startswith(f"{team.tenant_id}.")
    session = body["session"]
    assert session["tenant"]["id"] == str(team.tenant_id)
    assert session["role"] == "gestor"
    me = client.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["id"] == str(team.gestor.user_id)


async def test_wrong_password_and_wrong_code(client: AppClient, team: Team) -> None:
    wrong = client.post("/auth/login", {"email": team.gestor.email, "password": "errada"})
    assert wrong.status_code == 401
    assert _code(wrong) == "INVALID_CREDENTIALS"
    step = client.post("/auth/login", {"email": team.gestor.email, "password": PASSWORD}).json()
    bad = client.post("/auth/totp", {"mfa_token": step["mfa_token"], "code": "000000"})
    assert _code(bad) == "INVALID_TOTP"


async def test_mfa_token_expires_in_five_minutes(client: AppClient, team: Team) -> None:
    step = client.post("/auth/login", {"email": team.gestor.email, "password": PASSWORD}).json()
    client.clock.advance(minutes=5, seconds=1)
    late = client.post("/auth/totp", {"mfa_token": step["mfa_token"], "code": "123456"})
    assert late.status_code == 401
    assert _code(late) == "MFA_EXPIRED"


async def test_operator_is_refused(client: AppClient, app_sessions: Sessions) -> None:
    operator = await create_person(app_sessions, name="Operador", operator=True)
    response = client.post("/auth/login", {"email": operator.email, "password": PASSWORD})
    assert response.status_code == 403
    assert _code(response) == "OPERATOR_NOT_ALLOWED"


async def test_without_authenticator_points_to_panel(
    client: AppClient, app_sessions: Sessions, team: Team
) -> None:
    person = await create_person(app_sessions, name="Sem TOTP", totp=False)
    await add_member(app_sessions, team.tenant_id, person, MemberRole.CORRETOR)
    response = client.post("/auth/login", {"email": person.email, "password": PASSWORD})
    assert response.status_code == 403
    assert "painel" in response.json()["error"]["message"]


async def test_person_without_tenant(client: AppClient, app_sessions: Sessions) -> None:
    person = await create_person(app_sessions, name="Sozinha")
    step = client.post("/auth/login", {"email": person.email, "password": PASSWORD}).json()
    response = client.post(
        "/auth/totp", {"mfa_token": step["mfa_token"], "code": client.totp(person)}
    )
    assert response.status_code == 403
    assert _code(response) == "NO_TENANT"


async def test_two_tenants_require_choice(
    client: AppClient, app_sessions: Sessions, ops_sessions: Sessions, team: Team
) -> None:
    other = await create_tenant(ops_sessions, "Outra Imobiliária")
    await add_member(app_sessions, other, team.corretor, MemberRole.GESTOR)
    step = client.post("/auth/login", {"email": team.corretor.email, "password": PASSWORD}).json()
    choice = client.post(
        "/auth/totp", {"mfa_token": step["mfa_token"], "code": client.totp(team.corretor)}
    ).json()
    assert choice["tenant_choice_required"] is True
    assert {t["id"] for t in choice["tenants"]} == {str(other), str(team.tenant_id)}
    stranger = await create_tenant(ops_sessions, "Sem vínculo")
    refused = client.post(
        "/auth/escolher", {"choice_token": choice["choice_token"], "tenant_id": str(stranger)}
    )
    assert refused.status_code == 403
    chosen = client.post(
        "/auth/escolher", {"choice_token": choice["choice_token"], "tenant_id": str(other)}
    ).json()
    assert chosen["session"]["role"] == "gestor"
    assert chosen["session"]["tenant"]["id"] == str(other)


async def test_refresh_rotates_and_reuse_revokes_family(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    first = client.login(team.corretor)
    rotated = client.post("/auth/refresh", {"refresh_token": first["refresh_token"]})
    assert rotated.status_code == 200
    second = rotated.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert client.get("/auth/me", token=second["access_token"]).status_code == 200

    reused = client.post("/auth/refresh", {"refresh_token": first["refresh_token"]})
    assert reused.status_code == 401
    assert _code(reused) == "REFRESH_REUSED"
    # A família inteira caiu: nem o refresh novo nem o access atual valem mais.
    after = client.post("/auth/refresh", {"refresh_token": second["refresh_token"]})
    assert _code(after) == "SESSION_REVOKED"
    me = client.get("/auth/me", token=second["access_token"])
    assert me.status_code == 401
    assert _code(me) == "SESSION_REVOKED"
    async with tenant_session(app_sessions, team.tenant_id) as session:
        active = await session.scalar(
            select(func.count()).select_from(AppSession).where(AppSession.revoked_at.is_(None))
        )
        stored = list(await session.scalars(select(AppSession.secret_hash)))
    assert active == 0
    assert all(first["refresh_token"].split(".")[1] not in h for h in stored)  # só o hash


async def test_access_token_expires_after_fifteen_minutes(client: AppClient, team: Team) -> None:
    body = client.login(team.corretor)
    client.clock.advance(minutes=15, seconds=1)
    response = client.get("/auth/me")
    assert response.status_code == 401
    assert _code(response) == "UNAUTHENTICATED"
    renewed = client.post("/auth/refresh", {"refresh_token": body["refresh_token"]})
    assert renewed.status_code == 200


async def test_refresh_expires_after_thirty_days(client: AppClient, team: Team) -> None:
    body = client.login(team.corretor)
    client.clock.advance(days=30, seconds=1)
    response = client.post("/auth/refresh", {"refresh_token": body["refresh_token"]})
    assert _code(response) == "REFRESH_INVALID"


async def test_garbage_tokens(client: AppClient) -> None:
    assert _code(client.get("/auth/me")) == "UNAUTHENTICATED"
    assert _code(client.get("/auth/me", token="a.b.c")) == "UNAUTHENTICATED"
    bad = client.post("/auth/refresh", {"refresh_token": "lixo"})
    assert _code(bad) == "REFRESH_INVALID"


async def test_logout_revokes_immediately(client: AppClient, team: Team) -> None:
    body = client.login(team.corretor)
    assert client.post("/auth/logout").status_code == 204
    assert _code(client.get("/auth/me")) == "SESSION_REVOKED"
    again = client.post("/auth/refresh", {"refresh_token": body["refresh_token"]})
    assert again.status_code == 401


async def test_manager_revokes_broker_sessions(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    broker = client.login(team.corretor)
    manager = client.login(team.gestor)
    revoked = client.post(
        f"/equipe/{team.corretor.user_id}/sessoes/revogar", token=manager["access_token"]
    )
    assert revoked.status_code == 204
    me = client.get("/auth/me", token=broker["access_token"])
    assert _code(me) == "SESSION_REVOKED"
    assert client.get("/auth/me", token=manager["access_token"]).status_code == 200
    async with tenant_session(app_sessions, team.tenant_id) as session:
        events = list(await session.scalars(select(AuditLog.event_type)))
    assert "app_sessions_revoked" in events
    assert "app_login" in events


async def test_removed_member_loses_access(client: AppClient, team: Team) -> None:
    broker = client.login(team.outro)
    manager = client.login(team.gestor)
    removed = client.delete(f"/equipe/{team.outro.user_id}", token=manager["access_token"])
    assert removed.status_code == 204
    assert client.get("/auth/me", token=broker["access_token"]).status_code == 401
    refresh = client.post("/auth/refresh", {"refresh_token": broker["refresh_token"]})
    assert refresh.status_code == 401


async def test_validation_error_uses_envelope(client: AppClient) -> None:
    response = client.post("/auth/login", {"email": "x"})
    assert response.status_code == 422
    assert _code(response) == "VALIDATION_ERROR"


async def test_unknown_route_uses_envelope_and_panel_keeps_its_page(client: AppClient) -> None:
    response = client.get("/nao-existe")
    assert response.status_code == 404
    assert _code(response) == "NOT_FOUND"
    panel = client.http.get("/painel/nao-existe", follow_redirects=False)
    assert "error" not in panel.text[:50]
