"""`make check-piloto`, camada do app móvel com banco, Redis e API reais (D099): 0024 com FORCE
RLS pelo papel da aplicação, pub/sub de ida e volta e `/auth/me` em 401 no envelope."""

from __future__ import annotations

from collections.abc import Iterator

import httpx2
import pytest

from app.core.config import Settings
from app.core.db import create_engine
from app.core.redis import create_redis
from app.piloto_app import check_app_layer, check_app_route, check_app_tables, check_pubsub
from app.piloto_base import Level
from tests.conftest import make_settings
from tests.integration.app_client import AppClient, app_client

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


async def test_app_tables_have_forced_rls(settings: Settings) -> None:
    engine = create_engine(settings)
    try:
        checks = await check_app_tables(engine)
    finally:
        await engine.dispose()
    assert {c.name: c.level for c in checks} == {
        "migração 0024": Level.OK, "RLS do app": Level.OK,
    }  # fmt: skip


async def test_pubsub_round_trip(settings: Settings) -> None:
    redis = create_redis(settings)
    try:
        check = await check_pubsub(redis)
    finally:
        await redis.aclose()
    assert check.level is Level.OK, check.detail


async def test_route_against_the_real_api(client: AppClient) -> None:
    def forward(request: httpx2.Request) -> httpx2.Response:
        response = client.http.get(request.url.path)
        return httpx2.Response(response.status_code, content=response.content,
                               headers=dict(response.headers))  # fmt: skip

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(forward))
    check = await check_app_route("http://app:8000", http)
    assert check.level is Level.OK, check.detail


async def test_whole_layer_reports_without_values() -> None:
    settings = make_settings()
    env = {"APP_JWT_SECRET": "segredo-que-nao-sai-" + "x" * 20, "APP_JWT_ISSUER": "i",
           "PUSH_PROVIDER": "fake"}  # fmt: skip
    checks = await check_app_layer(settings, env, app_url="http://127.0.0.1:9")
    levels = {c.name: c.level for c in checks}
    assert levels["variáveis do app"] is Level.OK
    assert levels["push"] is Level.WARN
    assert levels["migração 0024"] is Level.OK
    assert levels["Redis pub/sub"] is Level.OK
    assert levels["API do app"] is Level.FAIL  # porta 9: ninguém responde
    assert all(env["APP_JWT_SECRET"] not in c.detail for c in checks)
