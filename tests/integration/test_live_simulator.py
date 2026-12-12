# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Simulador comercial do operador (`/operador/simulador`): acesso, pipeline real, saída
simulada sem a Graph API, estado ao vivo, passagem ao corretor e reset da conversa de teste."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, func, select, update

from app.adapters.fake_llm import FakeLLM
from app.adapters.mailer import FakeMailer
from app.adapters.transcriber import FakeTranscriber
from app.adapters.whatsapp import FakeWhatsAppGateway
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.domain.simulation import PERSONAS, SIMULATED_ID_PREFIX
from app.models import (
    AppUser,
    AuditLog,
    Contact,
    Conversation,
    Handoff,
    Intent,
    Message,
    Property,
    Rate,
    SearchResult,
    TenantRoute,
    WhatsAppAccount,
)
from app.models.enums import HandoffStatus
from app.workers.engine import ConversationEngine
from app.workers.handoffs import HandoffService
from app.workers.pipeline import ResponsePipeline
from app.workers.processor import ConversationProcessor
from app.workers.queue import WorkQueue
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_pipeline import (  # noqa: F401 - fixtures
    NOW,
    Sessions,
    keyring,
    redis,
    setup_tenant,
)

pytestmark = pytest.mark.integration
CLIENT_1, CLIENT_2, _ = PERSONAS
SEARCH_TEXT = "Quero uma casa para 6 pessoas de 10/12 a 15/12"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


class Worker:
    """O worker de verdade (processador + pipeline + passagens), com gateway que registra
    qualquer tentativa de envio: no simulador, nenhuma pode acontecer."""

    def __init__(
        self, app: Sessions, redis: Redis, keyring: Keyring, llm: Any = None, telegram: Any = None,
        media: Any = None,
    ) -> None:  # fmt: skip
        self.queue, self.gateway = WorkQueue(redis), FakeWhatsAppGateway()
        handoffs = HandoffService(
            sessions=app, gateway=self.gateway, keyring=keyring, mailer=FakeMailer(),
            telegram=telegram,
        )  # fmt: skip
        pipeline = ResponsePipeline(
            sessions=app, engine=ConversationEngine(llm or FakeLLM()), gateway=self.gateway,
            keyring=keyring, public_base_url="https://app", handoffs=handoffs, clock=lambda: NOW,
            telegram=telegram,
        )  # fmt: skip
        self.processor = ConversationProcessor(
            sessions=app, queue=self.queue, gateway=self.gateway, transcriber=FakeTranscriber(),
            keyring=keyring, handler=pipeline, members=handoffs, clock=lambda: NOW,
            telegram=telegram, media=media,
        )  # fmt: skip

    async def drain(self) -> int:
        members: Any = await self.queue.redis.zrange("rd:debounce:due", 0, -1)
        for member in members:
            await self.queue.redis.zrem("rd:debounce:due", member)
            tenant, conversation = str(member).split(":")
            await self.processor.process(uuid.UUID(tenant), uuid.UUID(conversation))
        return len(members)


async def _operator(app: Sessions, *, operator: bool = True) -> str:
    user_id, email, password_hash = user_with_password("op")
    async with global_session(app) as session:
        session.add(AppUser(id=user_id, email=email, display_name="Op", is_operator=operator,
                            password_hash=password_hash))  # fmt: skip
    return email


async def _eligible_tenant(app: Sessions, ops: Sessions, keyring: Keyring) -> uuid.UUID:
    """Imobiliária com catálogo aprovado e número de TESTE com token (o envio real seria
    possível: é a regra do simulador que impede a chamada à Meta)."""
    tenant_id, _ = await setup_tenant(app, ops, keyring)
    async with tenant_session(app, tenant_id) as session:
        await session.execute(update(WhatsAppAccount).values(is_test_number=True))
    return tenant_id


def _enter(panel: PanelClient, email: str, tenant_id: uuid.UUID) -> None:
    panel.login(email)
    entered = panel.post(
        "/operador/simulador/entrar", {"tenant_id": str(tenant_id), "motivo": "demonstracao"}
    )
    assert entered.status_code == 303 and entered.headers["location"] == "/operador/simulador"


