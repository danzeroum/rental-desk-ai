"""Formatos JSON do app móvel (D098), iguais a `mobile/lib/data/models.dart`.

Contato do cliente só para quem pode falar com ele (D071: gestor ou quem assumiu). Datas em
ISO 8601 com fuso; nada de texto do cliente fora das rotas de conversa.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.app.context import AppContext
from app.domain import agenda as agenda_rules
from app.domain import media
from app.domain.app_rules import reply_denied
from app.domain.handoff_card import can_contact, can_set_outcome
from app.domain.lifecycle import OUT_OF_SERVICE
from app.domain.notices import reason_label, summary_text
from app.domain.simulation import is_simulated_phone
from app.models import AppUser, Booking, ConversationMedia, Message, Tenant, TenantMember
from app.models.enums import MessageKind, MessageOrigin
from app.workers.channels import guest_label
from app.workers.conversation_desk import sender_type
from app.workers.handoff_views import (
    HandoffRow,
    counts,
    filter_clause,
    handoff_options,
    handoff_query,
    load_rows,
    unread,
    user_names,
    visible_to,
)

__all__ = [
    "PAGE", "HandoffRow", "counts", "ctx_me", "filter_clause", "handoff_query", "handoffs_json",
    "iso", "load_rows", "me_json", "message_json", "user_names", "visible_to",
]  # fmt: skip

PAGE: Final = 50


def iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None


def me_json(user: AppUser, member: TenantMember, tenant: Tenant) -> dict[str, Any]:
    return {
        "user": {"id": str(user.id), "name": user.display_name, "email": user.email},
        "tenant": {
            "id": str(tenant.id), "name": tenant.name, "status": tenant.status,
            "read_only": tenant.status in OUT_OF_SERVICE,
            "assistant_paused": tenant.paused_at is not None, "channel_alert": None,
        },
        "role": member.role,
        "duty_status": member.duty_status,
    }  # fmt: skip


def ctx_me(ctx: AppContext) -> dict[str, Any]:
    return me_json(ctx.user, ctx.member, ctx.tenant)


# --- Passagens ------------------------------------------------------------------------------


async def _visits(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    if not ids:
        return {}
    rows = await session.execute(
        select(Booking.handoff_id, Booking.id)
        .where(Booking.handoff_id.in_(ids), Booking.status.in_(agenda_rules.ACTIVE_STATUSES))
        .order_by(Booking.created_at)
    )
    return {hid: bid for hid, bid in rows.all() if hid is not None}


async def handoffs_json(
    ctx: AppContext, session: AsyncSession, rows: list[HandoffRow]
) -> list[dict[str, Any]]:
    handoffs = [r.handoff for r in rows]
    options = await handoff_options(session, ctx.tenant_id, handoffs)
    unread_by = await unread(session, [h.conversation_id for h in handoffs])
    visits = await _visits(session, [h.id for h in handoffs])
    return [
        handoff_json(
            ctx, row, options.get(row.handoff.id),
            unread_by.get(row.handoff.conversation_id, 0), visits.get(row.handoff.id),
        )
        for row in rows
    ]  # fmt: skip


def handoff_json(
    ctx: AppContext, row: HandoffRow, option: dict[str, str | None] | None, unread: int,
    visit_id: uuid.UUID | None,
) -> dict[str, Any]:  # fmt: skip
    h, contact = row.handoff, row.contact
    mine = h.assumed_by == ctx.user_id
    contact_ok = can_contact(is_manager=ctx.is_manager, assumed_by_me=mine)
    guest = guest_label(contact.channel, contact.phone_e164, contact.external_user_id)
    if guest and h.callback_phone:
        guest = f"{guest} · retorno: {h.callback_phone}"
    denied = reply_denied(
        tenant_status=ctx.tenant.status, handoff_status=h.status, is_manager=ctx.is_manager,
        assumed_by_me=mine, opted_out=contact.opted_out_at is not None,
    )  # fmt: skip
    return {
        "id": str(h.id), "conversation_id": str(h.conversation_id), "status": h.status,
        "reason_label": reason_label(h.reason), "summary": summary_text(h.summary),
        "channel": contact.channel, "created_at": iso(h.created_at),
        "guest_name": contact.profile_name or "Cliente",
        "guest_contact": guest if contact_ok else None,
        "assumed_by": {"id": str(h.assumed_by), "name": row.assumed_name or "Equipe"}
        if h.assumed_by else None,
        "assumed_by_me": mine, "assumed_at": iso(h.assumed_at), "outcome": h.outcome,
        "notes": h.notes, "opted_out": contact.opted_out_at is not None, "unread_count": unread,
        "option": option, "visit_id": str(visit_id) if visit_id else None,
        "can_set_outcome": can_set_outcome(
            status=h.status, is_manager=ctx.is_manager, assumed_by_me=mine
        ),
        "can_reply": denied is None,
        "simulated": is_simulated_phone(contact.phone_e164),
    }  # fmt: skip


# --- Mensagens ------------------------------------------------------------------------------


MEDIA_PATH = "/api/v1/app/midias/{id}"


def image_json(image: ConversationMedia | None) -> dict[str, Any] | None:
    """D101: a imagem da mensagem, sempre pelo endpoint autenticado (nunca URL pública)."""
    if image is None:
        return None
    return {
        "id": str(image.id), "mime_type": image.mime_type, "size_bytes": image.size_bytes,
        "url": MEDIA_PATH.format(id=image.id), "expired": image.purged_at is not None,
    }  # fmt: skip


def _kind(message: Message) -> str:
    if message.kind == MessageKind.TEMPLATE:
        return "template"
    if message.kind == MessageKind.OTHER:
        return "media"  # D102: arquivo que o sistema não abre (vídeo, documento…)
    return "image" if message.kind == MessageKind.IMAGE else "text"


def _image_status(message: Message, image: ConversationMedia | None) -> str | None:
    if message.kind != MessageKind.IMAGE:
        return None
    return media.image_status(stored=image is not None, channel_ref=bool(message.media_ref))


def message_json(
    message: Message, names: dict[uuid.UUID, str], image: ConversationMedia | None = None
) -> dict[str, Any]:
    return {
        "id": str(message.id), "sender_type": sender_type(message),
        "text": message.body or message.transcript or "", "created_at": iso(message.created_at),
        "kind": _kind(message), "image": image_json(image),
        "image_status": _image_status(message, image),
        "sender_name": names.get(message.sent_by_user_id) if message.sent_by_user_id else None,
        "delivery_status": message.delivery_status, "delivery_error": message.delivery_error,
        "via_business_app": message.origin == MessageOrigin.BUSINESS_APP,
    }  # fmt: skip
