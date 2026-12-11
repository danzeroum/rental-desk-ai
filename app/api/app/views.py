"""Formatos JSON do app móvel (D098), iguais a `mobile/lib/data/models.dart`.

Contato do cliente só para quem pode falar com ele (D071: gestor ou quem assumiu). Datas em
ISO 8601 com fuso; nada de texto do cliente fora das rotas de conversa.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.app.context import AppContext
from app.domain import agenda as agenda_rules
from app.domain.app_rules import reply_denied
from app.domain.handoff_card import can_contact, can_set_outcome
from app.domain.lifecycle import OUT_OF_SERVICE
from app.domain.notices import reason_label, summary_text
from app.domain.simulation import is_simulated_phone
from app.models import (
    AppUser,
    Booking,
    Contact,
    Conversation,
    Handoff,
    Message,
    Tenant,
    TenantMember,
)
from app.models.enums import Direction, HandoffStatus, MessageOrigin
from app.workers.channels import guest_label
from app.workers.handoff_views import handoff_options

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


@dataclass(frozen=True)
class HandoffRow:
    handoff: Handoff
    contact: Contact
    assumed_name: str | None


def handoff_query() -> Select[Handoff, Contact, str]:
    return (
        select(Handoff, Contact, AppUser.display_name)
        .join(Conversation, Conversation.id == Handoff.conversation_id)
        .join(Contact, Contact.id == Conversation.contact_id)
        .outerjoin(AppUser, AppUser.id == Handoff.assumed_by)
    )


def visible_to(ctx: AppContext) -> Any:
    """Filtro SQL do que o corretor vê: abertas e as que ele assumiu (gestor: tudo)."""
    if ctx.is_manager:
        return True
    return or_(Handoff.status == HandoffStatus.OPEN, Handoff.assumed_by == ctx.user_id)


async def load_rows(session: AsyncSession, query: Any) -> list[HandoffRow]:
    return [HandoffRow(h, c, name) for h, c, name in (await session.execute(query)).all()]


async def _unread(session: AsyncSession, conversation_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Mensagens do cliente depois da última resposta (de qualquer pessoa ou do assistente)."""
    if not conversation_ids:
        return {}
    last_out = (
        select(Message.conversation_id, func.max(Message.created_at).label("at"))
        .where(Message.conversation_id.in_(conversation_ids),
               Message.direction == Direction.OUTBOUND)
        .group_by(Message.conversation_id)
        .subquery()
    )  # fmt: skip
    rows = await session.execute(
        select(Message.conversation_id, func.count())
        .outerjoin(last_out, last_out.c.conversation_id == Message.conversation_id)
        .where(
            Message.conversation_id.in_(conversation_ids),
            Message.direction == Direction.INBOUND,
            or_(last_out.c.at.is_(None), Message.created_at > last_out.c.at),
        )
        .group_by(Message.conversation_id)
    )
    return {cid: int(total) for cid, total in rows.all()}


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
    unread = await _unread(session, [h.conversation_id for h in handoffs])
    visits = await _visits(session, [h.id for h in handoffs])
    return [
        handoff_json(ctx, row, options.get(row.handoff.id), unread.get(row.handoff.conversation_id,
                     0), visits.get(row.handoff.id))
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


async def counts(session: AsyncSession, ctx: AppContext) -> dict[str, int]:
    def total(*conditions: Any) -> Any:
        return select(func.count()).select_from(Handoff).where(visible_to(ctx), *conditions)

    return {
        "abertas": int(await session.scalar(total(Handoff.status != HandoffStatus.CLOSED)) or 0),
        "sem_desfecho": int(await session.scalar(total(
            Handoff.status == HandoffStatus.ASSUMED, Handoff.outcome.is_(None)
        )) or 0),
        "todas": int(await session.scalar(total()) or 0),
    }  # fmt: skip


def filter_clause(filtro: str) -> Any:
    if filtro == "abertas":
        return Handoff.status != HandoffStatus.CLOSED
    if filtro == "sem_desfecho":
        return and_(Handoff.status == HandoffStatus.ASSUMED, Handoff.outcome.is_(None))
    return True


# --- Mensagens ------------------------------------------------------------------------------


def sender_type(message: Message) -> str:
    if message.direction == Direction.INBOUND:
        return "lead"
    if message.origin == MessageOrigin.ASSISTANT:
        return "assistant"
    return "agent"


def message_json(message: Message, names: dict[uuid.UUID, str]) -> dict[str, Any]:
    return {
        "id": str(message.id), "sender_type": sender_type(message),
        "text": message.body or message.transcript or "", "created_at": iso(message.created_at),
        "kind": "template" if message.kind == "template" else "text",
        "sender_name": names.get(message.sent_by_user_id) if message.sent_by_user_id else None,
        "delivery_status": message.delivery_status, "delivery_error": message.delivery_error,
        "via_business_app": message.origin == MessageOrigin.BUSINESS_APP,
    }  # fmt: skip


async def user_names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await session.execute(
        select(AppUser.id, AppUser.display_name)
        .join(TenantMember, TenantMember.user_id == AppUser.id)
        .where(AppUser.id.in_(ids))
    )
    return dict(rows.all())
