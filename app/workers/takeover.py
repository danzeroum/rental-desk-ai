"""Conversas em atendimento humano (D087): quem está com o assistente em silêncio e devolver ao
assistente antes do prazo.

O silêncio vem de "assumir" (RF11, "1" ou painel) ou do eco de uma resposta dada pelo app do
WhatsApp Business (com `WHATSAPP_ECHO_MUTE`). Vale só para a conversa, nunca para a imobiliária
inteira (para isso existe a pausa geral, RF19).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import append_audit
from app.models import Contact, Conversation, Handoff
from app.models.enums import ConversationStatus
from app.workers.channels import guest_label


class TakeoverPermissionError(Exception):
    """Corretor tentando devolver conversa que não assumiu."""


@dataclass(frozen=True)
class Paused:
    conversation_id: uuid.UUID
    guest: str
    until: datetime
    mine: bool


async def paused_conversations(
    session: AsyncSession, now: datetime, user_id: uuid.UUID, *, manager: bool
) -> list[Paused]:
    """Gestor vê todas; corretor, só as que ele assumiu."""
    rows = (await session.execute(
        select(Conversation.id, Conversation.muted_until, Contact.channel, Contact.phone_e164,
               Contact.external_user_id)
        .join(Contact, Contact.id == Conversation.contact_id)
        .where(Conversation.muted_until > now)
        .order_by(Conversation.muted_until)
    )).all()  # fmt: skip
    assumed = set(await session.scalars(
        select(Handoff.conversation_id).where(Handoff.assumed_by == user_id)
    ))  # fmt: skip
    return [
        Paused(
            cid, guest_label(channel, phone, chat) or "(apagado a pedido)", until, cid in assumed
        )
        for cid, until, channel, phone, chat in rows
        if until is not None and (manager or cid in assumed)
    ]


async def resume(
    session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID, *,
    user_id: uuid.UUID, manager: bool, now: datetime,
) -> bool:  # fmt: skip
    """Devolve a conversa ao assistente. `False` se ela já não estava em silêncio."""
    conversation = await session.get(Conversation, conversation_id, with_for_update=True)
    if conversation is None or conversation.muted_until is None or conversation.muted_until <= now:
        return False
    if not manager:
        mine = await session.scalar(select(Handoff.id).where(
            Handoff.conversation_id == conversation_id, Handoff.assumed_by == user_id
        ).limit(1))  # fmt: skip
        if mine is None:
            raise TakeoverPermissionError("Só quem assumiu a conversa ou o gestor pode devolvê-la.")
    conversation.muted_until, conversation.status = now, ConversationStatus.ASSISTANT
    await append_audit(
        session, tenant_id=tenant_id, conversation_id=conversation_id,
        event_type="assistant_resumed", payload={"by": str(user_id)},
    )  # fmt: skip
    return True
