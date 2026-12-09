# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Canal Telegram ponta a ponta (D061): painel de canais → webhook com segredo → mesmo worker,
catálogo e guardas → resposta pela Bot API; idempotência, piloto, isolamento entre duas
imobiliárias com bots distintos e falha de entrega registrada."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.adapters.telegram import BotInfo, FakeTelegramGateway
from app.adapters.whatsapp import GatewayError
from app.adapters.whatsapp_webhook import InboundMessage
from app.adapters.whatsapp_webhook import WebhookBatch as Batch
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.demo import seed_demo, seed_listing_demo
from app.domain import render
from app.models import Contact, Conversation, Handoff, Message, TenantChannel
from app.models.enums import MessageKind
from app.workers.ingest import ingest_batch
from app.workers.queue import WorkQueue
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_live_simulator import Worker, _enter, _operator
from tests.integration.test_pipeline import (  # noqa: F401 - fixtures
    GUEST,
    Sessions,
    keyring,
    redis,
    setup_tenant,
)

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
TOKEN_A = "111111111:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
TOKEN_B = "222222222:BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
HEADER = "X-Telegram-Bot-Api-Secret-Token"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


@pytest.fixture
def bots(panel: PanelClient) -> FakeTelegramGateway:
    fake = FakeTelegramGateway(bots={
        TOKEN_A: BotInfo(7001, "rita_teste_bot"), TOKEN_B: BotInfo(7002, "rodrigues_teste_bot"),
    })  # fmt: skip
    panel.app.state.telegram = fake
    return fake


def update(chat_id: int, message_id: int, text: str) -> dict[str, Any]:
    return {"update_id": message_id, "message": {
        "message_id": message_id, "date": 1_764_860_000, "text": text,
        "chat": {"id": chat_id, "type": "private"},
        "from": {"id": chat_id, "is_bot": False, "first_name": "Cliente"},
    }}  # fmt: skip


async def _connect(
    panel: PanelClient, app: Sessions, tenant_id: uuid.UUID, token: str, allowed: str = ""
) -> tuple[uuid.UUID, str]:
    """Pelo painel, como o gestor faria; devolve (id do canal, segredo registrado)."""
    _enter(panel, await _operator(app), tenant_id)
    # D074: um POST só ("Conectar e testar") salva, testa, registra o webhook e liga.
    done = panel.post(
        "/painel/canais/telegram/conectar", {"token": token, "allowed_chat_ids": allowed}
    )
    assert done.status_code == 303, done.text
    assert done.headers["location"] == "/painel/canais?ok=conectado"
    connected = panel.get(done.headers["location"])
    assert (
        "Telegram conectado." in connected.text
        and '<span class="selo ok">Ativo</span>' in connected.text
    )
    fake: FakeTelegramGateway = panel.app.state.telegram
    url, secret = fake.webhooks[token]
    assert f"https://t.me/{fake.bots[token].username}" in connected.text
    assert token not in connected.text  # o token nunca volta para a tela
    match = re.search(r"/webhooks/telegram/([0-9a-f-]{36})$", url)
    assert match and url.startswith("https://")
    return uuid.UUID(match.group(1)), secret


def post(panel: PanelClient, channel: uuid.UUID, secret: str, body: dict[str, Any]) -> Any:
    return panel.http.post(f"/webhooks/telegram/{channel}", json=body, headers={HEADER: secret})


def new_chat() -> int:
    """Cada teste com chats próprios: as demos são reaproveitadas entre testes."""
    return 900_000_000 + uuid.uuid4().int % 99_999_999


