"""Passagens e conversa no app móvel (D098): papéis, assumir concorrente, envio idempotente por
`client_id`, janela de 24 h, PARAR, estados do tenant, modelos e fichas por template Jinja."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from httpx2 import Response
from sqlalchemy import func, select, update

from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import AuditLog, Conversation, Message, Tenant, WhatsAppAccount
from app.models.enums import TenantStatus
from app.workers.channel import seal_token
from tests.integration.app_client import (
    KEYRING,
    AppClient,
    Sessions,
    Team,
    app_client,
    create_chat,
    create_team,
    seed_catalog,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


def _code(response: Response) -> str:
    return str(response.json()["error"]["code"])


async def _set_tenant(ops: Sessions, tenant_id: uuid.UUID, **values: object) -> None:
    async with ops() as session, session.begin():
        await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(**values))


async def _messages(app: Sessions, tenant_id: uuid.UUID, conversation_id: uuid.UUID) -> int:
    async with tenant_session(app, tenant_id) as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(Message)
                .where(Message.conversation_id == conversation_id)
            )
            or 0
        )


async def _audit(app: Sessions, tenant_id: uuid.UUID) -> list[str]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(select(AuditLog.event_type)))


def _send(client: AppClient, conversation_id: uuid.UUID, text: str = "Oi! Já te ajudo.",
          client_id: uuid.UUID | None = None, token: str | None = None) -> Response:  # fmt: skip
    body = {"text": text, "client_id": str(client_id or uuid.uuid4())}
    return client.post(f"/conversas/{conversation_id}/mensagens", body, token=token)


# --- Passagens ------------------------------------------------------------------------------


async def test_broker_sees_open_and_own_manager_sees_all(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    first = await create_chat(app_sessions, team.tenant_id)
    second = await create_chat(app_sessions, team.tenant_id)
    other = client.login(team.outro)
    assert client.post(f"/passagens/{second.handoff_id}/assumir", token=other["access_token"])
    client.login(team.corretor)
    listed = client.get("/passagens").json()
    ids = {item["id"] for item in listed["items"]}
    assert ids == {str(first.handoff_id)}  # a da colega não aparece
    assert listed["counts"]["abertas"] == 1
    hidden = client.get(f"/conversas/{second.conversation_id}")
    assert hidden.status_code == 403
    client.login(team.gestor)
    manager = client.get("/passagens").json()
    assert {item["id"] for item in manager["items"]} == {
        str(first.handoff_id),
        str(second.handoff_id),
    }
    assumed = next(i for i in manager["items"] if i["id"] == str(second.handoff_id))
    assert assumed["assumed_by"]["name"] == team.outro.name
    assert manager["items"][0]["simulated"] is True


async def test_assume_mutes_assistant_and_audits(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await _set_tenant(ops_sessions, team.tenant_id, human_takeover_minutes=30)
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.corretor)
    response = client.post(f"/passagens/{chat.handoff_id}/assumir")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "assumed"
    assert body["assumed_by_me"] is True
    async with tenant_session(app_sessions, team.tenant_id) as session:
        conversation = await session.get(Conversation, chat.conversation_id)
    assert conversation is not None and conversation.muted_until is not None
    expected = datetime.now(UTC) + timedelta(minutes=30)
    assert abs((conversation.muted_until - expected).total_seconds()) < 120
    assert "handoff_assumed" in await _audit(app_sessions, team.tenant_id)


async def test_concurrent_assume_only_one_wins(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    a = client.login(team.corretor)["access_token"]
    b = client.login(team.outro)["access_token"]
    url = f"/passagens/{chat.handoff_id}/assumir"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda token: client.post(url, token=token), [a, b]))
    statuses = sorted(r.status_code for r in results)
    assert statuses == [200, 409]
    loser = next(r for r in results if r.status_code == 409)
    assert _code(loser) == "HANDOFF_ALREADY_ASSUMED"


async def test_second_assume_names_who_has_it(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.outro)
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    manager = client.login(team.gestor)["access_token"]
    late = client.post(f"/passagens/{chat.handoff_id}/assumir", token=manager)
    assert late.status_code == 409
    assert team.outro.name in late.json()["error"]["message"]


async def test_reassign_is_for_manager_only(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.corretor)
    refused = client.post(
        f"/passagens/{chat.handoff_id}/reatribuir", {"user_id": str(team.outro.user_id)}
    )
    assert refused.status_code == 403
    client.login(team.gestor)
    done = client.post(
        f"/passagens/{chat.handoff_id}/reatribuir", {"user_id": str(team.outro.user_id)}
    )
    assert done.status_code == 200, done.text
    assert done.json()["assumed_by"]["id"] == str(team.outro.user_id)
    stranger = client.post(
        f"/passagens/{chat.handoff_id}/reatribuir", {"user_id": str(uuid.uuid4())}
    )
    assert _code(stranger) == "VALIDATION_ERROR"


async def test_outcome_rules(client: AppClient, team: Team, app_sessions: Sessions) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.corretor)
    early = client.post(f"/passagens/{chat.handoff_id}/desfecho", {"outcome": "won"})
    assert _code(early) == "HANDOFF_NOT_ASSUMED"
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    other = client.login(team.outro)["access_token"]
    not_mine = client.post(
        f"/passagens/{chat.handoff_id}/desfecho", {"outcome": "won"}, token=other
    )
    assert not_mine.status_code == 403
    client.login(team.corretor)
    done = client.post(
        f"/passagens/{chat.handoff_id}/desfecho", {"outcome": "won", "notes": "Fechou 3 noites"}
    )
    assert done.status_code == 200, done.text
    assert done.json()["outcome"] == "won"
    assert done.json()["notes"] == "Fechou 3 noites"
    again = client.post(f"/passagens/{chat.handoff_id}/desfecho", {"outcome": "lost"})
    assert again.status_code == 409


async def test_pagination_cursor(client: AppClient, team: Team, app_sessions: Sessions) -> None:
    for _ in range(3):
        await create_chat(app_sessions, team.tenant_id)
    client.login(team.gestor)
    page = client.get("/passagens", params={"filtro": "todas"}).json()
    assert len(page["items"]) == 3
    assert page["counts"]["todas"] == 3
    bad = client.get("/passagens", params={"cursor": "lixo"})
    assert _code(bad) == "VALIDATION_ERROR"


# --- Conversa e envio -----------------------------------------------------------------------


async def test_send_is_idempotent_by_client_id(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.corretor)
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    before = await _messages(app_sessions, team.tenant_id, chat.conversation_id)
    client_id = uuid.uuid4()
    first = _send(client, chat.conversation_id, client_id=client_id)
    second = _send(client, chat.conversation_id, client_id=client_id)
    assert first.status_code == second.status_code == 200, first.text
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["sender_type"] == "agent"
    assert first.json()["sender_name"] == team.corretor.name
    assert first.json()["delivery_status"] == "simulated"
    assert await _messages(app_sessions, team.tenant_id, chat.conversation_id) == before + 1
    assert "app_message_sent" in await _audit(app_sessions, team.tenant_id)
    other = await create_chat(app_sessions, team.tenant_id)
    client.post(f"/passagens/{other.handoff_id}/assumir")
    crossed = _send(client, other.conversation_id, client_id=client_id)
    assert crossed.status_code == 409
    history = client.get(f"/conversas/{chat.conversation_id}/mensagens").json()
    assert [m["sender_type"] for m in history["items"]] == ["lead", "agent"]
    assert history["has_more"] is False


async def test_send_requires_assuming_first(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.gestor)
    response = _send(client, chat.conversation_id)
    assert _code(response) == "HANDOFF_NOT_ASSUMED"
    detail = client.get(f"/conversas/{chat.conversation_id}").json()
    assert detail["can_reply"] is False
    assert detail["reply_block_reason"]


async def test_window_closed_blocks_text_but_template_goes(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    old = datetime.now(UTC) - timedelta(hours=24, minutes=1)
    chat = await create_chat(app_sessions, team.tenant_id, last_inbound=old)
    client.login(team.corretor)
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    detail = client.get(f"/conversas/{chat.conversation_id}").json()
    assert detail["whatsapp_window"]["can_send_freeform"] is False
    text = _send(client, chat.conversation_id)
    assert text.status_code == 422
    assert _code(text) == "WHATSAPP_WINDOW_EXPIRED"
    templates = client.get(f"/conversas/{chat.conversation_id}/templates").json()
    assert {t["name"] for t in templates} == {"retomada_atendimento", "retomada_visita"}
    sent = client.post(
        f"/conversas/{chat.conversation_id}/mensagens", {"template": "retomada_atendimento"}
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["kind"] == "template"
    unknown = client.post(f"/conversas/{chat.conversation_id}/mensagens", {"template": "x"})
    assert _code(unknown) == "VALIDATION_ERROR"


async def test_window_still_open_at_23h59(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    recent = datetime.now(UTC) - timedelta(hours=23, minutes=59)
    chat = await create_chat(app_sessions, team.tenant_id, last_inbound=recent)
    client.login(team.corretor)
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    assert _send(client, chat.conversation_id).status_code == 200


async def test_template_to_real_number_uses_gateway(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    async with tenant_session(app_sessions, team.tenant_id) as session:
        session.add(WhatsAppAccount(
            tenant_id=team.tenant_id, phone_number_id=uuid.uuid4().hex,
            display_phone="+551130000000",
            access_token_enc=seal_token(KEYRING, team.tenant_id, "token"),
        ))  # fmt: skip
    chat = await create_chat(app_sessions, team.tenant_id, phone="+5511977770001")
    client.login(team.corretor)
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    sent = client.post(
        f"/conversas/{chat.conversation_id}/mensagens", {"template": "retomada_atendimento"}
    )
    assert sent.status_code == 200, sent.text
    assert [m.template for m in client.gateway.templates] == ["retomada_atendimento"]
    assert client.gateway.templates[0].params == ("Imobiliária do App",)


async def test_opted_out_contact_cannot_receive(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id, opted_out=datetime.now(UTC))
    client.login(team.corretor)
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    response = _send(client, chat.conversation_id)
    assert response.status_code == 409
    assert "PARAR" in response.json()["error"]["message"]
    template = client.post(
        f"/conversas/{chat.conversation_id}/mensagens", {"template": "retomada_atendimento"}
    )
    assert template.status_code == 409
    assert client.get(f"/conversas/{chat.conversation_id}").json()["opted_out"] is True


async def test_text_limits(client: AppClient, team: Team, app_sessions: Sessions) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.corretor)
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    assert _code(_send(client, chat.conversation_id, text="x" * 4097)) == "VALIDATION_ERROR"
    assert _code(_send(client, chat.conversation_id, text="   ")) == "VALIDATION_ERROR"
    no_id = client.post(f"/conversas/{chat.conversation_id}/mensagens", {"text": "oi"})
    assert _code(no_id) == "VALIDATION_ERROR"
    assert _send(client, chat.conversation_id, text="x" * 4096).status_code == 200


async def test_return_to_assistant(client: AppClient, team: Team, app_sessions: Sessions) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.corretor)
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    assert client.get(f"/conversas/{chat.conversation_id}").json()["muted_until"]
    back = client.post(f"/conversas/{chat.conversation_id}/devolver-ia")
    assert back.status_code == 200, back.text
    assert back.json()["muted_until"] is None


async def test_property_card_comes_from_template(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await seed_catalog(ops_sessions, app_sessions, team.tenant_id)
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.corretor)
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    card = client.post(f"/conversas/{chat.conversation_id}/fichas", {"property_code": "casa01"})
    assert card.status_code == 200, card.text
    text = card.json()["text"]
    assert "CASA01" in text
    assert "confirmação" in text.lower()
    missing = client.post(f"/conversas/{chat.conversation_id}/fichas", {"property_code": "NADA"})
    assert missing.status_code == 404
    assert "app_property_card_sent" in await _audit(app_sessions, team.tenant_id)


# --- Estados do tenant ----------------------------------------------------------------------


@pytest.mark.parametrize("status", [TenantStatus.ONBOARDING, TenantStatus.SHADOW])
async def test_tenant_not_active_cannot_send(
    client: AppClient, app_sessions: Sessions, ops_sessions: Sessions, status: TenantStatus
) -> None:
    team = await create_team(ops_sessions, app_sessions, status=status)
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.corretor)
    assert client.post(f"/passagens/{chat.handoff_id}/assumir").status_code == 200
    response = _send(client, chat.conversation_id)
    assert response.status_code == 409
    assert _code(response) == "TENANT_NOT_ACTIVE"
    assert client.get(f"/conversas/{chat.conversation_id}").json()["can_reply"] is False


@pytest.mark.parametrize("status", [TenantStatus.SUSPENDED, TenantStatus.ARCHIVED])
async def test_out_of_service_is_read_only(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions,
    status: TenantStatus,
) -> None:  # fmt: skip
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.gestor)
    await _set_tenant(ops_sessions, team.tenant_id, status=status)
    assert client.get("/passagens").status_code == 200
    me = client.get("/auth/me").json()
    assert me["tenant"]["read_only"] is True
    writes = [
        client.post(f"/passagens/{chat.handoff_id}/assumir"),
        _send(client, chat.conversation_id),
        client.put("/me/plantao", {"status": "pausa"}),
        client.post("/assistente/pausa", {"paused": True}),
    ]
    for response in writes:
        assert response.status_code == 403, response.text
        assert _code(response) == "TENANT_OUT_OF_SERVICE"
    assert client.post("/auth/logout").status_code == 204  # sair continua possível
