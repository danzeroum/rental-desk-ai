"""Passagens e conversa no app móvel (D098): a porta Bearer da mesa de conversa.

Toda regra (assumir atômico, quem responde, janela de 24 h, PARAR, `client_id` idempotente,
modelo aprovado, ficha por template) mora em `app/workers/conversation_desk.py`, a mesma que o
painel usa (D100). Aqui só entram o formato JSON do contrato e a tradução da recusa: o
`DeskError` vira o envelope `{"error": {...}}` (ver `app/api/app/errors.py`).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func

from app.api.app.context import AppContext, Ctx, ManagerCtx
from app.api.app.errors import ApiError
from app.api.app.views import (
    PAGE,
    counts,
    filter_clause,
    handoff_query,
    handoffs_json,
    iso,
    load_rows,
    message_json,
    visible_to,
)
from app.api.media_http import image_response, read_capped
from app.models import Handoff
from app.models.enums import HandoffOutcome
from app.workers.conversation_desk import Actor, ConversationView, Desk

router = APIRouter()


def desk(ctx: AppContext) -> Desk:
    actor = Actor(ctx.tenant, ctx.user_id, ctx.is_manager, via="app")
    return Desk.from_state(ctx.request.app.state, actor, ctx.now())


async def _handoff_out(ctx: AppContext, handoff_id: uuid.UUID) -> dict[str, Any]:
    row = await desk(ctx).handoff_row(handoff_id)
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


@router.post("/passagens/{handoff_id}/assumir")
async def assume(ctx: Ctx, handoff_id: uuid.UUID) -> dict[str, Any]:
    await desk(ctx).assume(handoff_id)
    return await _handoff_out(ctx, handoff_id)


class ReassignIn(BaseModel):
    user_id: uuid.UUID


@router.post("/passagens/{handoff_id}/reatribuir")
async def reassign(ctx: ManagerCtx, handoff_id: uuid.UUID, body: ReassignIn) -> dict[str, Any]:
    await desk(ctx).reassign(handoff_id, body.user_id)
    return await _handoff_out(ctx, handoff_id)


class OutcomeIn(BaseModel):
    outcome: HandoffOutcome
    notes: str | None = Field(default=None, max_length=1000)


@router.post("/passagens/{handoff_id}/desfecho")
async def outcome(ctx: Ctx, handoff_id: uuid.UUID, body: OutcomeIn) -> dict[str, Any]:
    await desk(ctx).outcome(handoff_id, body.outcome, body.notes)
    return await _handoff_out(ctx, handoff_id)


# --- Conversa -------------------------------------------------------------------------------


async def _detail(ctx: AppContext, conv: ConversationView) -> dict[str, Any]:
    window = conv.window(ctx.now())
    blocked = desk(ctx).reply_block(conv)
    handoff = None
    if conv.handoff is not None:
        async with ctx.db() as session:
            handoff = (await handoffs_json(ctx, session, [conv.handoff]))[0]
    contact_ok = ctx.is_manager or conv.latest_is(ctx.user_id)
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
        "can_reply": blocked is None, "reply_block_reason": blocked.message if blocked else None,
    }  # fmt: skip


@router.get("/conversas/{conversation_id}")
async def conversation(ctx: Ctx, conversation_id: uuid.UUID) -> dict[str, Any]:
    return await _detail(ctx, await desk(ctx).load(conversation_id))


@router.get("/conversas/{conversation_id}/mensagens")
async def messages(
    ctx: Ctx, conversation_id: uuid.UUID, before_id: uuid.UUID | None = None
) -> dict[str, Any]:
    page = await desk(ctx).messages(conversation_id, before_id)
    return {
        "items": [message_json(m, page.names, page.media.get(m.id)) for m in page.items],
        "has_more": page.has_more,
    }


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


async def _message_out(ctx: AppContext, message_id: uuid.UUID) -> dict[str, Any]:
    message, names, image = await desk(ctx).message(message_id)
    return message_json(message, names, image)


@router.post("/conversas/{conversation_id}/mensagens")
async def send(ctx: Ctx, conversation_id: uuid.UUID, body: SendIn) -> dict[str, Any]:
    service = desk(ctx)
    if body.template is not None:
        message_id = await service.send_template(conversation_id, body.template, body.client_id)
    else:
        if body.client_id is None:  # pragma: no cover - a validação do corpo exige com texto
            raise ApiError("VALIDATION_ERROR", "`client_id` é obrigatório para texto.")
        message_id = await service.send_text(conversation_id, body.text or "", body.client_id)
    return await _message_out(ctx, message_id)


@router.post("/conversas/{conversation_id}/mensagens/imagem")
async def send_image(
    ctx: Ctx,
    conversation_id: uuid.UUID,
    file: Annotated[UploadFile, File()],
    client_id: Annotated[uuid.UUID, Form()],
    caption: Annotated[str | None, Form(max_length=2000)] = None,
) -> dict[str, Any]:
    """D101: multipart com `file`, `client_id` e `caption` opcional. 413/415 no envelope."""
    content = await read_capped(file)
    message_id = await desk(ctx).send_image(conversation_id, content, caption, client_id)
    return await _message_out(ctx, message_id)


@router.get("/midias/{media_id}")
async def media_file(ctx: Ctx, media_id: uuid.UUID) -> Response:
    """D101: a imagem só por aqui (Bearer + RLS + o papel que lê a conversa), sem cache."""
    found = await desk(ctx).media_file(media_id)
    if found.record.purged_at is not None:
        raise ApiError("MEDIA_PURGED")
    return image_response(found.content, found.record.mime_type)


@router.get("/conversas/{conversation_id}/templates")
async def templates(ctx: Ctx, conversation_id: uuid.UUID) -> list[dict[str, str]]:
    service = desk(ctx)
    conv = await service.load(conversation_id)
    return [
        {"name": t.name, "label": t.label, "preview": t.preview(ctx.tenant.name)}
        for t in service.templates(conv)
    ]


class CardIn(BaseModel):
    property_code: str = Field(min_length=1, max_length=20)


@router.post("/conversas/{conversation_id}/fichas")
async def send_card(ctx: Ctx, conversation_id: uuid.UUID, body: CardIn) -> dict[str, Any]:
    return await _message_out(ctx, await desk(ctx).send_card(conversation_id, body.property_code))


@router.post("/conversas/{conversation_id}/devolver-ia")
async def return_to_assistant(ctx: Ctx, conversation_id: uuid.UUID) -> dict[str, Any]:
    service = desk(ctx)
    await service.resume(conversation_id)
    return await _detail(ctx, await service.load(conversation_id))