async def _messages(app: Sessions, tenant_id: uuid.UUID, chat: int, *where: Any) -> list[Message]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(
            select(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .join(Contact, Contact.id == Conversation.contact_id)
            .where(Contact.external_user_id == str(chat), *where)
            .order_by(Message.created_at)
        )
        return list(rows)


async def _handoffs(app: Sessions, tenant_id: uuid.UUID, chat: int) -> list[Handoff]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(
            select(Handoff)
            .join(Conversation, Conversation.id == Handoff.conversation_id)
            .join(Contact, Contact.id == Conversation.contact_id)
            .where(Contact.external_user_id == str(chat))
        )
        return list(rows)


async def test_panel_webhook_worker_and_reply_through_the_bot(
    panel: PanelClient, bots: FakeTelegramGateway, app_sessions: Sessions,
    ops_sessions: Sessions, redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    page = panel
    _enter(page, await _operator(app_sessions), demo.tenant_id)
    first = page.get("/painel/canais").text
    assert "Canais de atendimento" in first and "Nenhum número conectado" in first
    assert "Chat no site" in first and "Sites autorizados" in first
    bad = page.post("/painel/canais/telegram", {"enabled": "on", "token": "abc"})
    assert bad.status_code == 400 and "não parece de um bot" in bad.text
    channel, secret = await _connect(panel, app_sessions, demo.tenant_id, TOKEN_A)
    assert '<span class="selo ok">Ativo</span>' in panel.get("/painel/canais").text

    worker = Worker(app_sessions, redis, keyring, telegram=bots)
    chat = new_chat()
    hello = update(chat, 1, "/start")
    assert post(panel, channel, secret, hello).json() == {"status": "ok"}
    assert post(panel, channel, secret, hello).json() == {"status": "ok"}  # reenvio
    assert len(await _messages(app_sessions, demo.tenant_id, chat)) == 1
    await worker.drain()
    replies = bots.texts_to(chat)
    assert len(replies) == 1 and "/privacidade/" in replies[0]  # aviso LGPD no 1º contato
    assert replies[0].endswith(render.START_WELCOME)  # /start: boas-vindas sem IA

    visit = update(chat, 2, "Quero agendar uma visita no LT02 amanhã às 10h")
    post(panel, channel, secret, visit)
    await worker.drain()
    answer = bots.texts_to(chat)[-1]
    assert answer.startswith("*Casa Indaiá Família* (LT02)") and render.LEGAL_NOTICE in answer
    handoffs = await _handoffs(app_sessions, demo.tenant_id, chat)
    assert len(handoffs) == 1 and handoffs[0].summary["casa_escolhida"] == "LT02"
    async with tenant_session(app_sessions, demo.tenant_id) as session:
        contact = await session.scalar(select(Contact).where(Contact.external_user_id == str(chat)))
        row = await session.scalar(select(TenantChannel).where(TenantChannel.id == channel))
    assert contact is not None and contact.channel == "telegram" and contact.phone_e164 is None
    outbound = await _messages(app_sessions, demo.tenant_id, chat, Message.direction == "out")
    assert {m.delivery_status for m in outbound} == {"sent"} and len(outbound) == 2
    assert row is not None and row.last_inbound_at and row.last_outbound_at
    assert row.credentials_enc is not None and TOKEN_A.encode() not in row.credentials_enc
    handoffs_page = panel.get("/painel/passagens").text
    assert f"Telegram {chat}" in handoffs_page


async def test_secret_route_pilot_and_disabled_channel(
    panel: PanelClient, bots: FakeTelegramGateway, app_sessions: Sessions,
    ops_sessions: Sessions, redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    pilot, outsider_chat = new_chat(), new_chat()
    channel, secret = await _connect(
        panel, app_sessions, demo.tenant_id, TOKEN_A, allowed=f"{pilot}"
    )
    assert post(panel, channel, "errado", update(pilot, 1, "Oi")).status_code == 401
    assert post(panel, uuid.uuid4(), secret, update(pilot, 1, "Oi")).status_code == 404
    bad_json = panel.http.post(
        f"/webhooks/telegram/{channel}", content=b"{", headers={HEADER: secret}
    )
    assert bad_json.status_code == 400
    group = update(outsider_chat, 2, "Oi")
    group["message"]["chat"]["type"] = "group"
    assert post(panel, channel, secret, group).json() == {"status": "ignored"}
    outsider = post(panel, channel, secret, update(outsider_chat, 3, "Oi"))  # fora do piloto
    assert outsider.json() == {"status": "ignored"}
    assert await _messages(app_sessions, demo.tenant_id, outsider_chat) == []

    panel.post("/painel/canais/telegram", {"allowed_chat_ids": str(pilot)})  # sem "enabled"
    assert '<span class="selo sem-ponto">Desligado</span>' in panel.get("/painel/canais").text
    off = post(panel, channel, secret, update(pilot, 4, "Oi"))
    assert off.json() == {"status": "ignored"}
    assert await _messages(app_sessions, demo.tenant_id, pilot) == []


async def test_two_agencies_two_bots_stay_isolated(
    panel: PanelClient, bots: FakeTelegramGateway, app_sessions: Sessions,
    ops_sessions: Sessions, redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    rita = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    other = await seed_demo(ops_sessions, app_sessions, keyring, now=NOW)
    channel_a, secret_a = await _connect(panel, app_sessions, rita.tenant_id, TOKEN_A)
    channel_b, secret_b = await _connect(panel, app_sessions, other.tenant_id, TOKEN_B)
    chat = new_chat()
    assert post(panel, channel_b, secret_a, update(chat, 1, "Oi")).status_code == 401

    worker = Worker(app_sessions, redis, keyring, telegram=bots)
    post(panel, channel_b, secret_b, update(chat, 1, "Quero agendar visita no LT02"))
    await worker.drain()
    reply_b = [s for s in bots.sent if s.chat_id == chat]
    assert [s.token for s in reply_b] == [TOKEN_B]  # saiu pelo bot da própria imobiliária
    assert render.UNKNOWN_REFERENCE in reply_b[-1].text  # LT02 é do catálogo da outra
    assert await _handoffs(app_sessions, other.tenant_id, chat) == []
    assert await _messages(app_sessions, rita.tenant_id, chat) == []  # nada vazou para a outra
    assert len(await _messages(app_sessions, other.tenant_id, chat)) == 2

    # O mesmo bot não pode ser preso a duas imobiliárias.
    _enter(panel, await _operator(app_sessions), other.tenant_id)
    panel.post("/painel/canais/telegram", {"enabled": "on", "token": TOKEN_A})
    taken = panel.post("/painel/canais/telegram/conectar", {})
    assert taken.status_code == 400 and "já está conectado a outra imobiliária" in taken.text
    assert channel_a != channel_b


async def test_blocked_bot_is_recorded_as_failed_and_disconnect_cleans_up(
    panel: PanelClient, bots: FakeTelegramGateway, app_sessions: Sessions,
    ops_sessions: Sessions, redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    channel, secret = await _connect(panel, app_sessions, demo.tenant_id, TOKEN_A)
    bots.fail_with = GatewayError(
        "Telegram respondeu 403: Forbidden: bot was blocked by the user", retryable=False,
        status=403,
    )  # fmt: skip
    chat = new_chat()
    post(panel, channel, secret, update(chat, 1, "Oi"))
    await Worker(app_sessions, redis, keyring, telegram=bots).drain()
    (inbound,) = await _messages(app_sessions, demo.tenant_id, chat, Message.direction == "in")
    (out,) = await _messages(app_sessions, demo.tenant_id, chat, Message.direction == "out")
    assert out.delivery_status == "failed"
    assert out.delivery_error is not None and "blocked" in out.delivery_error
    assert inbound.processed_at is not None  # a conversa seguiu, sem repetir o envio
    bots.fail_with = None

    done = panel.post("/painel/canais/telegram/desconectar", {})
    assert done.status_code == 303
    assert TOKEN_A not in bots.webhooks
    assert post(panel, channel, secret, update(chat, 2, "Oi")).status_code == 404
    page = panel.get("/painel/canais?ok=desconectado").text
    assert "Bot desconectado" in page and "Aguardando token" not in page


async def test_whatsapp_toggle_needs_a_connected_number(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    _enter(panel, await _operator(app_sessions), demo.tenant_id)
    refused = panel.post("/painel/canais/whatsapp", {"enabled": "on"})
    assert refused.status_code == 400 and "nenhum número de WhatsApp" in refused.text


async def test_channel_turned_off_before_the_worker_answers_nothing(
    panel: PanelClient, bots: FakeTelegramGateway, app_sessions: Sessions,
    ops_sessions: Sessions, redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    channel, secret = await _connect(panel, app_sessions, demo.tenant_id, TOKEN_A)
    chat = new_chat()
    post(panel, channel, secret, update(chat, 1, "Oi"))
    panel.post("/painel/canais/telegram", {})  # desliga antes do worker
    outcome_chat = await Worker(app_sessions, redis, keyring, telegram=bots).drain()
    assert outcome_chat == 1 and bots.texts_to(chat) == []
    (inbound,) = await _messages(app_sessions, demo.tenant_id, chat)
    assert inbound.processed_at is not None  # registrado, sem resposta e sem ficar na fila
    panel.post("/painel/canais/telegram", {"enabled": "on"})


async def test_whatsapp_toggle_silences_only_whatsapp(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id, pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)
    page = panel.get("/painel/canais").text
    assert '<span class="selo ok">Ativo</span>' in page.split('id="telegram"')[0]
    assert panel.post("/painel/canais/whatsapp", {}).status_code == 303  # desliga
    whatsapp = panel.get("/painel/canais").text.split('id="telegram"')[0]
    assert '<span class="selo sem-ponto">Desligado</span>' in whatsapp
    msg = InboundMessage(
        phone_number_id=pnid, external_id=f"wamid.{uuid.uuid4().hex}", wa_id=GUEST,
        kind=MessageKind.TEXT, timestamp=NOW, text="Oi",
    )  # fmt: skip
    await ingest_batch(Batch(messages=[msg]), sessions=app_sessions, queue=WorkQueue(redis),
                       now=NOW)  # fmt: skip
    worker = Worker(app_sessions, redis, keyring)
    await worker.drain()
    assert worker.gateway.texts == []
    panel.post("/painel/canais/whatsapp", {"enabled": "on"})
    again = InboundMessage(
        phone_number_id=pnid, external_id=f"wamid.{uuid.uuid4().hex}", wa_id=GUEST,
        kind=MessageKind.TEXT, timestamp=NOW, text="Quero falar com um corretor",
    )  # fmt: skip
    await ingest_batch(Batch(messages=[again]), sessions=app_sessions, queue=WorkQueue(redis),
                       now=NOW)  # fmt: skip
    await worker.drain()
    assert len(worker.gateway.texts) == 1


async def test_subject_rights_by_telegram_chat(
    panel: PanelClient, bots: FakeTelegramGateway, app_sessions: Sessions,
    ops_sessions: Sessions, redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    channel, secret = await _connect(panel, app_sessions, demo.tenant_id, TOKEN_A)
    chat = new_chat()
    post(panel, channel, secret, update(chat, 1, "Oi"))
    await Worker(app_sessions, redis, keyring, telegram=bots).drain()
    found = panel.post("/painel/titular", {"phone": f"telegram:{chat}", "action": "buscar"})
    assert found.status_code == 200 and "Nenhum dado" not in found.text
    exported = panel.post("/painel/titular", {"phone": f"Telegram {chat}", "action": "exportar"})
    assert exported.json()["telegram_chat_id"] == str(chat)
    erased = panel.post(
        "/painel/titular",
        {"phone": f"telegram:{chat}", "action": "apagar", "confirm": "APAGAR"},
    )
    assert "Dados apagados" in erased.text
    assert await _messages(app_sessions, demo.tenant_id, chat) == []
