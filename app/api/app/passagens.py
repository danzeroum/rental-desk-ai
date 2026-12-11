"""Passagens e conversa no app móvel (D098), com os serviços do painel.

- Assumir: atômico (linha travada); o assistente silencia pelo tempo da imobiliária (D087).
- Responder: só com a passagem assumida (gestor ou quem assumiu), imobiliária atendendo,
  cliente sem PARAR e, no WhatsApp, dentro das 24 h (fora disso, só modelo aprovado).
- `client_id` torna o envio idempotente por imobiliária: repetir devolve a mesma mensagem.
- Ficha do imóvel: montada pelo template do servidor (mesmo texto do WhatsApp, com o aviso de
  confirmação do corretor); nada de valor ou código passa por outro caminho.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Final

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from app.adapters.whatsapp import GatewayError, WhatsAppGateway
from app.api.app.context import AppContext, Ctx, ManagerCtx
from app.api.app.errors import ApiError
from app.api.app.views import (
    PAGE,
    HandoffRow,
    counts,
    filter_clause,
    handoff_query,
    handoffs_json,
    iso,
    load_rows,
    message_json,
    user_names,
    visible_to,
)
from app.core.masking import mask_pii
from app.domain import guest_templates
from app.domain.app_rules import (
    Window,
    can_see_conversation,
    can_see_handoff,
    freeform_denied,
    reply_denied,
    text_problem,
    whatsapp_window,
)
from app.domain.modality import Modality
from app.domain.render import render_brief
from app.domain.simulation import SIMULATED_STATUS, is_simulated_phone, simulated_external_id
from app.models import Contact, Conversation, Handoff, Message, Property
from app.models.enums import Direction, HandoffOutcome, MessageKind
from app.workers import takeover
from app.workers.channel import ChannelMissingError, channel_for
from app.workers.handoffs import HandoffPermissionError, HandoffService, HandoffStateError
from app.workers.responder import (
    Author,
    Delivery,
    RecipientUnavailableError,
    deliver_reply,
    record_outbound,
)

router = APIRouter()
SEND_LOCK_SECONDS: Final = 60
NOT_FOUND_HANDOFF: Final = "Passagem não encontrada nesta imobiliária."
NOT_FOUND_CONVERSATION: Final = "Conversa não encontrada nesta imobiliária."
MSG_NUMBER_OFF: Final = "O número de WhatsApp da imobiliária está desconectado."
MSG_OUTCOME_NOT_YOURS: Final = "Só quem assumiu a passagem ou o gestor marca o desfecho."


def _service(ctx: AppContext) -> HandoffService:
    service: HandoffService = ctx.request.app.state.handoffs
    return service


def _takeover_for(ctx: AppContext) -> timedelta:
    return timedelta(minutes=ctx.tenant.human_takeover_minutes or 1440)


async def _handoff_row(
    ctx: AppContext, handoff_id: uuid.UUID, *, check_access: bool = True
) -> HandoffRow:
    async with ctx.db() as session:
        rows = await load_rows(session, handoff_query().where(Handoff.id == handoff_id))
    if not rows:
        raise ApiError("NOT_FOUND", NOT_FOUND_HANDOFF)
    h = rows[0].handoff
    if check_access and not can_see_handoff(
        is_manager=ctx.is_manager, status=h.status, assumed_by_me=h.assumed_by == ctx.user_id
    ):
        raise ApiError("FORBIDDEN", "Esta passagem está com outra pessoa da equipe.")
    return rows[0]


async def _handoff_out(ctx: AppContext, handoff_id: uuid.UUID) -> dict[str, Any]:
    row = await _handoff_row(ctx, handoff_id)
    async with ctx.db() as session:
        return (await handoffs_json(ctx, session, [row]))[0]


# --- Passagens ------------------------------------------------------------------------------


def _cursor(raw: str | None) -> tuple[datetime, uuid.UUID] | None:
    if not raw:
        return None
    moment, _, ident = raw.partition("|")
    try:
        return datetime.fromisoformat(moment), uuid.UUID(ident)
    except ValueError as exc:
        raise ApiError("VALIDATION_ERROR", "Cursor inválido.") from exc


@router.get("/passagens")
async def list_handoffs(
    ctx: Ctx, filtro: str = Query("abertas", pattern="^(abertas|sem_desfecho|todas)$"),
    cursor: str | None = Query(None, max_length=100),
) -> dict[str, Any]:  # fmt: skip
    query = (
        handoff_query()
        .where(visible_to(ctx), filter_clause(filtro))
        .order_by(Handoff.created_at.desc(), Handoff.id.desc())
        .limit(PAGE + 1)
    )
    after = _cursor(cursor)
    if after is not None:
        query = query.where(func.row(Handoff.created_at, Handoff.id) < func.row(*after))
    async with ctx.db() as session:
        rows = await load_rows(session, query)
        page, more = rows[:PAGE], len(rows) > PAGE
        items = await handoffs_json(ctx, session, page)
        totals = await counts(session, ctx)
    last = page[-1].handoff if page and more else None
    return {
        "items": items, "counts": totals,
        "next_cursor": f"{last.created_at.isoformat()}|{last.id}" if last else None,
    }  # fmt: skip


def _already_assumed(ctx: AppContext, row: HandoffRow) -> ApiError:
    """Quem perdeu a corrida (corretor ou gestor) recebe 409 com o nome de quem assumiu."""
    if row.handoff.status == "closed":
        return ApiError("HANDOFF_ALREADY_ASSUMED", "Esta passagem já foi encerrada.")
    who = "Você" if row.handoff.assumed_by == ctx.user_id else row.assumed_name
    return ApiError(
        "HANDOFF_ALREADY_ASSUMED", f"{who or 'Outra pessoa da equipe'} assumiu esta passagem antes."
    )


@router.post("/passagens/{handoff_id}/assumir")
async def assume(ctx: Ctx, handoff_id: uuid.UUID) -> dict[str, Any]:
    row = await _handoff_row(ctx, handoff_id, check_access=False)
    if row.handoff.status != "open":
        raise _already_assumed(ctx, row)
    try:
        await _service(ctx).assume(
            ctx.tenant_id, handoff_id, ctx.user_id, via="panel", mute_for=_takeover_for(ctx)
        )
    except HandoffStateError as exc:
        row = await _handoff_row(ctx, handoff_id, check_access=False)
        raise _already_assumed(ctx, row) from exc
    return await _handoff_out(ctx, handoff_id)


class ReassignIn(BaseModel):
    user_id: uuid.UUID


@router.post("/passagens/{handoff_id}/reatribuir")
async def reassign(ctx: ManagerCtx, handoff_id: uuid.UUID, body: ReassignIn) -> dict[str, Any]:
    await _handoff_row(ctx, handoff_id)
    try:
        await _service(ctx).reassign(
            ctx.tenant_id, handoff_id, body.user_id, by=ctx.user_id, mute_for=_takeover_for(ctx)
        )
    except HandoffPermissionError as exc:
        raise ApiError("VALIDATION_ERROR", "Escolha uma pessoa da equipe.") from exc
    except HandoffStateError as exc:
        raise ApiError("CONFLICT", "Esta passagem já foi encerrada.") from exc
    return await _handoff_out(ctx, handoff_id)


class OutcomeIn(BaseModel):
    outcome: HandoffOutcome
    notes: str | None = Field(default=None, max_length=1000)


@router.post("/passagens/{handoff_id}/desfecho")
async def outcome(ctx: Ctx, handoff_id: uuid.UUID, body: OutcomeIn) -> dict[str, Any]:
    row = await _handoff_row(ctx, handoff_id)
    h = row.handoff
    if h.status == "open":
        raise ApiError("HANDOFF_NOT_ASSUMED", "Assuma a passagem antes de marcar o desfecho.")
    if h.status == "closed" and h.outcome in {HandoffOutcome.WON, HandoffOutcome.LOST}:
        raise ApiError("CONFLICT", "Esta passagem já foi encerrada com desfecho.")
    try:
        await _service(ctx).record_outcome(
            ctx.tenant_id, handoff_id, body.outcome, ctx.user_id, as_manager=ctx.is_manager,
            notes=body.notes.strip() if body.notes else None,
        )  # fmt: skip
    except HandoffPermissionError as exc:
        raise ApiError("FORBIDDEN", MSG_OUTCOME_NOT_YOURS) from exc
    except HandoffStateError as exc:
        raise ApiError("NOT_FOUND", NOT_FOUND_HANDOFF) from exc
    return await _handoff_out(ctx, handoff_id)


# --- Conversa -------------------------------------------------------------------------------


class _Conversation:
    """Conversa + contato + passagem mais recente, lidos de uma vez."""

    def __init__(
        self, conversation: Conversation, contact: Contact, handoff: HandoffRow | None,
        mine: bool, last_inbound: datetime | None,
    ) -> None:  # fmt: skip
        self.conversation, self.contact, self.handoff = conversation, contact, handoff
        self.mine, self.last_inbound = mine, last_inbound

    @property
    def handoff_status(self) -> str | None:
        return self.handoff.handoff.status if self.handoff else None

    def window(self, now: datetime) -> Window:
        return whatsapp_window(self.contact.channel, self.last_inbound, now)


async def _load_conversation(ctx: AppContext, conversation_id: uuid.UUID) -> _Conversation:
    async with ctx.db() as session:
        row = (
            await session.execute(
                select(Conversation, Contact)
                .join(Contact, Contact.id == Conversation.contact_id)
                .where(Conversation.id == conversation_id)
            )
        ).first()
        if row is None:
            raise ApiError("NOT_FOUND", NOT_FOUND_CONVERSATION)
        handoffs = await load_rows(
            session,
            handoff_query()
            .where(Handoff.conversation_id == conversation_id)
            .order_by(Handoff.created_at.desc()),
        )
        received = func.coalesce(Message.external_timestamp, Message.created_at)
        last_inbound = await session.scalar(
            select(func.max(received)).where(
                Message.conversation_id == conversation_id, Message.direction == Direction.INBOUND
            )
        )
    mine = any(r.handoff.assumed_by == ctx.user_id for r in handoffs)
    if not can_see_conversation(is_manager=ctx.is_manager, assumed_by_me=mine):
        raise ApiError("FORBIDDEN", "Só quem assumiu a passagem ou o gestor vê esta conversa.")
    latest = handoffs[0] if handoffs else None
    return _Conversation(row[0], row[1], latest, mine, last_inbound)


def _reply_block(ctx: AppContext, conv: _Conversation) -> str | None:
    latest_mine = conv.handoff is not None and conv.handoff.handoff.assumed_by == ctx.user_id
    denied = reply_denied(
        tenant_status=ctx.tenant.status, handoff_status=conv.handoff_status,
        is_manager=ctx.is_manager, assumed_by_me=latest_mine,
        opted_out=conv.contact.opted_out_at is not None,
    )  # fmt: skip
    return denied.message if denied else None


async def _detail(ctx: AppContext, conv: _Conversation) -> dict[str, Any]:
    window = conv.window(ctx.now())
    blocked = _reply_block(ctx, conv)
    handoff = None
    if conv.handoff is not None:
        async with ctx.db() as session:
            handoff = (await handoffs_json(ctx, session, [conv.handoff]))[0]
    contact_ok = ctx.is_manager or (
        conv.handoff is not None and conv.handoff.handoff.assumed_by == ctx.user_id
    )
    return {
        "id": str(conv.conversation.id), "channel": conv.contact.channel,
        "status": conv.conversation.status,
        "guest_name": conv.contact.profile_name or "Cliente",
        "whatsapp_window": {
            "applies": window.applies, "can_send_freeform": window.can_send_freeform,
            "expires_at": iso(window.expires_at),
        },
        "handoff": handoff,
        "muted_until": iso(conv.conversation.muted_until)
        if conv.conversation.muted_until and conv.conversation.muted_until > ctx.now() else None,
        "guest_contact": handoff["guest_contact"] if handoff and contact_ok else None,
        "opted_out": conv.contact.opted_out_at is not None,
        "can_reply": blocked is None, "reply_block_reason": blocked,
    }  # fmt: skip


@router.get("/conversas/{conversation_id}")
async def conversation(ctx: Ctx, conversation_id: uuid.UUID) -> dict[str, Any]:
    return await _detail(ctx, await _load_conversation(ctx, conversation_id))


@router.get("/conversas/{conversation_id}/mensagens")
async def messages(
    ctx: Ctx, conversation_id: uuid.UUID, before_id: uuid.UUID | None = None
) -> dict[str, Any]:
    await _load_conversation(ctx, conversation_id)
    query = select(Message).where(Message.conversation_id == conversation_id)
    async with ctx.db() as session:
        if before_id is not None:
            pivot = await session.get(Message, before_id)
            if pivot is None or pivot.conversation_id != conversation_id:
                raise ApiError("NOT_FOUND", "Mensagem não encontrada nesta conversa.")
            query = query.where(
                func.row(Message.created_at, Message.id) < func.row(pivot.created_at, pivot.id)
            )
        rows = list(
            await session.scalars(
                query.order_by(Message.created_at.desc(), Message.id.desc()).limit(PAGE + 1)
            )
        )
        page = list(reversed(rows[:PAGE]))
        names = await user_names(session, {m.sent_by_user_id for m in page if m.sent_by_user_id})
    return {"items": [message_json(m, names) for m in page], "has_more": len(rows) > PAGE}


class SendIn(BaseModel):
    text: str | None = Field(default=None, max_length=10_000)
    client_id: uuid.UUID | None = None
    template: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _one_kind(self) -> SendIn:
        if (self.text is None) == (self.template is None):
            raise ValueError("envie `text` (com `client_id`) ou `template`")
        if self.text is not None and self.client_id is None:
            raise ValueError("`client_id` é obrigatório para texto")
        return self


async def _existing(ctx: AppContext, client_id: uuid.UUID) -> Message | None:
    async with ctx.db() as session:
        found: Message | None = await session.scalar(
            select(Message).where(Message.client_id == client_id)
        )
        return found


async def _message_out(ctx: AppContext, message_id: uuid.UUID) -> dict[str, Any]:
    async with ctx.db() as session:
        message = await session.get(Message, message_id)
        if message is None:  # pragma: no cover - acabou de ser gravada
            raise ApiError("NOT_FOUND")
        names = await user_names(session, {ctx.user_id})
    return message_json(message, names)


def _check_reply(ctx: AppContext, conv: _Conversation, *, freeform: bool) -> None:
    latest_mine = conv.handoff is not None and conv.handoff.handoff.assumed_by == ctx.user_id
    denied = reply_denied(
        tenant_status=ctx.tenant.status, handoff_status=conv.handoff_status,
        is_manager=ctx.is_manager, assumed_by_me=latest_mine,
        opted_out=conv.contact.opted_out_at is not None,
    ) or (freeform_denied(conv.window(ctx.now())) if freeform else None)  # fmt: skip
    if denied is not None:
        raise ApiError.from_denied(denied)


async def _failed(
    ctx: AppContext, conv: _Conversation, text: str, exc: GatewayError, *, kind: str,
    author: Author, event_type: str,
) -> uuid.UUID:  # fmt: skip
    """O canal recusou: a mensagem fica gravada como `failed`, com o motivo (sem PII)."""
    delivery = Delivery(f"app-failed:{uuid.uuid4()}", "failed", mask_pii(str(exc))[:200])
    return await record_outbound(
        ctx.request.app.state.sessions, ctx.tenant_id, conv.conversation.id, text, delivery,
        now=ctx.now(), event_type=event_type, audit_payload={"user_id": str(ctx.user_id),
        "via": "app"}, snapshot_hash=None, audit_text=None, author=author, kind=kind,
    )  # fmt: skip


async def _send_text(
    ctx: AppContext, conv: _Conversation, text: str, author: Author, event_type: str
) -> uuid.UUID:
    state = ctx.request.app.state
    try:
        _, message_id = await deliver_reply(
            state.sessions, state.gateway, state.keyring, tenant_id=ctx.tenant_id,
            conversation_id=conv.conversation.id, text=text, event_type=event_type,
            audit_payload={"user_id": str(ctx.user_id), "via": "app"}, snapshot_hash=None,
            now=ctx.now(), telegram=state.telegram, author=author,
        )  # fmt: skip
    except RecipientUnavailableError as exc:
        raise ApiError("CONFLICT", "Este contato não recebe mais mensagens.") from exc
    except ChannelMissingError as exc:
        raise ApiError("CONFLICT", "O canal desta conversa está desconectado.") from exc
    except GatewayError as exc:
        return await _failed(ctx, conv, text, exc, kind=MessageKind.TEXT.value, author=author,
                             event_type=event_type)  # fmt: skip
    return message_id


async def _send_template(
    ctx: AppContext, conv: _Conversation, chosen: guest_templates.GuestTemplate
) -> uuid.UUID:
    state = ctx.request.app.state
    gateway: WhatsAppGateway = state.gateway
    text = chosen.preview(ctx.tenant.name)
    author = Author(ctx.user_id)
    phone = (conv.contact.phone_e164 or "").removeprefix("+")
    if not phone:
        raise ApiError("CONFLICT", "Este contato não recebe mais mensagens.")
    event_type = "app_template_sent"
    delivery = Delivery(simulated_external_id(), SIMULATED_STATUS, simulated=True)
    try:
        if not is_simulated_phone(conv.contact.phone_e164):  # simulador nunca sai para a Meta
            async with ctx.db() as session:
                channel = await channel_for(session, ctx.tenant_id, state.keyring)
            external = await gateway.send_template(channel, phone, chosen.name, [ctx.tenant.name])
            delivery = Delivery(external, "sent")
    except ChannelMissingError as exc:
        raise ApiError("CONFLICT", MSG_NUMBER_OFF) from exc
    except GatewayError as exc:
        return await _failed(ctx, conv, text, exc, kind=MessageKind.TEMPLATE.value, author=author,
                             event_type=event_type)  # fmt: skip
    return await record_outbound(
        state.sessions, ctx.tenant_id, conv.conversation.id, text, delivery,
        now=ctx.now(), event_type=event_type,
        audit_payload={"user_id": str(ctx.user_id), "via": "app", "template": chosen.name},
        snapshot_hash=None, audit_text=None, author=author, kind=MessageKind.TEMPLATE.value,
    )  # fmt: skip


@router.post("/conversas/{conversation_id}/mensagens")
async def send(ctx: Ctx, conversation_id: uuid.UUID, body: SendIn) -> dict[str, Any]:
    if body.client_id is not None:
        existing = await _existing(ctx, body.client_id)
        if existing is not None:
            if existing.conversation_id != conversation_id:
                raise ApiError("CONFLICT", "Este envio pertence a outra conversa.")
            return await _message_out(ctx, existing.id)
    conv = await _load_conversation(ctx, conversation_id)
    if body.template is not None:
        chosen = guest_templates.BY_NAME.get(body.template)
        if chosen is None or chosen not in guest_templates.for_channel(conv.contact.channel):
            raise ApiError("VALIDATION_ERROR", "Modelo indisponível para esta conversa.")
        _check_reply(ctx, conv, freeform=False)
        return await _message_out(ctx, await _send_template(ctx, conv, chosen))
    text = (body.text or "").strip()
    problem = text_problem(text)
    if problem:
        raise ApiError("VALIDATION_ERROR", problem)
    _check_reply(ctx, conv, freeform=True)
    client_id = body.client_id
    if client_id is None:  # pragma: no cover - a validação do corpo exige com texto
        raise ApiError("VALIDATION_ERROR", "`client_id` é obrigatório para texto.")
    lock = f"app:send:{ctx.tenant_id}:{client_id}"
    redis = ctx.request.app.state.redis
    if not await redis.set(lock, "1", nx=True, ex=SEND_LOCK_SECONDS):
        raise ApiError("CONFLICT", "Este envio já está em andamento.")
    try:
        message_id = await _send_text(
            ctx, conv, text, Author(ctx.user_id, client_id=client_id), "app_message_sent"
        )
    finally:
        await redis.delete(lock)
    return await _message_out(ctx, message_id)


@router.get("/conversas/{conversation_id}/templates")
async def templates(ctx: Ctx, conversation_id: uuid.UUID) -> list[dict[str, str]]:
    conv = await _load_conversation(ctx, conversation_id)
    return [
        {"name": t.name, "label": t.label, "preview": t.preview(ctx.tenant.name)}
        for t in guest_templates.for_channel(conv.contact.channel)
    ]


class CardIn(BaseModel):
    property_code: str = Field(min_length=1, max_length=20)


@router.post("/conversas/{conversation_id}/fichas")
async def send_card(ctx: Ctx, conversation_id: uuid.UUID, body: CardIn) -> dict[str, Any]:
    conv = await _load_conversation(ctx, conversation_id)
    _check_reply(ctx, conv, freeform=True)
    code = body.property_code.strip().upper()
    snapshot = ctx.tenant.active_snapshot_id
    async with ctx.db() as session:
        prop = await session.scalar(
            select(Property).where(Property.snapshot_id == snapshot, Property.code == code)
        ) if snapshot else None  # fmt: skip
    if prop is None:
        raise ApiError("NOT_FOUND", f"Imóvel {code} não está na planilha aprovada.")
    enabled = [Modality(m) for m in ctx.tenant.modalities]
    text = render_brief(prop.to_data(), enabled)
    message_id = await _send_text(ctx, conv, text, Author(ctx.user_id), "app_property_card_sent")
    return await _message_out(ctx, message_id)


@router.post("/conversas/{conversation_id}/devolver-ia")
async def return_to_assistant(ctx: Ctx, conversation_id: uuid.UUID) -> dict[str, Any]:
    await _load_conversation(ctx, conversation_id)  # confere se a pessoa vê a conversa
    try:
        async with ctx.db() as session:
            await takeover.resume(
                session, ctx.tenant_id, conversation_id, user_id=ctx.user_id,
                manager=ctx.is_manager, now=ctx.now(),
            )  # fmt: skip
    except takeover.TakeoverPermissionError as exc:
        raise ApiError("FORBIDDEN", str(exc)) from exc
    return await _detail(ctx, await _load_conversation(ctx, conversation_id))
