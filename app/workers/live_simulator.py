"""Simulador comercial do operador: conversa pelo pipeline real e leitura do "cérebro".

Cada mensagem entra pelo mesmo caminho do webhook (`ingest_for_tenant` → debounce → worker →
extração na IA → decisão e busca no código → cartões → `send_reply`). A resposta a um telefone
do simulador é gravada como `simulated`, sem chamada à Meta (`app/domain/simulation.py`).

O estado mostrado ao lado do celular vem só do banco, com RLS da imobiliária: mensagens,
estado da conversa, intenção, busca, passagens e a trilha (`audit_log`) da conversa.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.whatsapp_webhook import InboundMessage
from app.core.audit import append_audit
from app.core.config import TIMEZONE
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain import simulation as sim
from app.domain.modality import DEFAULT_MODALITIES, LISTING_MODALITIES, Modality, labels, normalize
from app.domain.notices import reason_label, summary_text
from app.domain.trace import EVENT_LABELS, summarize
from app.models import (
    AuditLog,
    Contact,
    Conversation,
    Handoff,
    Intent,
    Message,
    Property,
    SearchResult,
    Tenant,
    WhatsAppAccount,
)
from app.models.enums import Direction, MessageKind
from app.workers.handoffs import HandoffService
from app.workers.ingest import ingest_for_tenant
from app.workers.queue import WorkQueue

log = get_logger(__name__)

SIMULATOR_CHANNEL: Final = "simulador"
"""`phone_number_id` simbólico das mensagens de entrada (a rota é a imobiliária da sessão)."""
INBOUND_ID_PREFIX: Final = f"{sim.SIMULATED_ID_PREFIX}in."
POLL_TYPING_MS: Final = 2000
POLL_IDLE_MS: Final = 10000
MAX_MESSAGES: Final = 200
MAX_EVENTS: Final = 200
TIMELINE_SKIP: Final = frozenset({"delivery_status"})

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _hhmm(moment: datetime) -> str:
    return moment.astimezone(TIMEZONE).strftime("%H:%M")


def _when(moment: datetime) -> str:
    return moment.astimezone(TIMEZONE).strftime("%d/%m %H:%M")


class SimulatorError(Exception):
    """Mensagem pronta para a tela."""


@dataclass(frozen=True)
class TenantInfo:
    name: str
    problem: str | None
    """Por que o simulador não abre nesta imobiliária (`None`: pode usar)."""
    warning: str | None
    """Por que o assistente não vai responder agora (pausado, sombra, implantação)."""
    modalities: tuple[Modality, ...] = DEFAULT_MODALITIES
    """O que a imobiliária atende (D052): muda os cenários e a forma do preço."""

    @property
    def modality_labels(self) -> list[str]:
        return labels(self.modalities)


@dataclass(frozen=True)
class ChatMessage:
    inbound: bool
    text: str
    time: str
    status: str | None = None


@dataclass(frozen=True)
class TimelineEntry:
    time: str
    title: str
    kind: str
    details: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PropertyCard:
    code: str
    title: str
    neighborhood: str
    bedrooms: int | None
    price_label: str
    """Sempre preenchido: "Venda: R$ …", "Aluguel: R$ …/mês …" ou "Total: R$ … (N diárias)"."""
    capacity_label: str | None
    """"até N pessoas" só na temporada; `None` em venda e locação anual."""
    nightly: str | None


@dataclass(frozen=True)
class SearchView:
    when: str
    criteria: str
    properties: list[PropertyCard]


@dataclass(frozen=True)
class HandoffView:
    id: str
    when: str
    reason: str
    summary: str
    status: str
    status_label: str
    can_assume: bool


@dataclass(frozen=True)
class DecisionView:
    action: str
    explanation: str
    notes: list[str]


@dataclass
class SimulatorState:
    tenant: str
    warning: str | None
    persona: dict[str, str]
    typing: bool = False
    stalled: bool = False
    busy: bool = False
    messages: list[ChatMessage] = field(default_factory=list)
    facts: list[sim.Fact] = field(default_factory=list)
    required: list[str] = field(default_factory=list)
    intent: str | None = None
    decision: DecisionView | None = None
    search: SearchView | None = None
    handoffs: list[HandoffView] = field(default_factory=list)
    timeline: list[TimelineEntry] = field(default_factory=list)

    @property
    def poll_ms(self) -> int:
        return POLL_TYPING_MS if self.typing else POLL_IDLE_MS

    def as_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["poll_ms"] = self.poll_ms
        return data


class LiveSimulator:
    def __init__(
        self,
        *,
        sessions: async_sessionmaker[AsyncSession],
        queue: WorkQueue,
        clock: Clock = _utcnow,
    ) -> None:
        self.sessions, self.queue, self.clock = sessions, queue, clock

    # --- Imobiliária ---------------------------------------------------------------------

    async def tenant_info(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> TenantInfo:
        async with tenant_session(self.sessions, tenant_id, user_id=user_id) as session:
            tenant = await session.get(Tenant, tenant_id)
            if tenant is None:
                raise SimulatorError("Imobiliária não encontrada.")
            accounts = list(await session.scalars(select(WhatsAppAccount.is_test_number)))
        return TenantInfo(
            tenant.name,
            sim.eligibility_problem(is_demo=tenant.is_demo, accounts=accounts),
            sim.status_warning(tenant.status, tenant.paused_at is not None),
            normalize(tenant.modalities or ()),
        )

    async def _require_eligible(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> TenantInfo:
        info = await self.tenant_info(tenant_id, user_id)
        if info.problem:
            raise SimulatorError(info.problem)
        return info

    # --- Conversa ------------------------------------------------------------------------

    async def send(
        self, tenant_id: uuid.UUID, user_id: uuid.UUID, persona: sim.Persona, text: str
    ) -> None:
        text = sim.clean_text(text)
        if not text:
            raise SimulatorError("Escreva uma mensagem antes de enviar.")
        await self._require_eligible(tenant_id, user_id)
        now = self.clock()
        message = InboundMessage(
            phone_number_id=SIMULATOR_CHANNEL, external_id=f"{INBOUND_ID_PREFIX}{uuid.uuid4().hex}",
            wa_id=persona.wa_id, kind=MessageKind.TEXT, timestamp=now, text=text,
        )  # fmt: skip
        result = await ingest_for_tenant(
            message, tenant_id=tenant_id, sessions=self.sessions, queue=self.queue, now=now
        )
        if result.silenced:
            log.info("simulador_limite_anti_abuso")

    async def reset(self, tenant_id: uuid.UUID, user_id: uuid.UUID, persona: sim.Persona) -> int:
        """Apaga contato, conversas, mensagens, intenções, buscas e passagens deste telefone de
        teste (em cascata). Catálogo, tarifas, número e rotas não são tocados. A trilha
        (`audit_log`) é imutável: os eventos ficam, e o recomeço é registrado nela."""
        await self._require_eligible(tenant_id, user_id)
        async with tenant_session(self.sessions, tenant_id, user_id=user_id) as session:
            if sim.busy(await self._oldest_pending(session, persona), self.clock()):
                raise SimulatorError(
                    "O assistente ainda está respondendo. Aguarde a resposta para recomeçar."
                )
            deleted = await session.scalars(
                delete(Contact).where(Contact.phone_e164 == persona.phone).returning(Contact.id)
            )
            removed = len(deleted.all())
            await append_audit(
                session, tenant_id=tenant_id, event_type="simulator_reset",
                payload={"user_id": str(user_id), "persona": persona.number,
                         "contacts": removed},
            )  # fmt: skip
        log.info("simulador_conversa_recomecada", persona=persona.number)
        return removed

    async def assume(
        self, tenant_id: uuid.UUID, user_id: uuid.UUID, persona: sim.Persona,
        handoff_id: uuid.UUID, handoffs: HandoffService,
    ) -> None:  # fmt: skip
        """Assume, como corretor, uma passagem desta conversa de teste (mesmo serviço do painel:
        a conversa fica com humano e o assistente para de responder esse telefone)."""
        await self._require_eligible(tenant_id, user_id)
        async with tenant_session(self.sessions, tenant_id, user_id=user_id) as session:
            phone = await session.scalar(
                select(Contact.phone_e164)
                .join(Conversation, Conversation.contact_id == Contact.id)
                .join(Handoff, Handoff.conversation_id == Conversation.id)
                .where(Handoff.id == handoff_id)
            )
        if phone != persona.phone:
            raise SimulatorError("Passagem não encontrada nesta conversa de teste.")
        await handoffs.assume(tenant_id, handoff_id, user_id, via="panel")

    @staticmethod
    async def _oldest_pending(session: AsyncSession, persona: sim.Persona) -> datetime | None:
        return await oldest_pending(session, persona.phone)

    # --- Estado ao vivo --------------------------------------------------------------------

    async def state(
        self, tenant_id: uuid.UUID, user_id: uuid.UUID, persona: sim.Persona
    ) -> SimulatorState:
        info = await self._require_eligible(tenant_id, user_id)
        state = SimulatorState(
            info.name, info.warning,
            {"phone": persona.phone, "display": persona.display, "label": persona.label},
        )  # fmt: skip
        async with tenant_session(self.sessions, tenant_id, user_id=user_id) as session:
            return await read_conversation(session, state, persona.phone, self.clock())

    @staticmethod
    async def _messages(session: AsyncSession, conversation_id: uuid.UUID) -> list[ChatMessage]:
        rows = await session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at)
            .limit(MAX_MESSAGES)
        )
        return [
            ChatMessage(
                m.direction == Direction.INBOUND,
                m.body or m.transcript or f"[{m.kind}]",
                _hhmm(m.created_at),
                sim.DELIVERY_LABEL if m.delivery_status == sim.SIMULATED_STATUS else None,
            )
            for m in rows
        ]

    @staticmethod
    async def _intent(session: AsyncSession, conversation_id: uuid.UUID) -> str | None:
        payload = await session.scalar(
            select(Intent.payload)
            .where(Intent.conversation_id == conversation_id)
            .order_by(Intent.created_at.desc())
            .limit(1)
        )
        if not payload:
            return None
        return sim.INTENT_LABELS.get(str(payload.get("intent")), str(payload.get("intent")))

    @staticmethod
    async def _events(session: AsyncSession, conversation_id: uuid.UUID) -> list[AuditLog]:
        rows = await session.scalars(
            select(AuditLog)
            .where(AuditLog.conversation_id == conversation_id)
            .order_by(AuditLog.seq.desc())
            .limit(MAX_EVENTS)
        )
        return list(reversed(list(rows)))

    @staticmethod
    async def _search(session: AsyncSession, conversation_id: uuid.UUID) -> SearchView | None:
        found = await session.scalar(
            select(SearchResult)
            .where(SearchResult.conversation_id == conversation_id)
            .order_by(SearchResult.created_at.desc())
            .limit(1)
        )
        if found is None:
            return None
        results = [r for r in found.results if isinstance(r, dict) and r.get("code")]
        codes = [str(r["code"]) for r in results]
        properties = {
            p.code: p
            for p in await session.scalars(
                select(Property).where(
                    Property.snapshot_id == found.snapshot_id, Property.code.in_(codes)
                )
            )
        }
        query = found.query or {}
        cards = [_card(result, properties.get(str(result["code"])), query) for result in results]
        return SearchView(_when(found.created_at), sim.search_criteria(query), cards)

    @staticmethod
    async def _handoffs(session: AsyncSession, conversation_id: uuid.UUID) -> list[HandoffView]:
        rows = await session.scalars(
            select(Handoff)
            .where(Handoff.conversation_id == conversation_id)
            .order_by(Handoff.created_at.desc())
        )
        return [
            HandoffView(
                id=str(h.id),
                when=_when(h.created_at),
                reason=reason_label(h.reason),
                summary=summary_text(h.summary),
                status=h.status,
                status_label=sim.HANDOFF_STATUS_LABELS.get(h.status, h.status),
                can_assume=h.status == "open",
            )
            for h in rows
        ]


async def oldest_pending(session: AsyncSession, phone: str) -> datetime | None:
    """Mensagem mais antiga deste telefone que o worker ainda não tratou."""
    oldest: datetime | None = await session.scalar(
        select(func.min(Message.created_at))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(Contact, Contact.id == Conversation.contact_id)
        .where(
            Contact.phone_e164 == phone,
            Message.direction == Direction.INBOUND,
            Message.processed_at.is_(None),
        )
    )
    return oldest


async def read_conversation(
    session: AsyncSession, state: SimulatorState, phone: str, now: datetime
) -> SimulatorState:
    """Preenche `state` com a última conversa deste telefone, lida só do banco (sessão RLS da
    imobiliária): mensagens, pedido, decisão, busca, passagens e trilha. Serve à Demonstração
    ao Vivo e ao painel "O que o assistente anotou" do test-drive (D106)."""
    conversation = await session.scalar(
        select(Conversation)
        .join(Contact, Contact.id == Conversation.contact_id)
        .where(Contact.phone_e164 == phone)
        .order_by(Conversation.created_at.desc())
        .limit(1)
    )
    if conversation is None:
        state.facts = sim.slot_facts({})
        return state
    oldest = await oldest_pending(session, phone)
    typing = sim.typing_state(oldest, now)
    state.typing, state.stalled, state.busy = typing.typing, typing.stalled, sim.busy(oldest, now)
    if conversation.muted_until is not None and conversation.muted_until > now:
        state.warning = sim.HUMAN_WARNING
    slots = (conversation.state_json or {}).get("slots") or {}
    state.facts, state.required = sim.slot_facts(slots), sim.required_labels(slots)
    state.messages = await LiveSimulator._messages(session, conversation.id)
    state.intent = await LiveSimulator._intent(session, conversation.id)
    events = await LiveSimulator._events(session, conversation.id)
    state.decision = _decision(events)
    state.facts = sim.with_refused_modality(state.facts, _last_decision(events))
    state.facts += sim.focus_facts(conversation.state_json or {})
    state.timeline = [_timeline_entry(e) for e in events if e.event_type not in TIMELINE_SKIP]
    state.search = await LiveSimulator._search(session, conversation.id)
    state.handoffs = await LiveSimulator._handoffs(session, conversation.id)
    return state


def _card(result: dict[str, Any], prop: Property | None, query: dict[str, Any]) -> PropertyCard:
    """Cartão do bloco 2 no formato de preço da modalidade buscada."""
    modality = query.get("modality") or "temporada"
    nightly = None
    if modality not in LISTING_MODALITIES:
        total = int(result.get("total_cents") or 0)
        nightly = sim.nightly_reference(total, query.get("check_in"), query.get("check_out"))
    return PropertyCard(
        code=str(result["code"]),
        title=prop.title if prop else "(imóvel fora da versão atual)",
        neighborhood=(prop.neighborhood or "—") if prop else "—",
        bedrooms=prop.bedrooms if prop else None,
        price_label=sim.price_label(modality, result, query),
        capacity_label=sim.capacity_label(modality, prop.max_guests if prop else None),
        nightly=nightly,
    )


def _last_decision(events: list[AuditLog]) -> dict[str, Any]:
    last = next((e for e in reversed(events) if e.event_type == "response_sent"), None)
    return dict((last.payload or {}).get("decision") or {}) if last else {}


def _decision(events: list[AuditLog]) -> DecisionView | None:
    last = next((e for e in reversed(events) if e.event_type == "response_sent"), None)
    if last is None:
        return None
    payload = last.payload or {}
    action = str((payload.get("decision") or {}).get("action") or "")
    notes = [n for n in (sim.validator_note(payload), sim.ai_note(payload)) if n]
    return DecisionView(
        sim.ACTION_LABELS.get(action, "Sem decisão (extração recusada)"),
        sim.decision_explanation(payload),
        notes,
    )


def _timeline_entry(event: AuditLog) -> TimelineEntry:
    payload = event.payload or {}
    time = _hhmm(event.created_at)
    if event.event_type == "message_received":
        return TimelineEntry(time, "Mensagem do cliente recebida", "guest")
    if event.event_type == "response_sent":
        details = [
            *sim.extraction_summary(payload.get("extraction")),
            sim.decision_explanation(payload),
            *([f"Imóvel em foco: {payload['active_listing_code']}"]
              if payload.get("active_listing_code") else []),
            *(["Cardápio apresentado"] if payload.get("menu_presented") else []),
            *([f"Opção escolhida: {payload['menu_choice']}"]
              if payload.get("menu_choice") else []),
            *[n for n in (sim.validator_note(payload), sim.ai_note(payload)) if n],
        ]  # fmt: skip
        title = (
            "Resposta gravada (simulada, sem envio)"
            if payload.get("simulated")
            else ("Resposta enviada")
        )
        return TimelineEntry(time, title, "decision", details)
    title = EVENT_LABELS.get(event.event_type, event.event_type)
    details = sim.event_details(event.event_type, payload, summarize(event.event_type, payload))
    kind = "handoff" if event.event_type.startswith("handoff") else "system"
    return TimelineEntry(time, title, kind, details)