def _state(panel: PanelClient, phone: str) -> dict[str, Any]:
    response = panel.get("/operador/simulador/estado", params={"phone": phone})
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


async def _count(app: Sessions, tenant_id: uuid.UUID, model: Any, *where: Any) -> int:
    async with tenant_session(app, tenant_id) as session:
        query = select(func.count()).select_from(model).where(*where)
        return int(await session.scalar(query) or 0)


async def test_simulator_requires_authenticated_operator(
    panel: PanelClient, app_sessions: Sessions
) -> None:
    phone = {"phone": CLIENT_1.phone}
    for response in (
        panel.get("/operador/simulador"),
        panel.get("/operador/simulador/estado", params=phone),
        panel.post("/operador/simulador/enviar", {**phone, "text": "oi"}),
        panel.post("/operador/simulador/resetar", phone),
        panel.post("/operador/simulador/assumir", {**phone, "handoff_id": str(uuid.uuid4())}),
    ):
        assert response.status_code == 303 and response.headers["location"] == "/login"
    panel.login(await _operator(app_sessions, operator=False))  # gestor/corretor: não entra
    assert panel.get("/operador/simulador").status_code == 403
    assert panel.get("/operador/simulador/estado", params=phone).status_code == 403
    assert panel.post("/operador/simulador/enviar", {**phone, "text": "oi"}).status_code == 403


