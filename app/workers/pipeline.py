"""Pipeline de resposta ligado ao banco (SPEC, seção 3, passos 5 a 11).

Implementa o `BatchHandler` do processador: carrega o contexto da conversa,
chama o motor, envia a resposta (ou só registra, no modo sombra) e grava estado,
intenção, resultado da busca, passagem ao corretor e trilha de auditoria.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.telegram import TelegramGateway
from app.adapters.whatsapp import WhatsAppGateway
from app.core import app_events
from app.core.audit import append_audit
from app.core.config import TIMEZONE
from app.core.crypto import Keyring
from app.core.logging import get_logger
from app.core.masking import mask_pii
from app.core.rls import tenant_session
from app.domain import activity, callback, proposal
from app.domain.callback import returns_here
from app.domain.catalog import BlockData, RateData
from app.domain.decision import HandoffReason
from app.domain.decision_ledger import DecisionRecord, build_record
from app.domain.extraction import SCHEMA_VERSION
from app.domain.institutional import profile_from
from app.domain.modality import normalize, stocked
from app.domain.prompts import HistoryItem
from app.domain.search import is_data_stale
from app.domain.simulation import is_simulated_phone
from app.domain.state import ConversationState, load_state
from app.models import (
    Block,
    Contact,
    Conversation,
    DataSnapshot,
    Handoff,
    Intent,
    Message,
    PrivacyNotice,
    Property,
    Proposal,
    Rate,
    SearchResult,
    Tenant,
)
from app.models.enums import Direction, HandoffStatus, TenantStatus
from app.services.guardrails_entrada import EVENTO_AUDITORIA
from app.workers import agenda
from app.workers.calendar_sync import CalendarSync
from app.workers.engine import (
    Catalog,
    ConversationEngine,
    HandoffPlan,
    TurnContext,
    TurnResult,
)
from app.workers.handoffs import HandoffService, hours_of
from app.workers.processor import InboundBatch, TurnSupersededError
from app.workers.responder import send_reply

HISTORY_LIMIT: Final = 10
log = get_logger(__name__)

_GENERIC_HANDOFF_REASONS: Final = frozenset({HandoffReason.HUMAN, HandoffReason.CLARIFICATION})
"""Motivos que não trazem pedido novo: com qualquer passagem aberta, não abrem outra (D078)."""

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


_RATE_FIELDS: Final = tuple(RateData.__dataclass_fields__)


COALESCE_WINDOW: Final = timedelta(seconds=90)
"""Até quanto tempo depois da 1ª mensagem do lote uma mensagem nova ainda adia a resposta."""


def privacy_url(public_base_url: str, slug: str, version: int | None) -> str:
    suffix = f"/v{version}" if version else ""
    return f"{public_base_url}/privacidade/{slug}{suffix}"


async def build_turn_context(
    session: AsyncSession,
    tenant: Tenant,
    *,
    now: datetime,
    public_base_url: str,
    state: ConversationState,
    history: list[HistoryItem],
    new_text: str | None,
    first_response: bool,
    audio_not_understood: bool = False,
    conversation_id: uuid.UUID | None = None,
) -> TurnContext:
    """Tudo o que o motor precisa para uma vez da conversa (WhatsApp e simulador do painel)."""
    notice_version = await session.scalar(
        select(PrivacyNotice.version).order_by(PrivacyNotice.version.desc()).limit(1)
    )
    hours = hours_of(tenant)
    catalog = await load_catalog(session, tenant)
    enabled = normalize(tenant.modalities or ())
    offered = {m for p in catalog.properties for m in p.modalities} if catalog else set()
    return TurnContext(
        today=now.astimezone(TIMEZONE).date(),
        tenant_name=tenant.name,
        assistant_name=tenant.assistant_name,
        tone=tenant.tone,
        privacy_url=privacy_url(public_base_url, tenant.slug, notice_version),
        first_response=first_response,
        state=state,
        history=history,
        new_text=new_text,
        catalog=catalog,
        data_fresh=not is_data_stale(tenant.availability_updated_at, now),
        audio_not_understood=audio_not_understood,
        brokers_back=None if hours.is_open(now) else hours.describe_next_opening(now),
        in_business_hours=hours.is_open(now) and activity.is_business_hours(now),
        # D079: só as modalidades com imóvel no catálogo; as outras dizem que não há opções.
        modalities=stocked(enabled, offered) if catalog and catalog.properties else enabled,
        institutional_profile=profile_from(tenant.institutional_profile),
        menu_config=dict(tenant.menu_config or {}),
        handoff_open=await _has_open_handoff(session, conversation_id),
        returns_here=returns_here(await _contact_channel(session, conversation_id)),
        callback_known=await _callback_known(session, conversation_id),
    )


async def _contact_channel(session: AsyncSession, conversation_id: uuid.UUID | None) -> str | None:
    """Canal do cliente da conversa; `None` sem conversa (simulador do painel)."""
    if conversation_id is None:
        return None
    channel: str | None = await session.scalar(
        select(Contact.channel)
        .join(Conversation, Conversation.contact_id == Contact.id)
        .where(Conversation.id == conversation_id)
    )
    return channel


async def _callback_known(session: AsyncSession, conversation_id: uuid.UUID | None) -> bool:
    """Alguma passagem desta conversa já tem o contato de retorno (D083)."""
    if conversation_id is None:
        return False
    found = await session.scalar(
        select(Handoff.id)
        .where(Handoff.conversation_id == conversation_id, Handoff.callback_phone.is_not(None))
        .limit(1)
    )
    return found is not None


async def _has_open_handoff(session: AsyncSession, conversation_id: uuid.UUID | None) -> bool:
    """Passagem aberta ou assumida nesta conversa (D080): o motor responde acompanhamento."""
    if conversation_id is None:
        return False
    found = await session.scalar(
        select(Handoff.id)
        .where(
            Handoff.conversation_id == conversation_id,
            Handoff.status.in_((HandoffStatus.OPEN, HandoffStatus.ASSUMED)),
        )
        .limit(1)
    )
    return found is not None


async def load_catalog(session: AsyncSession, tenant: Tenant) -> Catalog | None:
    """Versão aprovada em uso + bloqueios atuais; `None` sem dados aprovados."""
    if tenant.active_snapshot_id is None:
        return None
    snapshot = await session.get(DataSnapshot, tenant.active_snapshot_id)
    if snapshot is None:
        return None
    properties = (
        await session.execute(select(Property).where(Property.snapshot_id == snapshot.id))
    ).scalars()
    rates = (await session.execute(select(Rate).where(Rate.snapshot_id == snapshot.id))).scalars()
    blocks = (await session.execute(select(Block))).scalars()
    return Catalog(
        snapshot_hash=snapshot.content_hash,
        properties=[p.to_data() for p in properties],
        rates=[RateData(**{f: getattr(r, f) for f in _RATE_FIELDS}) for r in rates],
        blocks=[BlockData(b.property_code, b.start_date, b.end_date) for b in blocks],
        rules=dict(snapshot.rules or {}),
    )


def listing_results(result: TurnResult) -> list[dict[str, Any]]:
    """Venda/locação anual: o preço mostrado e os encargos, como estavam no cadastro."""
    if result.listing is None:
        return []
    return [
        {"code": o.property.code, "price_cents": o.price_cents,
         "condo_fee_cents": o.property.condo_fee_cents, "iptu_cents": o.property.iptu_cents,
         **({"within_margin": True} if o.within_margin else {})}
        for o in result.listing.offers
    ]  # fmt: skip


def search_rows(result: TurnResult) -> list[dict[str, Any]] | None:
    """Linhas de `search_result` (temporada: total da estadia; demais: preço do cadastro)."""
    if result.search is not None:
        return [
            {"code": o.property.code, "total_cents": o.quote.total_cents}
            for o in result.search.offers
        ]
    if result.listing is not None:
        return listing_results(result)
    return None


PROMPT_VERSION: Final = f"extracao-v{SCHEMA_VERSION}"
"""Versão do esquema da extração, que acompanha o prompt do extrator."""


def decision_record(
    loaded: _Loaded, result: TurnResult, payload: dict[str, Any]
) -> DecisionRecord | None:
    """Linha do livro de decisões (D123) a partir do que o turno já decidiu. Só lê; se algo
    inesperado acontecer aqui, o turno segue sem a linha (fail-open)."""
    try:
        catalog = loaded.context.catalog
        codes = [row["code"] for row in search_rows(result) or []]
        if result.state.active_listing_code:
            codes.append(result.state.active_listing_code)
        return build_record(
            correlation_id=loaded.context.trace_id or str(uuid.uuid4()),
            is_test_drive=loaded.simulated,
            catalog_hash=catalog.snapshot_hash if catalog else None,
            intent=(result.extraction or {}).get("intent") or result.telemetry_intent,
            rule_applied=payload["decision"]["effective"], validator=result.validator,
            handoff_reason=result.handoff.reason if result.handoff else None,
            llm_calls=result.llm_calls, prompt_version=PROMPT_VERSION, property_codes=codes,
            llm_unavailable=result.llm_unavailable, llm_cost_cap=result.llm_cost_cap,
            snapshot_id=loaded.snapshot_id,
            business_event=proposal.EVENT if result.offer else None,
            business_hours=loaded.context.in_business_hours,
        )  # fmt: skip
    except Exception as exc:
        log.warning("decision_ledger_registro_falhou", error_type=type(exc).__name__)
        return None


@dataclass(frozen=True)
class _Loaded:
    context: TurnContext
    tenant_status: str
    snapshot_id: uuid.UUID | None
    simulated: bool = False
    """Telefone do simulador ou do test-drive (D106): o livro de decisões separa do real."""


async def _inbound_before(
    session: AsyncSession, conversation_id: uuid.UUID, batch_ids: set[uuid.UUID]
) -> int:
    """D139: mensagens do cliente já recebidas na conversa, fora o lote deste turno (idade da
    sessão para a guarda de entrada; no chat da ficha web, os turnos da sessão)."""
    total = await session.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.direction == Direction.INBOUND,
            Message.id.not_in(batch_ids),
        )
    )
    return int(total or 0)


class ResponsePipeline:
    def __init__(
        self,
        *,
        sessions: async_sessionmaker[AsyncSession],
        engine: ConversationEngine,
        gateway: WhatsAppGateway,
        keyring: Keyring,
        public_base_url: str,
        handoffs: HandoffService | None = None,
        clock: Clock = _utcnow,
        telegram: TelegramGateway | None = None,
    ) -> None:
        self.sessions, self.engine, self.gateway, self.keyring = sessions, engine, gateway, keyring
        self.telegram = telegram
        self.public_base_url = public_base_url.rstrip("/")
        self.handoffs = handoffs
        self.clock = clock

    async def handle(self, batch: InboundBatch) -> DecisionRecord | None:
        loaded = await self._load(batch)
        result = await self.engine.run(loaded.context)
        await self._audit_inbound(batch, result)
        payload = self._audit_payload(loaded, result)
        # Ids internos das mensagens do lote (sem texto): ligam a resposta ao que o hóspede disse.
        payload["inbound_message_ids"] = [str(m.id) for m in batch.messages]
        catalog = loaded.context.catalog
        if await self._superseded(batch):
            raise TurnSupersededError
        if loaded.tenant_status == TenantStatus.SHADOW:
            await self._record_shadow(batch, result, payload)
        else:
            await send_reply(
                self.sessions, self.gateway, self.keyring,
                tenant_id=batch.tenant_id, conversation_id=batch.conversation_id,
                text=result.text, event_type="response_sent", audit_payload=payload,
                snapshot_hash=catalog.snapshot_hash if catalog else None,
                now=self.clock(), telegram=self.telegram,
            )  # fmt: skip
        shadow = loaded.tenant_status == TenantStatus.SHADOW
        # Em sombra o hóspede é atendido pela equipe: a passagem que o assistente faria fica
        # só no registro (`payload.handoff`), sem passagem real nem aviso ao corretor.
        handoff_id = await self._persist(batch, loaded, result, create_handoff=not shadow)
        await self._link_booking(batch, result, handoff_id)
        if handoff_id is not None and self.handoffs is not None:
            await self.handoffs.dispatch_new(batch.tenant_id, handoff_id)
        return decision_record(loaded, result, payload)

    async def _link_booking(
        self, batch: InboundBatch, result: TurnResult, handoff_id: uuid.UUID | None
    ) -> None:
        """Pré-agendamento desta volta (D085) → passagem que o corretor confirma: a criada
        agora ou, se já havia uma de visita aberta, essa."""
        booking = result.handoff.summary.get("pre_agendamento_id") if result.handoff else None
        if not booking:
            return
        rehold = handoff_id is None
        if handoff_id is None:
            async with tenant_session(self.sessions, batch.tenant_id) as session:
                handoff_id = await session.scalar(
                    select(Handoff.id).where(
                        Handoff.conversation_id == batch.conversation_id,
                        Handoff.reason == HandoffReason.VISIT,
                        Handoff.status.in_((HandoffStatus.OPEN, HandoffStatus.ASSUMED)),
                    ).order_by(Handoff.created_at.desc()).limit(1)
                )  # fmt: skip
        if handoff_id is not None:
            await agenda.link_handoff(
                self.sessions, batch.tenant_id, uuid.UUID(str(booking)), handoff_id
            )
            visits = self.handoffs.visits if self.handoffs is not None else None
            if rehold and visits is not None:  # nova escolha depois de recusa (D089)
                await visits.notify_rehold(batch.tenant_id, handoff_id, uuid.UUID(str(booking)))

    async def _superseded(self, batch: InboundBatch) -> bool:
        """Mensagem nova do hóspede chegou enquanto a IA pensava? Então esta resposta está
        velha (D062). Só até `COALESCE_WINDOW` desde a 1ª mensagem do lote: quem escreve sem
        parar ainda recebe resposta."""
        ids = [m.id for m in batch.messages]
        async with tenant_session(self.sessions, batch.tenant_id) as session:
            first = (
                select(func.min(Message.created_at)).where(Message.id.in_(ids)).scalar_subquery()
            )
            newer = await session.scalar(
                select(
                    exists().where(
                        Message.conversation_id == batch.conversation_id,
                        Message.direction == Direction.INBOUND,
                        Message.processed_at.is_(None),
                        Message.id.not_in(ids),
                    )
                ).where(func.now() - first < COALESCE_WINDOW)
            )
        return bool(newer)

    async def _load(self, batch: InboundBatch) -> _Loaded:
        now = self.clock()
        async with tenant_session(self.sessions, batch.tenant_id) as session:
            tenant = await session.get(Tenant, batch.tenant_id)
            conversation = await session.get(Conversation, batch.conversation_id)
            if tenant is None or conversation is None:
                raise LookupError("conversa não encontrada")
            batch_ids = {m.id for m in batch.messages}
            recent = (
                await session.execute(
                    select(Message)
                    .where(Message.conversation_id == conversation.id)
                    .order_by(Message.created_at.desc())
                    .limit(HISTORY_LIMIT + len(batch_ids))
                )
            ).scalars()
            history = [
                HistoryItem(m.direction == Direction.INBOUND, m.body or m.transcript or "")
                for m in reversed(list(recent))
                if m.id not in batch_ids and (m.body or m.transcript)
            ][-HISTORY_LIMIT:]
            context = await build_turn_context(
                session, tenant, now=now, public_base_url=self.public_base_url,
                state=load_state(conversation.state_json), history=history,
                new_text=batch.combined_text or None,
                first_response=conversation.first_response_at is None,
                conversation_id=conversation.id,
                audio_not_understood=any(m.transcription_failed for m in batch.messages),
            )  # fmt: skip
            contact = await session.get(Contact, conversation.contact_id)
            simulated = contact is not None and is_simulated_phone(contact.phone_e164)
            context = replace(
                context, tenant_id=tenant.id, trace_id=str(uuid.uuid4()),
                channel=contact.channel if contact is not None else None,
                session_age_turns=await _inbound_before(session, conversation.id, batch_ids),
            )  # fmt: skip
            if (
                agenda.enabled(tenant.agenda_config)
                and tenant.status != TenantStatus.SHADOW
                and not simulated
            ):
                # D085: em sombra nada é reservado de verdade; segue a passagem de sempre.
                # D106: telefone simulado (simulador, test-drive) não segura horário real.
                context = replace(context, agenda=agenda.ServiceAgenda(
                    self.sessions, tenant.id, conversation.id, now, self._agenda_sync()
                ))  # fmt: skip
            return _Loaded(context, tenant.status, tenant.active_snapshot_id, simulated)

    async def _audit_inbound(self, batch: InboundBatch, result: TurnResult) -> None:
        """D138: a guarda de entrada achou injeção em `enforce` → trilha `injecao_descartada`
        (vocabulário fechado, sem texto). Não bloqueia: o turno segue igual."""
        entrada = result.entrada
        if entrada is None or not entrada.auditar:
            return
        async with tenant_session(self.sessions, batch.tenant_id) as session:
            await append_audit(
                session, tenant_id=batch.tenant_id, event_type=EVENTO_AUDITORIA,
                payload=dict(entrada.payload_auditoria), conversation_id=batch.conversation_id,
            )  # fmt: skip

    def _agenda_sync(self) -> CalendarSync | None:
        """Agenda externa dos corretores (D089), quando o serviço de visitas está montado."""
        visits = self.handoffs.visits if self.handoffs is not None else None
        return visits.calendars if visits is not None else None

    @staticmethod
    def _audit_payload(loaded: _Loaded, result: TurnResult) -> dict[str, Any]:
        """SPEC, seção 7, item 9: hash do snapshot, extração, busca, texto final, validador."""
        search: dict[str, Any] | None = None
        if result.search is not None:
            search = {
                "query": result.search_query,
                "data_stale": result.search.data_stale,
                "over_budget": result.search.over_budget,
                "results": [
                    {
                        "code": o.property.code,
                        "total_cents": o.quote.total_cents,
                        "flags": sorted(str(f) for f in o.quote.flags),
                    }
                    for o in result.search.offers
                ],
            }
        if result.listing is not None:
            search = {
                "query": result.search_query,
                "modality": str(result.listing.modality),
                "over_budget": result.listing.over_budget,
                "results": listing_results(result),
            }
        decision = result.decision
        return {
            "extraction": result.extraction,
            "decision": {
                "action": str(decision.action) if decision else None,
                # D078: o que de fato respondeu (a cotação focada passa por cima da ação decidida).
                "effective": "quote"
                if result.focused_quote
                else (str(decision.action) if decision else None),
                "reason": str(decision.reason) if decision and decision.reason else None,
                "missing": list(decision.missing) if decision else [],
                **(
                    {"requested_modality": str(decision.requested_modality)}
                    if decision and decision.requested_modality
                    else {}
                ),
            },
            "search": search,
            "validator": result.validator,
            "handoff": result.handoff.reason if result.handoff else None,
            "llm_unavailable": result.llm_unavailable,
            "llm_cost_cap": result.llm_cost_cap,
            "active_listing_code": result.state.active_listing_code,  # imóvel em foco (D056)
            "llm_calls": result.llm_calls,
            # Fallback de recusa acionado: qual modelo recusou e qual respondeu (pedido do time).
            "llm_refusal_fallback": [
                {"from": c["fallback_from"], "to": c["model"], "purpose": c["purpose"]}
                for c in result.refusal_fallbacks
            ]
            or None,
            "first_response": loaded.context.first_response,
            # D064: navegação pelo cardápio numérico (rastreabilidade e painel do operador).
            "menu_presented": result.state.menu_presented,
            "menu_choice": result.menu_choice,
            "menu_fallback": result.menu_fallback,
        }

    async def _record_shadow(
        self, batch: InboundBatch, result: TurnResult, payload: dict[str, Any]
    ) -> None:
        """Modo sombra (SPEC, seção 11): grava a resposta que daria, sem enviar."""
        async with tenant_session(self.sessions, batch.tenant_id) as session:
            await append_audit(
                session,
                tenant_id=batch.tenant_id,
                conversation_id=batch.conversation_id,
                event_type="shadow_response",
                snapshot_hash=None,
                payload={**payload, "text": result.text},
            )
        log.info("resposta_sombra_registrada")

    @staticmethod
    async def _open_handoff(session: AsyncSession, conversation_id: uuid.UUID, reason: str) -> bool:
        """Já existe passagem aberta ou assumida que cobre esta: qualquer uma, para motivo
        genérico ("alô?", "quero um corretor"); a do mesmo motivo, para pedido específico."""
        query = select(Handoff.id).where(
            Handoff.conversation_id == conversation_id,
            Handoff.status.in_((HandoffStatus.OPEN, HandoffStatus.ASSUMED)),
        )
        if reason not in _GENERIC_HANDOFF_REASONS:
            query = query.where(Handoff.reason == reason)
        found = await session.scalar(query.limit(1))
        return found is not None

    async def _store_callback(self, session: AsyncSession, batch: InboundBatch, phone: str) -> None:
        """Contato de retorno (D083) na passagem mais recente da conversa. A trilha imutável
        registra o fato e a finalidade, nunca o número (que precisa poder ser apagado)."""
        handoff = await session.scalar(
            select(Handoff)
            .where(Handoff.conversation_id == batch.conversation_id)
            .order_by(Handoff.created_at.desc())
            .limit(1)
            .with_for_update()
        )
        if handoff is None:
            log.warning("contato_de_retorno_sem_passagem")
            return
        handoff.callback_phone, handoff.callback_phone_at = phone, self.clock()
        await append_audit(
            session, tenant_id=batch.tenant_id, conversation_id=batch.conversation_id,
            event_type="handoff_callback_contact",
            payload={"handoff_id": str(handoff.id), "purpose": callback.PURPOSE},
        )  # fmt: skip

    async def _persist(
        self, batch: InboundBatch, loaded: _Loaded, result: TurnResult, *, create_handoff: bool
    ) -> uuid.UUID | None:
        """Grava estado, intenção, busca e passagem; devolve o id da passagem criada."""
        async with tenant_session(self.sessions, batch.tenant_id) as session:
            await session.execute(
                update(Conversation)
                .where(Conversation.id == batch.conversation_id)
                .values(state_json=result.state.to_json())
            )
            if result.extraction is not None:
                session.add(
                    Intent(
                        tenant_id=batch.tenant_id,
                        conversation_id=batch.conversation_id,
                        schema_version=SCHEMA_VERSION,
                        payload=result.extraction,
                    )
                )
            stored = search_rows(result)
            if stored is not None and loaded.snapshot_id is not None:
                session.add(
                    SearchResult(
                        tenant_id=batch.tenant_id,
                        conversation_id=batch.conversation_id,
                        snapshot_id=loaded.snapshot_id,
                        query=result.search_query or {},
                        results=stored,
                    )
                )
            if result.callback_phone is not None and create_handoff:
                await self._store_callback(session, batch, result.callback_phone)
            if result.handoff is None or not create_handoff:
                return None
            handoff_id = await self._create_handoff(session, batch, result.handoff)
            if result.offer is not None and not loaded.simulated:
                row = self._proposal(batch, loaded, result, result.offer, handoff_id)
                # Mesmo instante que decidiu o horário comercial da proposta.
                row.created_at = self.clock()
                session.add(row)
            return handoff_id

    @staticmethod
    def _proposal(
        batch: InboundBatch,
        loaded: _Loaded,
        result: TurnResult,
        offer: proposal.Offer,
        handoff_id: uuid.UUID | None,
    ) -> Proposal:
        """Ficha da Proposta (D129): intenção não vinculante; trecho mascarado, sem contato."""
        return Proposal(
            tenant_id=batch.tenant_id, conversation_id=batch.conversation_id,
            handoff_id=handoff_id, property_ref=result.offer_ref, kind=offer.kind.value,
            amount_cents=offer.amount_cents, conditions=[c.value for c in offer.conditions],
            excerpt=proposal.excerpt(mask_pii(batch.combined_text or "")),
            in_business_hours=loaded.context.in_business_hours,
            template_version=proposal.TEMPLATE_VERSION,
        )  # fmt: skip

    async def _create_handoff(
        self, session: AsyncSession, batch: InboundBatch, plan: HandoffPlan
    ) -> uuid.UUID | None:
        if await self._open_handoff(session, batch.conversation_id, str(plan.reason)):
            # D078 (suíte A15): "alô?", "tem alguém aí?" com a passagem já aberta não abrem
            # outra nem avisam o corretor de novo; a conversa já está na fila dele. Motivo
            # novo (visita depois de financiamento) abre outra: é pedido diferente.
            log.info("passagem_ja_aberta", reason=plan.reason)
            return None
        handoff = Handoff(
            tenant_id=batch.tenant_id,
            conversation_id=batch.conversation_id,
            reason=plan.reason,
            summary=plan.summary,
        )
        session.add(handoff)
        await session.flush()
        app_events.emit(session, app_events.AppEvent(
            batch.tenant_id, app_events.HANDOFF_CREATED,
            {"handoff_id": str(handoff.id), "conversation_id": str(batch.conversation_id)},
        ))  # fmt: skip
        return handoff.id
