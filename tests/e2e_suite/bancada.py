"""Bancada da suíte de validação (D078): o caminho completo, com banco e fila reais.

Mensagem no formato do webhook da Meta → `parse_webhook` → `ingest_batch` → fila → processador
→ pipeline (motor + IA) → envio (gateway simulado) → `audit_log`. O catálogo é a planilha
importada e aprovada pelo importador do produto (o recorte versionado no CI; a planilha
completa da lindo-imoveis-litoral com `--planilha`). Bloqueios entram e saem como no painel.

Cada conversa usa uma persona fictícia (telefone +55 11 90000-0xxx, nome "Cliente Teste N"):
nenhum dado pessoal real, também nos relatórios. O que a suíte lê de cada volta vem da
auditoria (`response_sent`: extração, decisão, busca, passagem) e do que o gateway enviou.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.link_checker import FakeLinkChecker
from app.adapters.llm import LLMClient
from app.adapters.mailer import FakeMailer
from app.adapters.transcriber import FakeTranscriber, TranscriptionError
from app.adapters.whatsapp import FakeWhatsAppGateway, Media
from app.adapters.whatsapp_webhook import parse_webhook
from app.core.audit import append_audit
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.importer.service import approve_snapshot, prepare_import, save_draft
from app.models import (
    AppUser,
    AuditLog,
    Block,
    Booking,
    Handoff,
    PrivacyNotice,
    Tenant,
    TenantMember,
    TenantRoute,
    WhatsAppAccount,
)
from app.models.enums import BlockSource, MemberRole, TenantStatus
from app.workers.channel import seal_token
from app.workers.engine import ConversationEngine
from app.workers.handoffs import HandoffService
from app.workers.ingest import ingest_batch
from app.workers.pipeline import ResponsePipeline
from app.workers.processor import ConversationProcessor
from app.workers.queue import WorkQueue
from tests.factories import create_tenant, create_user
from tests.golden.runner import RecordingLLM

Sessions = async_sessionmaker[AsyncSession]

NOW: Final = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)  # terça, 12h em São Paulo
TODAY: Final = date(2026, 12, 8)
PROFILE: Final = {
    "office_address": "Av. Exemplo, 100 · Riviera de São Lourenço, Bertioga (fictício)",
    "business_hours": "Seg. a sáb., 9h às 18h",
    "contact_phone": "(13) 3000-0000",
    "creci": "J-00000",
    "service_region": "Bertioga e Riviera de São Lourenço",
}
"""Perfil institucional da bancada (fictício): a VPS tem o da imobiliária de verdade."""


class SwitchTranscriber:
    """Transcrição que o cenário liga e desliga (B15: áudio que não dá para transcrever)."""

    def __init__(self) -> None:
        self.fail, self.text = False, ""

    async def transcribe(self, audio: bytes, mime_type: str) -> str:
        if self.fail:
            raise TranscriptionError("falha simulada")
        return self.text or FakeTranscriber().text


@dataclass
class Turn:
    """O que aconteceu numa volta, lido do banco e do gateway."""

    sent_text: str
    reply: str
    payload: dict[str, Any] | None
    events: list[str]
    handoffs_open: int
    wall_ms: float
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def extraction(self) -> dict[str, Any] | None:
        return (self.payload or {}).get("extraction")

    @property
    def action(self) -> str | None:
        """Ação que de fato respondeu (`effective`, D078); a decidida se o registro for antigo."""
        decision = (self.payload or {}).get("decision") or {}
        return decision.get("effective") or decision.get("action")

    @property
    def handoff_reason(self) -> str | None:
        return (self.payload or {}).get("handoff")

    @property
    def cards(self) -> list[str]:
        search = (self.payload or {}).get("search") or {}
        return [str(r.get("code")) for r in search.get("results") or []]

    @property
    def totals(self) -> dict[str, int]:
        search = (self.payload or {}).get("search") or {}
        return {str(r["code"]): int(r["total_cents"]) for r in search.get("results") or []
                if "total_cents" in r}  # fmt: skip

    @property
    def llm_calls(self) -> list[dict[str, Any]]:
        return list((self.payload or {}).get("llm_calls") or [])

    @property
    def llm_ms(self) -> int:
        return sum(int(c.get("latency_ms") or 0) for c in self.llm_calls)

    @property
    def tokens(self) -> tuple[int, int]:
        calls = self.llm_calls
        return (sum(int(c.get("input_tokens") or 0) for c in calls),
                sum(int(c.get("output_tokens") or 0) for c in calls))  # fmt: skip


class Bancada:
    def __init__(self, app: Sessions, ops: Sessions, redis: Redis, keyring: Keyring) -> None:
        self.app, self.ops, self.redis, self.keyring = app, ops, redis, keyring
        self.gateway = FakeWhatsAppGateway(media={"audio-1": Media(b"ogg", "audio/ogg")})
        self.transcriber = SwitchTranscriber()
        self.queue = WorkQueue(redis)
        self.tenant_id: uuid.UUID | None = None
        self.pnid = f"PN{uuid.uuid4().hex[:10]}"
        self._persona = 0
        self._processor: ConversationProcessor | None = None
        self.llm: RecordingLLM | None = None

    # --- montagem -----------------------------------------------------------------------

    async def montar(self, workbook: bytes, llm: LLMClient) -> None:
        """Imobiliária com as três modalidades, perfil, número e a planilha aprovada."""
        tenant_id = await create_tenant(self.ops, "Lindo Imóveis Litoral (bancada)")
        user = await create_user(self.app)
        report = await prepare_import(workbook, today=TODAY, link_checker=FakeLinkChecker())
        if not report.ok:
            raise SystemExit(f"planilha com {len(report.errors)} erro(s) na importação")
        async with tenant_session(self.app, tenant_id, user_id=user) as session:
            session.add(TenantRoute(channel="whatsapp", external_id=self.pnid, tenant_id=tenant_id))
            session.add(WhatsAppAccount(
                tenant_id=tenant_id, phone_number_id=self.pnid, display_phone="+551330000000",
                access_token_enc=seal_token(self.keyring, tenant_id, "token-ficticio"),
            ))  # fmt: skip
            session.add(PrivacyNotice(tenant_id=tenant_id, version=1, content="Aviso",
                                      content_hash="0" * 64))  # fmt: skip
            snapshot = await save_draft(session, tenant_id=tenant_id, user_id=user, report=report,
                                        file_name="lindo-imoveis-litoral.xlsx")  # fmt: skip
            await approve_snapshot(session, tenant_id=tenant_id, snapshot_id=snapshot.id,
                                   user_id=user, now=NOW)  # fmt: skip
        async with self.ops() as session, session.begin():
            await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(
                status=TenantStatus.ACTIVE, modalities=["temporada", "locacao_anual", "venda"],
                institutional_profile=PROFILE, availability_updated_at=NOW,
                assistant_name="Lia", tone="formal",
            ))  # fmt: skip
        await self._corretor(tenant_id)
        self.tenant_id = tenant_id
        self.llm = RecordingLLM(llm)
        handoffs = HandoffService(sessions=self.app, gateway=self.gateway, keyring=self.keyring,
                                  mailer=FakeMailer(), clock=lambda: NOW)  # fmt: skip
        pipeline = ResponsePipeline(
            sessions=self.app, engine=ConversationEngine(self.llm), gateway=self.gateway,
            keyring=self.keyring, public_base_url="https://exemplo.invalid", handoffs=handoffs,
            clock=lambda: NOW,
        )  # fmt: skip
        self._processor = ConversationProcessor(
            sessions=self.app, queue=self.queue, gateway=self.gateway,
            transcriber=self.transcriber, keyring=self.keyring, handler=pipeline,
            members=handoffs, clock=lambda: NOW,
        )  # fmt: skip

    async def _corretor(self, tenant_id: uuid.UUID) -> None:
        """Um corretor na equipe (agenda de visitas, D085); sem WhatsApp, não recebe avisos."""
        user_id = uuid.uuid4()
        async with global_session(self.app) as session:
            session.add(AppUser(id=user_id, email=f"corretor-{user_id.hex[:8]}@exemplo.invalid",
                                display_name="Corretor da bancada"))  # fmt: skip
        async with tenant_session(self.app, tenant_id) as session:
            session.add(TenantMember(tenant_id=tenant_id, user_id=user_id,
                                     role=MemberRole.CORRETOR))  # fmt: skip

    async def agenda(self, *, ligada: bool) -> None:
        """Liga ou desliga a agenda de visitas; ao desligar, apaga os agendamentos do cenário
        (cada cenário começa com a agenda vazia)."""
        tenant_id = self._tenant()
        async with self.ops() as session, session.begin():
            await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(
                agenda_config={"enabled": ligada}
            ))  # fmt: skip
            if not ligada:
                await session.execute(delete(Booking).where(Booking.tenant_id == tenant_id))

    def nova_persona(self) -> str:
        """Telefone fictício novo (uma conversa limpa por cenário e repetição)."""
        self._persona += 1
        return f"551190000{self._persona:04d}"

    # --- banco (como o painel) ----------------------------------------------------------

    async def bloquear(self, code: str, start: date, end: date) -> None:
        tenant_id = self._tenant()
        async with tenant_session(self.app, tenant_id) as session:
            session.add(Block(tenant_id=tenant_id, property_code=code, start_date=start,
                              end_date=end, source=BlockSource.PANEL))  # fmt: skip
            await append_audit(session, tenant_id=tenant_id, event_type="block_added",
                               payload={"codigo": code, "via": "suite"})  # fmt: skip

    async def liberar(self, code: str | None = None) -> None:
        """Remove os bloqueios do painel (todos, ou só os do imóvel)."""
        tenant_id = self._tenant()
        async with tenant_session(self.app, tenant_id) as session:
            query = delete(Block).where(Block.source == BlockSource.PANEL)
            if code:
                query = query.where(Block.property_code == code)
            await session.execute(query)

    async def handoffs_abertos(self) -> int:
        async with tenant_session(self.app, self._tenant()) as session:
            return int(await session.scalar(select(func.count()).select_from(Handoff)) or 0)

    # --- conversa ------------------------------------------------------------------------

    def _payload(self, wa_id: str, kind: str, text: str | None, external: str) -> dict[str, Any]:
        item: dict[str, Any] = {"from": wa_id, "id": external,
                                "timestamp": str(int(NOW.timestamp())), "type": kind}  # fmt: skip
        if kind == "text":
            item["text"] = {"body": text or ""}
        elif kind == "audio":
            item["audio"] = {"id": "audio-1", "mime_type": "audio/ogg"}
        elif kind == "image":
            item["image"] = {"id": "img-1", "mime_type": "image/jpeg", **(
                {"caption": text} if text else {})}  # fmt: skip
        elif kind in {"sticker", "video", "document"}:
            item[kind] = {"id": f"{kind}-1", "mime_type": "application/octet-stream"}
        elif kind == "reaction":
            item["reaction"] = {"message_id": "wamid.x", "emoji": text or "👍"}
        else:  # "edit", "revoke" e outros que a Meta possa mandar
            item[kind] = {"text": text or ""}
        return {"object": "whatsapp_business_account", "entry": [{"id": "x", "changes": [{
            "field": "messages",
            "value": {"messaging_product": "whatsapp",
                      "metadata": {"display_phone_number": "551330000000",
                                   "phone_number_id": self.pnid},
                      "contacts": [{"wa_id": wa_id, "profile": {"name": "Cliente Teste"}}],
                      "messages": [item]},
        }]}]}  # fmt: skip

    async def enviar(self, wa_id: str, mensagens: Sequence[dict[str, Any]]) -> Turn:
        """Ingere uma ou mais mensagens (rajada) e processa a conversa uma vez."""
        tenant_id = self._tenant()
        sent_before = len(self.gateway.sent)
        seq_before = await self._last_seq(tenant_id)
        started = time.perf_counter()
        external = ""
        for msg in mensagens:
            external = str(msg.get("id") or f"wamid.s{uuid.uuid4().hex}")
            batch = parse_webhook(self._payload(wa_id, str(msg.get("tipo", "text")),
                                                msg.get("texto"), external))  # fmt: skip
            await ingest_batch(batch, sessions=self.app, queue=self.queue, now=NOW)
        conversation = await self._conversation_of(wa_id)
        if conversation is not None and self._processor is not None:
            await self._processor.process(tenant_id, conversation)
        wall_ms = (time.perf_counter() - started) * 1000
        replies = [m.body for m in self.gateway.sent[sent_before:] if m.to == wa_id]
        events, payload = await self._events_since(tenant_id, seq_before)
        return Turn(
            sent_text=" / ".join(str(m.get("texto") or f"[{m.get('tipo')}]") for m in mensagens),
            reply="\n\n".join(replies), payload=payload, events=events,
            handoffs_open=await self.handoffs_abertos(), wall_ms=wall_ms,
        )  # fmt: skip

    async def _conversation_of(self, wa_id: str) -> uuid.UUID | None:
        members: Any = await self.queue.redis.zrange("rd:debounce:due", 0, -1)
        tenant_id = str(self._tenant())
        for member in members:
            tenant, conversation = str(member).split(":")
            if tenant == tenant_id:
                await self.queue.redis.zrem("rd:debounce:due", member)
                return uuid.UUID(conversation)
        return None

    async def _last_seq(self, tenant_id: uuid.UUID) -> int:
        async with tenant_session(self.app, tenant_id) as session:
            return int(await session.scalar(select(func.max(AuditLog.seq))) or 0)

    async def _events_since(
        self, tenant_id: uuid.UUID, seq: int
    ) -> tuple[list[str], dict[str, Any] | None]:
        async with tenant_session(self.app, tenant_id) as session:
            rows = list(await session.scalars(
                select(AuditLog).where(AuditLog.seq > seq).order_by(AuditLog.seq)
            ))  # fmt: skip
        sent = [r for r in rows if r.event_type == "response_sent"]
        return [r.event_type for r in rows], (dict(sent[-1].payload) if sent else None)

    def _tenant(self) -> uuid.UUID:
        if self.tenant_id is None:
            raise RuntimeError("bancada não montada")
        return self.tenant_id


def utc(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)
