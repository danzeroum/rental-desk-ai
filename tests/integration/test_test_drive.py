# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Test-drive por link (D106): operador cria o link para uma imobiliária real, cada visitante
ganha um telefone fictício só dele, a conversa passa pelo pipeline do produto sem tocar a Meta,
a cota é atômica e o expurgo apaga só o que é do link."""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.adapters.fake_llm import FakeLLM
from app.adapters.mailer import FakeMailer
from app.adapters.media_storage import MemoryMediaStorage
from app.adapters.push import FakePushSender
from app.adapters.transcriber import FakeTranscriber
from app.adapters.whatsapp import FakeWhatsAppGateway
from app.core.app_events import HANDOFF_CREATED, TEAM, AppEvent
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session, token_session
from app.core.security import hash_token
from app.domain import test_drive as td
from app.domain.render import LEGAL_NOTICE
from app.domain.simulation import PERSONAS
from app.models import (
    AppDevice,
    AppUser,
    AuditLog,
    Contact,
    Conversation,
    ConversationMedia,
    DemoLink,
    DemoVisitor,
    Handoff,
    Message,
    Tenant,
    TenantMember,
    TenantRoute,
    WhatsAppAccount,
)
from app.models.enums import Direction, MemberRole, TenantStatus
from app.web.routes_demo import DEMO_COOKIE
from app.workers.app_push import PushDispatcher, device_context
from app.workers.demo_purge import purge_contacts
from app.workers.engine import ConversationEngine
from app.workers.handoffs import HandoffService
from app.workers.pipeline import ResponsePipeline
from app.workers.processor import ConversationProcessor
from app.workers.queue import WorkQueue
from app.workers.reports import collect_period
from app.workers.test_drive import TestDriveError, TestDriveService, Visit
from tests.factories import create_tenant
from tests.golden.runner import RecordingLLM
from tests.integration.app_client import create_chat
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_pipeline import (  # noqa: F401 - fixtures
    Sessions,
    keyring,
    redis,
    setup_tenant,
)

pytestmark = pytest.mark.integration
NOW = datetime(2026, 11, 23, 13, 0, tzinfo=UTC)
SEARCH_TEXT = "Quero uma casa para 6 pessoas de 10/12 a 15/12"
CHOOSE_TEXT = "Gostei da primeira, quero a primeira"
HX = {"hx-request": "true"}


@dataclass
class Clock:
    now: datetime = NOW

    def __call__(self) -> datetime:
        return self.now


class Worker:
    """O worker de verdade (processador + pipeline + passagens), com um gateway que registra
    qualquer tentativa de envio: no test-drive nenhuma pode acontecer."""

    def __init__(self, app: Sessions, redis: Redis, keyring: Keyring, clock: Any) -> None:
        self.queue, self.gateway = WorkQueue(redis), FakeWhatsAppGateway()
        self.llm = RecordingLLM(FakeLLM())
        handoffs = HandoffService(
            sessions=app, gateway=self.gateway, keyring=keyring, mailer=FakeMailer()
        )
        pipeline = ResponsePipeline(
            sessions=app, engine=ConversationEngine(self.llm), gateway=self.gateway,
            keyring=keyring, public_base_url="https://app", handoffs=handoffs, clock=clock,
        )  # fmt: skip
        self.processor = ConversationProcessor(
            sessions=app, queue=self.queue, gateway=self.gateway, transcriber=FakeTranscriber(),
            keyring=keyring, handler=pipeline, members=handoffs, clock=clock,
        )  # fmt: skip

    async def drain(self) -> int:
        members: Any = await self.queue.redis.zrange("rd:debounce:due", 0, -1)
        for member in members:
            await self.queue.redis.zrem("rd:debounce:due", member)
            tenant, conversation = str(member).split(":")
            await self.processor.process(uuid.UUID(tenant), uuid.UUID(conversation))
        return len(members)


@dataclass
class Drive:
    """Imobiliária ativa com catálogo, um operador e o serviço com relógio controlado."""

    tenant_id: uuid.UUID
    operator_id: uuid.UUID
    service: TestDriveService
    worker: Worker
    storage: MemoryMediaStorage
    clock: Clock
    app: Sessions

    async def link(self, **overrides: Any) -> tuple[str, DemoLink]:
        args = {"label": "visita", "validity": "4h", "max_messages": "200", "mode": "cliente"}
        settings = td.parse_settings(**(args | overrides))
        return await self.service.create_link(self.operator_id, self.tenant_id, settings)

    async def visitor(self, token: str) -> tuple[str, Visit]:
        cookie = await self.service.open_link(token)
        assert cookie is not None
        visit = await self.service.visit(cookie)
        assert visit is not None
        return cookie, visit

    async def chat(self, visit: Visit, *texts: str) -> None:
        for text in texts:
            await self.service.say(visit, text)
            await self.worker.drain()

    async def count(self, model: Any, *where: Any) -> int:
        async with tenant_session(self.app, self.tenant_id) as session:
            return int(
                await session.scalar(select(func.count()).select_from(model).where(*where)) or 0
            )


async def _operator(app: Sessions) -> tuple[uuid.UUID, str]:
    user_id, email, password_hash = user_with_password("op")
    async with global_session(app) as session:
        session.add(AppUser(id=user_id, email=email, display_name="Op", is_operator=True,
                            password_hash=password_hash))  # fmt: skip
    return user_id, email


@pytest.fixture
async def drive(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> Drive:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    operator_id, _ = await _operator(app_sessions)
    clock, storage = Clock(), MemoryMediaStorage()
    worker = Worker(app_sessions, redis, keyring, clock)
    service = TestDriveService(
        sessions=app_sessions, queue=worker.queue, storage=storage, clock=clock
    )
    return Drive(tenant_id, operator_id, service, worker, storage, clock, app_sessions)


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _set_status(ops: Sessions, tenant_id: uuid.UUID, status: str) -> None:
    async with ops() as session, session.begin():
        await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(status=status))


# --- Tela e operador ------------------------------------------------------------------------


async def test_operator_creates_link_and_visitor_talks_through_the_product(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    shadow, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    await _set_status(ops_sessions, shadow, "shadow")
    operator_id, email = await _operator(app_sessions)
    panel.login(email)
    page = panel.get("/operador/demo").text
    assert f'value="{tenant_id}"' in page
    assert re.search(rf'value="{shadow}"[^>]*disabled', page)  # inelegível, com o motivo
    assert "modo sombra" in page

    form = {"tenant_id": str(tenant_id), "label": "Rita", "validity": "3d", "mode": "cliente"}
    bad = panel.post("/operador/demo", form | {"max_messages": "5"})
    assert bad.status_code == 400 and "10 a 2000" in bad.text
    closed = panel.post("/operador/demo", form | {"tenant_id": str(shadow)})
    assert closed.status_code == 400 and "modo sombra" in closed.text
    created = panel.post("/operador/demo", form | {"max_messages": "50"})
    assert created.status_code == 200, created.text
    found = re.search(r"/demo/entrar/([\w-]+)", created.text)
    assert found
    token = found.group(1)
    async with global_session(app_sessions, user_id=operator_id) as session:
        link = await session.scalar(
            select(DemoLink).where(DemoLink.token_hash == hash_token(token))
        )
        plain = await session.scalar(select(DemoLink).where(DemoLink.token_hash == token))
    assert link is not None and plain is None  # só o hash do token fica no banco
    assert (link.tenant_id, link.max_messages, link.mode) == (tenant_id, 50, "cliente")
    async with tenant_session(app_sessions, tenant_id) as session:
        audit = await session.scalar(
            select(AuditLog).where(AuditLog.event_type == "test_drive_created")
        )
    assert audit is not None and token not in str(audit.payload)

    assert panel.get("/demo").status_code == 403  # sem cookie
    entered = panel.get(f"/demo/entrar/{token}")
    assert entered.status_code == 303 and entered.headers["location"] == "/demo"
    cookie = entered.headers["set-cookie"]
    assert all(part in cookie.lower() for part in ("httponly", "secure", "path=/demo"))
    assert "noindex" in entered.headers["x-robots-tag"]
    page = panel.get("/demo").text
    assert "Imobiliária Demo Riviera" in page and "simulação" in page
    assert "data-frase" not in page  # modo Cliente: conversa limpa, sem sugestões (D107)

    worker = Worker(app_sessions, redis, keyring, panel.clock)
    sent = panel.post("/demo/enviar", {"text": SEARCH_TEXT}, headers=HX)
    assert sent.status_code == 200
    assert await worker.drain() == 1
    conversation = panel.get("/demo/conversa").text
    assert LEGAL_NOTICE in conversation and SEARCH_TEXT in conversation
    assert worker.gateway.sent == []  # nada vai à Meta
    async with tenant_session(app_sessions, tenant_id) as session:
        out = await session.scalar(select(Message).where(Message.direction == Direction.OUTBOUND))
        phone = await session.scalar(select(DemoVisitor.phone_e164))
    assert out is not None and out.delivery_status == "simulated"
    assert phone is not None and td.is_test_drive_phone(phone)

    panel.http.cookies.delete(DEMO_COOKIE)
    assert panel.get(f"/demo/entrar/{'x' * 43}").status_code == 403  # token errado


async def test_visitor_text_is_escaped_on_the_page(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    """D107: o que o visitante digita volta escapado; só links https viram <a>."""
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    operator_id, _ = await _operator(app_sessions)
    settings = td.parse_settings("xss", "4h", "200", "cliente")
    token, _ = panel.run(panel.app.state.test_drive.create_link, operator_id, tenant_id, settings)
    assert panel.get(f"/demo/entrar/{token}").status_code == 303
    text = '<script>x</script> javascript:alert(1) "aspas" https://a.com.br/x.'
    assert panel.post("/demo/enviar", {"text": text}, headers=HX).status_code == 200
    fragment = panel.get("/demo/conversa").text
    assert "<script>x" not in fragment and "&lt;script&gt;x" in fragment
    assert 'href="javascript' not in fragment and "&#34;aspas&#34;" in fragment
    assert (
        '<a href="https://a.com.br/x" target="_blank" rel="noopener noreferrer">'
        "https://a.com.br/x</a>." in fragment
    )


# --- Visitantes e cota ----------------------------------------------------------------------


async def test_two_visitors_never_see_each_other(drive: Drive) -> None:
    token, _ = await drive.link()
    first_cookie, first = await drive.visitor(token)
    _, second = await drive.visitor(token)
    assert first.phone != second.phone
    assert td.is_test_drive_phone(first.phone) and td.is_test_drive_phone(second.phone)
    await drive.chat(first, "Quero uma casa para 4 pessoas")
    await drive.chat(second, "Quero uma casa para 9 pessoas")
    seen = [m.text for m in (await drive.service.view(first)).state.messages]
    assert any("4 pessoas" in t for t in seen) and not any("9 pessoas" in t for t in seen)
    shown = [m.text for m in (await drive.service.view(second)).state.messages]
    assert any("9 pessoas" in t for t in shown) and not any("4 pessoas" in t for t in shown)
    # Cookie adulterado (segredo de outro) não abre nada.
    tenant, _, _ = first_cookie.partition(".")
    assert await drive.service.visit(f"{tenant}.outro-segredo") is None
    assert await drive.service.visit("lixo") is None


async def test_restart_gives_a_fresh_phone(drive: Drive) -> None:
    token, _ = await drive.link()
    cookie, visit = await drive.visitor(token)
    await drive.chat(visit, "Oi")
    await drive.service.restart(visit, cookie)
    again = await drive.service.visit(cookie)
    assert again is not None and again.phone != visit.phone
    assert (await drive.service.view(again)).state.messages == []
    assert await drive.count(DemoVisitor, DemoVisitor.replaced_at.is_not(None)) == 1


async def test_quota_is_atomic_and_shared_under_concurrency(drive: Drive) -> None:
    token, link = await drive.link(max_messages="10")
    visits = [(await drive.visitor(token))[1] for _ in range(3)]
    for visit in visits:  # o contato de cada um já existe: a corrida é só na cota
        await drive.service.say(visit, "oi")
    results = await asyncio.gather(
        *(drive.service.say(visits[i % 3], f"mensagem {i}") for i in range(25)),
        return_exceptions=True,
    )
    refused = [r for r in results if isinstance(r, TestDriveError)]
    assert [r for r in results if isinstance(r, BaseException) and r not in refused] == []
    assert len(results) - len(refused) == 7 and len(refused) == 18
    async with tenant_session(drive.app, drive.tenant_id) as session:
        stored = await session.get(DemoLink, link.id)
    assert stored is not None and stored.messages_used == 10
    view = await drive.service.view(visits[0])
    assert view.quota.left == 0 and "chegou ao limite" in (view.quota.warning or "")
    assert await drive.count(Message, Message.direction == Direction.INBOUND) == 10


async def test_quota_warns_from_eighty_percent(drive: Drive) -> None:
    token, _ = await drive.link(max_messages="10")
    _, visit = await drive.visitor(token)
    for i in range(7):
        await drive.service.say(visit, f"m{i}")
    assert (await drive.service.view(visit)).quota.warning is None
    await drive.service.say(visit, "m7")
    assert "Restam 2 mensagens" in ((await drive.service.view(visit)).quota.warning or "")


async def test_phone_inside_a_link_reaches_the_ai_masked(drive: Drive) -> None:
    """D107: o telefone dentro de um link (wa.me, ?phone=) nunca chega à IA sem `mask_pii`, e o
    telefone fictício do visitante também não."""
    token, _ = await drive.link()
    _, visit = await drive.visitor(token)
    text = "me chama no https://wa.me/1133334444 ou https://api.whatsapp.com/send?phone=11987650003"
    await drive.chat(visit, text)
    prompts = drive.worker.llm.prompts
    assert prompts and any("[TELEFONE]" in p for p in prompts)
    for prompt in prompts:
        assert re.search(r"\d{8,}", prompt) is None
        assert "33334444" not in prompt and "87650003" not in prompt
        assert visit.phone.removeprefix("+")[-8:] not in prompt


# --- Passagem simulada ----------------------------------------------------------------------


async def _online_device(app: Sessions, keyring: Keyring, tenant_id: uuid.UUID) -> None:
    user_id = uuid.uuid4()
    async with global_session(app) as session:
        session.add(AppUser(id=user_id, email=f"c-{user_id.hex[:10]}@exemplo.com",
                            display_name="Corretor"))  # fmt: skip
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=MemberRole.CORRETOR))
        session.add(AppDevice(
            tenant_id=tenant_id, user_id=user_id, platform="android",
            token_hash=uuid.uuid4().hex * 2,
            token_cipher=keyring.encrypt("token-fcm", context=device_context(tenant_id)),
        ))  # fmt: skip


async def test_handoff_stays_in_the_panel_without_whatsapp_or_push(
    drive: Drive, keyring: Keyring
) -> None:
    token, _ = await drive.link(mode="apresentacao")
    _, visit = await drive.visitor(token)
    await drive.chat(visit, SEARCH_TEXT, CHOOSE_TEXT)
    view = await drive.service.view(visit)
    assert view.handed_off and view.state.handoffs
    assert drive.worker.gateway.sent == []  # nem resposta, nem aviso ao corretor
    async with tenant_session(drive.app, drive.tenant_id) as session:
        handoff = await session.scalar(select(Handoff))
    assert handoff is not None and handoff.clock_started_at is None  # fora do escalonamento

    await _online_device(drive.app, keyring, drive.tenant_id)
    real = await create_chat(drive.app, drive.tenant_id, phone="+5511987650001")
    sender = FakePushSender()
    dispatcher = PushDispatcher(sessions=drive.app, keyring=keyring, sender=sender)
    for conversation_id in (handoff.conversation_id, real.conversation_id):
        data = {"handoff_id": str(handoff.id), "conversation_id": str(conversation_id)}
        await dispatcher.dispatch(AppEvent(drive.tenant_id, HANDOFF_CREATED, data, TEAM))
    assert len(sender.sent) == 1  # só a conversa real chama a equipe


# --- Expurgo --------------------------------------------------------------------------------


async def _audit_ids(app: Sessions, tenant_id: uuid.UUID) -> set[int]:
    async with tenant_session(app, tenant_id) as session:
        return set(await session.scalars(select(AuditLog.seq)))


async def _with_image(drive: Drive, phone: str) -> str:
    """Imagem em disco na conversa do visitante (o expurgo apaga o arquivo)."""
    async with tenant_session(drive.app, drive.tenant_id) as session:
        conversation, message = (
            await session.execute(
                select(Conversation.id, Message.id)
                .join(Contact, Contact.id == Conversation.contact_id)
                .join(Message, Message.conversation_id == Conversation.id)
                .where(Contact.phone_e164 == phone)
                .limit(1)
            )
        ).one()
        key = f"{drive.tenant_id}/{uuid.uuid4()}.jpg"
        session.add(ConversationMedia(
            tenant_id=drive.tenant_id, conversation_id=conversation, message_id=message,
            storage_key=key, mime_type="image/jpeg", size_bytes=3, sha256="0" * 64,
            expires_at=NOW + timedelta(days=90),
        ))  # fmt: skip
    await drive.storage.save(drive.tenant_id, key, b"jpg")
    return key


async def _metrics(app: Sessions, tenant_id: uuid.UUID) -> Any:
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        assert tenant is not None
        return await collect_period(session, tenant, (date(2026, 11, 1), date(2026, 12, 31)))


async def test_revoke_purges_only_this_link(drive: Drive) -> None:
    token_a, link_a = await drive.link(label="A")
    token_b, _ = await drive.link(label="B")
    cookie_a, visit_a = await drive.visitor(token_a)
    _, visit_b = await drive.visitor(token_b)
    await drive.chat(visit_a, SEARCH_TEXT, CHOOSE_TEXT)
    await drive.chat(visit_b, SEARCH_TEXT)
    real = await create_chat(drive.app, drive.tenant_id, phone="+5511987650002")
    key = await _with_image(drive, visit_a.phone)
    audit_before = await _audit_ids(drive.app, drive.tenant_id)
    metrics_before = await _metrics(drive.app, drive.tenant_id)

    result = await drive.service.revoke(drive.operator_id, link_a.id)

    assert (result.contacts, result.visitors) == (1, 1)
    assert await drive.count(Contact, Contact.phone_e164 == visit_a.phone) == 0
    assert await drive.count(Contact, Contact.phone_e164 == visit_b.phone) == 1
    assert await drive.count(Conversation, Conversation.id == real.conversation_id) == 1
    assert key not in drive.storage.files
    assert await drive.service.visit(cookie_a) is None
    assert await drive.service.open_link(token_a) is None
    assert await drive.service.visit((await drive.visitor(token_b))[0]) is not None
    audit_after = await _audit_ids(drive.app, drive.tenant_id)
    assert audit_before < audit_after and len(audit_after - audit_before) == 1  # append-only
    async with tenant_session(drive.app, drive.tenant_id) as session:
        purged = await session.scalar(
            select(AuditLog.payload).where(AuditLog.event_type == "test_drive_purged")
        )
        stored = await session.get(DemoLink, link_a.id)
    assert purged is not None and purged["contacts"] == 1 and purged["media"] == 1
    assert visit_a.phone not in str(purged)  # só contagens
    assert stored is not None and stored.purged_at is not None and stored.revoked_at is not None
    assert await _metrics(drive.app, drive.tenant_id) == metrics_before


async def test_expired_link_is_purged_by_the_scheduler(
    drive: Drive, ops_engine: AsyncEngine
) -> None:
    token, link = await drive.link(validity="4h")
    cookie, visit = await drive.visitor(token)
    await drive.chat(visit, "Oi")
    assert await drive.service.purge_expired(ops_engine) >= 0
    assert await drive.count(Contact, Contact.phone_e164 == visit.phone) == 1  # ainda vale

    drive.clock.now = NOW + timedelta(hours=4)
    assert await drive.service.visit(cookie) is None  # vencido fecha na hora
    with pytest.raises(TestDriveError):
        await drive.service.say(visit, "ainda aí?")
    assert await drive.service.purge_expired(ops_engine) >= 1
    assert await drive.count(Contact, Contact.phone_e164 == visit.phone) == 0
    async with tenant_session(drive.app, drive.tenant_id) as session:
        stored = await session.get(DemoLink, link.id)
    assert stored is not None and stored.purged_at is not None


async def test_onboarding_agency_with_approved_catalog_gets_a_working_link(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    """D117: em implantação (sem número na Meta), mas com planilha no ar, o test-drive abre e o
    visitante é atendido pelo produto; nada vai à Meta. Sem planilha, continua fechado."""
    tenant_id, _ = await setup_tenant(
        app_sessions, ops_sessions, keyring, status=TenantStatus.ONBOARDING
    )
    async with tenant_session(app_sessions, tenant_id) as session:  # sem número na Meta ainda
        await session.execute(delete(WhatsAppAccount))
        await session.execute(delete(TenantRoute))
    bare = await create_tenant(
        ops_sessions, "Imobiliária Sem Planilha", status=TenantStatus.ONBOARDING
    )
    _, email = await _operator(app_sessions)
    panel.login(email)
    page = panel.get("/operador/demo").text
    assert re.search(rf'value="{tenant_id}"(?![^>]*disabled)', page)  # elegível
    assert re.search(rf'value="{bare}"[^>]*disabled', page)
    assert "ainda não tem planilha aprovada" in page

    form = {"label": "implantação", "validity": "4h", "max_messages": "50", "mode": "cliente"}
    refused = panel.post("/operador/demo", form | {"tenant_id": str(bare)})
    assert refused.status_code == 400 and "ainda não tem planilha aprovada" in refused.text
    created = panel.post("/operador/demo", form | {"tenant_id": str(tenant_id)})
    assert created.status_code == 200, created.text
    found = re.search(r"/demo/entrar/([\w-]+)", created.text)
    assert found
    assert panel.get(f"/demo/entrar/{found.group(1)}").status_code == 303

    worker = Worker(app_sessions, redis, keyring, panel.clock)
    assert panel.post("/demo/enviar", {"text": SEARCH_TEXT}, headers=HX).status_code == 200
    assert await worker.drain() == 1
    conversation = panel.get("/demo/conversa").text
    assert LEGAL_NOTICE in conversation and SEARCH_TEXT in conversation
    assert worker.gateway.sent == []  # nada vai à Meta
    async with tenant_session(app_sessions, tenant_id) as session:
        out = await session.scalar(select(Message).where(Message.direction == Direction.OUTBOUND))
        status = await session.scalar(select(Tenant.status).where(Tenant.id == tenant_id))
        accounts = await session.scalar(select(func.count()).select_from(WhatsAppAccount))
    assert out is not None and out.delivery_status == "simulated"
    assert status == "onboarding"  # o test-drive não muda a situação da imobiliária
    assert accounts == 0


@pytest.mark.parametrize("status", ["suspended", "archived"])
async def test_onboarding_agency_suspended_or_archived_closes_the_link(
    drive: Drive, ops_sessions: Sessions, status: str
) -> None:
    await _set_status(ops_sessions, drive.tenant_id, "onboarding")
    token, _ = await drive.link()
    cookie, _ = await drive.visitor(token)
    await _set_status(ops_sessions, drive.tenant_id, status)
    assert await drive.service.visit(cookie) is None
    assert await drive.service.open_link(token) is None
    with pytest.raises(TestDriveError, match="suspensa ou arquivada"):
        await drive.link()


async def test_suspended_agency_closes_the_link(drive: Drive, ops_sessions: Sessions) -> None:
    token, _ = await drive.link()
    cookie, _ = await drive.visitor(token)
    await _set_status(ops_sessions, drive.tenant_id, "suspended")
    assert await drive.service.visit(cookie) is None
    assert await drive.service.open_link(token) is None
    with pytest.raises(TestDriveError, match="suspensa"):
        await drive.link()


async def test_daily_demo_cleanup_skips_test_drive_phones(
    drive: Drive, ops_sessions: Sessions
) -> None:
    async with ops_sessions() as session, session.begin():
        await session.execute(
            update(Tenant).where(Tenant.id == drive.tenant_id).values(is_demo=True)
        )
    token, _ = await drive.link()
    _, visit = await drive.visitor(token)
    await drive.chat(visit, "Oi")
    await create_chat(drive.app, drive.tenant_id, phone=PERSONAS[0].phone)
    await purge_contacts(drive.app, drive.tenant_id, NOW)
    assert await drive.count(Contact, Contact.phone_e164 == visit.phone) == 1
    assert await drive.count(Contact, Contact.phone_e164 == PERSONAS[0].phone) == 0


# --- RLS ------------------------------------------------------------------------------------


async def test_link_rls_by_tenant_operator_and_token(
    drive: Drive, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    token, link = await drive.link()
    await drive.visitor(token)
    other, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    async with global_session(app_sessions) as session:  # sem imobiliária e sem token
        assert await session.get(DemoLink, link.id) is None
    async with token_session(app_sessions, hash_token("outro")) as session:
        assert await session.get(DemoLink, link.id) is None
    async with token_session(app_sessions, hash_token(token)) as session:
        assert await session.get(DemoLink, link.id) is not None
        assert await session.scalar(select(func.count()).select_from(DemoVisitor)) == 0
    async with tenant_session(app_sessions, other) as session:
        assert await session.get(DemoLink, link.id) is None
        assert await session.scalar(select(func.count()).select_from(DemoVisitor)) == 0
        changed = await session.execute(
            update(DemoLink).where(DemoLink.id == link.id).values(max_messages=2000)
        )
        assert changed.rowcount == 0  # type: ignore[attr-defined]
    async with global_session(app_sessions, user_id=drive.operator_id) as session:
        assert await session.get(DemoLink, link.id) is not None
