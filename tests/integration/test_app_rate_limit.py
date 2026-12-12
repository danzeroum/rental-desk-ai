"""Limite de ritmo da API do app (pse-suite S-02, OWASP API4).

Balde por sessão depois da autenticação: rajada de `APP_API_RATE_BURST` e recarga de
`APP_API_RATE_PER_MINUTE`. Os testes usam o relógio do app (parado até `advance`)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis

from app.api.app.rate_limit import AppRateLimit, app_rate_limit
from tests.conftest import make_settings
from tests.integration.app_client import AppClient, Sessions, Team, app_client, create_team

pytestmark = pytest.mark.integration
BURST = 3


@pytest.fixture
def client() -> Iterator[AppClient]:
    with app_client(make_settings(app_api_rate_burst=BURST, app_api_rate_per_minute=60)) as c:
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


def test_burst_then_429_with_retry_after_and_contract_envelope(
    client: AppClient, team: Team
) -> None:
    client.login(team.gestor)
    assert [client.get("/passagens").status_code for _ in range(BURST)] == [200] * BURST
    blocked = client.get("/passagens")
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert blocked.headers["Retry-After"] == "1"
    assert "Aguarde" in blocked.json()["error"]["message"]


def test_bucket_refills_with_time(client: AppClient, team: Team) -> None:
    client.login(team.gestor)
    for _ in range(BURST):
        client.get("/passagens")
    assert client.get("/passagens").status_code == 429
    client.clock.advance(seconds=1)  # 60/min = 1 ficha por segundo
    assert client.get("/passagens").status_code == 200
    assert client.get("/passagens").status_code == 429


def test_bucket_is_per_session_not_shared_by_the_team(client: AppClient, team: Team) -> None:
    client.login(team.gestor)
    for _ in range(BURST + 1):
        client.get("/passagens")
    assert client.get("/passagens").status_code == 429
    client.login(team.corretor)  # outra família de sessão: balde próprio
    assert client.get("/passagens").status_code == 200


def test_unauthenticated_request_is_401_not_counted(client: AppClient, team: Team) -> None:
    for _ in range(BURST + 2):
        assert client.get("/passagens", token="").status_code == 401
    client.login(team.gestor)
    assert client.get("/passagens").status_code == 200


def test_zero_per_minute_disables_the_limit() -> None:
    assert app_rate_limit(Redis(), make_settings(app_api_rate_per_minute=0)) is None
    limit = app_rate_limit(Redis(), make_settings(app_api_rate_per_minute=120))
    assert isinstance(limit, AppRateLimit)


def test_invalid_bucket_is_refused() -> None:
    with pytest.raises(ValueError, match="positivos"):
        AppRateLimit(Redis(), burst=0, per_minute=10)


async def test_redis_down_lets_the_request_through() -> None:
    """Contenção, não autorização: Redis fora do ar não derruba a API do app."""
    broken = Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.2)
    limit = AppRateLimit(broken, burst=1, per_minute=1)
    verdict = await limit.check(uuid.uuid4(), datetime.now(UTC))
    assert verdict.allowed
    await broken.aclose()
