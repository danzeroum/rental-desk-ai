"""Bateria do piloto, pilar 5: resiliência.

- **Canal fora do ar** (5xx, timeout, recusa definitiva da Meta):
  - a resposta do corretor nunca vira 500;
  - a mensagem fica registrada como não entregue, com motivo sem dado pessoal;
  - repetir o mesmo `client_id` não duplica.
- **Entradas hostis** no app (texto enorme, byte nulo, JSON torto, tipos errados, injeção na
  busca): sempre 4xx no envelope, nunca 500.
- **Escada de migrações:** da `head` até a 0022 e de volta, com dados. No fim, toda tabela com
  `tenant_id` tem RLS **forçado** e política, e nenhum papel da aplicação tem `BYPASSRLS`.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.adapters.whatsapp import GatewayError
from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import Message, Property
from app.models.enums import Direction
from tests.conftest import TEST_DATABASE_MIGRATION_URL, TEST_DATABASE_OPS_URL
from tests.factories import create_tenant, create_user, seed_tenant_data
from tests.integration.app_client import (
    API,
    AppClient,
    Sessions,
    Team,
    app_client,
    create_chat,
    create_team,
)
from tests.integration.test_chat_midia_e_endereco import _whatsapp

pytestmark = pytest.mark.integration
REAL_PHONE = "+5511955554444"


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


@pytest.fixture
def alembic_config(monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("DATABASE_MIGRATION_URL", TEST_DATABASE_MIGRATION_URL)
    return Config("alembic.ini")


@pytest.mark.parametrize(
    "error",
    [
        GatewayError("Meta respondeu 503", retryable=True, status=503),
        GatewayError("falha de rede no envio: ReadTimeout", retryable=True),
        GatewayError("Meta respondeu 400: número inválido", retryable=False, status=400),
    ],
    ids=["5xx", "timeout", "recusa"],
)
async def test_channel_outage_never_breaks_the_reply(
    client: AppClient, team: Team, app_sessions: Sessions, error: GatewayError
) -> None:
    await _whatsapp(app_sessions, team.tenant_id)
    chat = await create_chat(
        app_sessions, team.tenant_id, phone=REAL_PHONE, last_inbound=datetime.now(UTC)
    )
    client.login(team.corretor)
    assert client.post(f"/passagens/{chat.handoff_id}/assumir").status_code == 200
    client.gateway.fail_with = error
    client_id = str(uuid.uuid4())
    body = {"text": "Olá, tudo certo?", "client_id": client_id}
    first = client.post(f"/conversas/{chat.conversation_id}/mensagens", body)
    again = client.post(f"/conversas/{chat.conversation_id}/mensagens", body)
    for response in (first, again):
        assert response.status_code < 500, response.text
    async with tenant_session(app_sessions, team.tenant_id) as session:
        sent = list(await session.scalars(
            select(Message).where(Message.conversation_id == chat.conversation_id,
                                  Message.direction == Direction.OUTBOUND)
        ))  # fmt: skip
    assert len(sent) == 1  # o mesmo client_id não duplica nem na falha
    assert sent[0].delivery_status == "failed"
    assert sent[0].delivery_error and REAL_PHONE.lstrip("+") not in sent[0].delivery_error


async def test_hostile_inputs_get_4xx_never_500(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.corretor)
    assert client.post(f"/passagens/{chat.handoff_id}/assumir").status_code == 200
    url = f"{API}/conversas/{chat.conversation_id}/mensagens"
    headers = client._headers(None)
    hostile: list[dict[str, Any]] = [
        {"json": {"text": "x" * 100_000, "client_id": str(uuid.uuid4())}},
        {"json": {"text": "nulo\x00aqui", "client_id": str(uuid.uuid4())}},
        {"json": {"text": "oi", "client_id": "não-é-uuid"}},
        {"json": {"text": 123, "client_id": str(uuid.uuid4())}},
        {"json": ["lista", "no", "lugar", "do", "objeto"]},
        {"json": {"text": "", "client_id": str(uuid.uuid4())}},
        {"content": b"{texto quebrado", "headers": {"content-type": "application/json"}},
        {"content": b"\xff\xfe\x00", "headers": {"content-type": "application/json"}},
    ]
    for case in hostile:
        extra = case.pop("headers", {})
        response = client.http.post(url, headers={**headers, **extra}, **case)
        assert 400 <= response.status_code < 500, (case, response.status_code, response.text)
        assert "error" in response.json(), response.text
    for query in ("' OR 1=1 --", "%' UNION SELECT * FROM app_user --", "\x00", "😀" * 300):
        found = client.get("/imoveis", params={"q": query})
        assert found.status_code < 500, (query, found.status_code)
    for bad in ("/conversas/não-uuid/mensagens", "/passagens/1%3BDROP%20TABLE/assumir"):
        assert client.get(bad).status_code < 500
        assert client.post(bad, {}).status_code < 500


def _tenant_tables_without_forced_rls(ops: psycopg.Connection[Any]) -> list[str]:
    rows = ops.execute(
        "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
        "  (SELECT count(*) FROM pg_policies p WHERE p.tablename = c.relname) "
        "FROM pg_class c JOIN information_schema.columns col "
        "  ON col.table_name = c.relname AND col.column_name = 'tenant_id' "
        "  AND col.table_schema = 'public' "
        "WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace"
    ).fetchall()
    return [name for name, rls, forced, policies in rows if not (rls and forced and policies)]


async def test_migration_ladder_down_to_0022_and_back_keeps_force_rls(
    alembic_config: Config, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await create_tenant(ops_sessions, "Escada de migrações")
    await seed_tenant_data(app_sessions, tenant_id, await create_user(app_sessions))
    before = await _properties(app_sessions, tenant_id)
    assert before > 0
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        assert _tenant_tables_without_forced_rls(ops) == []
    for step in ("0024", "0023", "0022"):
        command.downgrade(alembic_config, step)
        with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
            assert _tenant_tables_without_forced_rls(ops) == [], step
    command.upgrade(alembic_config, "head")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        assert _tenant_tables_without_forced_rls(ops) == []
        bypass = ops.execute(
            "SELECT rolname FROM pg_roles WHERE rolbypassrls AND rolname LIKE 'rentaldesk%'"
        ).fetchall()
    # Só o papel de operação (tarefas globais, fora do caminho de requisição; init-roles.sh)
    # ignora RLS; o da requisição e o dono das tabelas nunca.
    assert bypass == [("rentaldesk_ops",)]
    assert await _properties(app_sessions, tenant_id) == before  # os dados sobreviveram


async def _properties(app: Sessions, tenant_id: uuid.UUID) -> int:
    async with tenant_session(app, tenant_id) as session:
        return int(await session.scalar(select(func.count()).select_from(Property)) or 0)