async def test_operator_menu_and_tenant_choice(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id = await _eligible_tenant(app_sessions, ops_sessions, keyring)
    panel.login(await _operator(app_sessions))
    menu = panel.get("/operador").text
    assert "Demonstração ao Vivo" in menu and "Simulador WhatsApp" not in menu
    choose = panel.get("/operador/simulador")
    assert choose.status_code == 200 and "Escolha a imobiliária da demonstração" in choose.text
    assert str(tenant_id) in choose.text
    no_reason = panel.post("/operador/simulador/entrar", {"tenant_id": str(tenant_id)})
    assert no_reason.status_code == 400  # o acesso de suporte sempre tem motivo
    panel.post(
        "/operador/simulador/entrar", {"tenant_id": str(tenant_id), "motivo": "demonstracao"}
    )
    page = panel.get("/operador/simulador")
    assert page.status_code == 200 and "O que o assistente anotou" in page.text
    assert "<h1>Atendimento WhatsApp ao Vivo · Imobiliária Demo Riviera</h1>" in page.text
    assert "Demonstração interativa do assistente comercial com consulta real ao catálogo" in (
        page.text
    )
    assert "<title>Atendimento WhatsApp ao Vivo · Imobiliária Demo Riviera" in page.text
    assert "/static/simulador.js?v=" in page.text and "Nada é enviado ao WhatsApp" not in page.text
    assert "+55 00 99999-0001" in page.text and "Busca feriado (catálogo)" in page.text
    assert "/static/simulador.js" in page.text
    async with tenant_session(app_sessions, tenant_id) as session:
        access = await session.scalar(
            select(AuditLog).where(AuditLog.event_type == "support_access")
        )
    assert access is not None and access.payload["reason"] == "demonstracao"


async def test_send_runs_real_pipeline_and_stores_simulated_reply(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id = await _eligible_tenant(app_sessions, ops_sessions, keyring)
    worker = Worker(app_sessions, redis, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)

    sent = panel.post("/operador/simulador/enviar", {"phone": CLIENT_1.phone, "text": SEARCH_TEXT})
    assert sent.status_code == 200, sent.text
    data = sent.json()
    assert data["typing"] and data["poll_ms"] == 2000
    assert [(m["inbound"], m["text"]) for m in data["messages"]] == [(True, SEARCH_TEXT)]

    assert await worker.drain() == 1
    assert worker.gateway.sent == []  # nada foi ao gateway (nem à Graph API da Meta)
    state = _state(panel, CLIENT_1.phone)
    assert not state["typing"] and state["poll_ms"] == 10000
    assert state["tenant"] == "Imobiliária Demo Riviera"
    reply = state["messages"][-1]
    assert not reply["inbound"] and "CASA" in reply["text"]
    assert reply["status"] == "simulada · não enviada ao WhatsApp"
    facts = {f["label"]: f["value"] for f in state["facts"]}
    assert facts["Entrada"] == "10/12/2026" and facts["Saída"] == "15/12/2026"
    assert facts["Hóspedes"] == "6" and facts["Noites"] == "5"
    assert state["intent"] == "Procura imóvel"
    assert state["decision"]["action"] == "Buscar no catálogo"
    assert "Busca no catálogo aprovado" in state["decision"]["explanation"]
    assert state["search"]["criteria"].startswith("10/12/2026 a 15/12/2026 · 6 hóspedes")
    cards = state["search"]["properties"]
    assert cards and all(c["code"].startswith("CASA") for c in cards)
    assert all(c["price_label"].startswith("Total: R$") for c in cards)
    assert all(c["price_label"].endswith("(5 diárias)") for c in cards)
    assert all(c["capacity_label"].startswith("até ") and c["title"] for c in cards)
    titles = [e["title"] for e in state["timeline"]]
    assert titles[:2] == ["Mensagem do cliente recebida", "Resposta gravada (simulada, sem envio)"]
    assert state["handoffs"] == []

    async with tenant_session(app_sessions, tenant_id) as session:
        out = await session.scalar(select(Message).where(Message.direction == "out"))
        audit = await session.scalar(select(AuditLog).where(AuditLog.event_type == "response_sent"))
    assert out is not None and out.delivery_status == "simulated"
    assert out.external_id is not None and out.external_id.startswith(SIMULATED_ID_PREFIX)
    assert out.delivery_error is None and out.delivery_status_at is not None
    assert audit is not None and audit.payload["simulated"] is True
    assert await _count(app_sessions, tenant_id, Intent) == 1
    assert await _count(app_sessions, tenant_id, SearchResult) == 1


async def test_handoff_shows_up_and_operator_assumes_it(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id = await _eligible_tenant(app_sessions, ops_sessions, keyring)
    worker = Worker(app_sessions, redis, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)
    for text in (SEARCH_TEXT, "Gostei da primeira, quero a primeira"):
        panel.post("/operador/simulador/enviar", {"phone": CLIENT_1.phone, "text": text})
        await worker.drain()
    state = _state(panel, CLIENT_1.phone)
    (handoff,) = state["handoffs"]
    assert handoff["status_label"] == "Aguardando" and handoff["can_assume"]
    assert handoff["reason"] == "escolheu uma casa" and "6 pessoas" in handoff["summary"]
    assert state["decision"]["action"] == "Passar ao corretor"
    assert worker.gateway.sent == []  # nem resposta, nem aviso ao corretor pelo WhatsApp
    async with tenant_session(app_sessions, tenant_id) as session:
        stored = await session.scalar(select(Handoff))
    assert stored is not None and stored.clock_started_at is None  # fora do escalonamento

    other = panel.post(
        "/operador/simulador/assumir", {"phone": CLIENT_2.phone, "handoff_id": handoff["id"]}
    )
    assert other.status_code == 409  # a passagem é de outra conversa de teste
    assumed = panel.post(
        "/operador/simulador/assumir", {"phone": CLIENT_1.phone, "handoff_id": handoff["id"]}
    )
    assert assumed.status_code == 200, assumed.text
    (after,) = assumed.json()["handoffs"]
    assert after["status_label"] == "Assumida" and not after["can_assume"]
    again = panel.post(
        "/operador/simulador/assumir", {"phone": CLIENT_1.phone, "handoff_id": handoff["id"]}
    )
    assert again.status_code == 409 and "error" in again.json()

    # Conversa com humano: o assistente não responde mais este cliente de teste.
    panel.post("/operador/simulador/enviar", {"phone": CLIENT_1.phone, "text": "Alô?"})
    await worker.drain()
    final = _state(panel, CLIENT_1.phone)
    assert final["messages"][-1]["text"] == "Alô?" and not final["typing"]
    assert "corretor assumiu" in final["warning"]
    async with tenant_session(app_sessions, tenant_id) as session:
        stored = await session.scalar(select(Handoff))
    assert stored is not None and stored.status == HandoffStatus.ASSUMED
    assert stored.assumed_via == "panel"


async def test_reset_deletes_only_the_test_phone_data(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id = await _eligible_tenant(app_sessions, ops_sessions, keyring)
    worker = Worker(app_sessions, redis, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)
    catalog = [await _count(app_sessions, tenant_id, m) for m in (Property, Rate)]
    channel = [await _count(app_sessions, tenant_id, m) for m in (WhatsAppAccount, TenantRoute)]
    for phone, text in ((CLIENT_1.phone, SEARCH_TEXT), (CLIENT_1.phone, "quero a primeira"),
                        (CLIENT_2.phone, SEARCH_TEXT)):  # fmt: skip
        panel.post("/operador/simulador/enviar", {"phone": phone, "text": text})
        await worker.drain()
    assert await _count(app_sessions, tenant_id, Handoff) == 1

    reset = panel.post("/operador/simulador/resetar", {"phone": CLIENT_1.phone})
    assert reset.status_code == 200, reset.text
    cleared = reset.json()
    assert cleared["messages"] == [] and cleared["handoffs"] == [] and cleared["search"] is None
    assert await _count(app_sessions, tenant_id, Contact, Contact.phone_e164 == CLIENT_1.phone) == 0
    for model in (Conversation, Intent, SearchResult):
        assert await _count(app_sessions, tenant_id, model) == 1  # só a do Cliente 2
    assert await _count(app_sessions, tenant_id, Handoff) == 0
    assert len(_state(panel, CLIENT_2.phone)["messages"]) == 2  # o outro cliente continua
    assert [await _count(app_sessions, tenant_id, m) for m in (Property, Rate)] == catalog
    assert [
        await _count(app_sessions, tenant_id, m) for m in (WhatsAppAccount, TenantRoute)
    ] == channel
    assert await _count(
        app_sessions, tenant_id, AuditLog, AuditLog.event_type == "simulator_reset"
    ) == 1  # fmt: skip


async def test_reset_waits_for_the_reply_in_progress(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id = await _eligible_tenant(app_sessions, ops_sessions, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)
    panel.post("/operador/simulador/enviar", {"phone": CLIENT_1.phone, "text": "oi"})
    busy = panel.post("/operador/simulador/resetar", {"phone": CLIENT_1.phone})
    assert busy.status_code == 409 and "ainda está respondendo" in busy.json()["error"]


async def test_works_without_connected_number_and_deleted_conversation_is_skipped(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(delete(TenantRoute).where(TenantRoute.channel == "whatsapp"))
        await session.execute(delete(WhatsAppAccount))
    worker = Worker(app_sessions, redis, keyring)
    _enter(panel, await _operator(app_sessions), tenant_id)
    panel.post("/operador/simulador/enviar", {"phone": CLIENT_1.phone, "text": SEARCH_TEXT})
    await worker.drain()
    assert _state(panel, CLIENT_1.phone)["messages"][-1]["status"]  # respondeu, sem número

    # Mensagem na fila e conversa apagada (recomeço): o worker não falha nem repete.
    panel.post("/operador/simulador/enviar", {"phone": CLIENT_2.phone, "text": "oi"})
    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(delete(Contact).where(Contact.phone_e164 == CLIENT_2.phone))
    assert await worker.drain() == 1


async def test_real_agency_and_unknown_phone_are_refused(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    real_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)  # número oficial
    _enter(panel, await _operator(app_sessions), real_id)
    page = panel.get("/operador/simulador")
    assert page.status_code == 409 and "clientes reais" in page.text
    refused = panel.post("/operador/simulador/enviar", {"phone": CLIENT_1.phone, "text": "oi"})
    assert refused.status_code == 400 and "clientes reais" in refused.json()["error"]
    state = panel.get("/operador/simulador/estado", params={"phone": CLIENT_1.phone})
    assert state.status_code == 409
    assert await _count(app_sessions, real_id, Message) == 0
    for phone in ("+5511999990001", "+5500999990009", ""):
        response = panel.post("/operador/simulador/enviar", {"phone": phone, "text": "oi"})
        assert response.status_code == 400
