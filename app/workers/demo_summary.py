"""Fatos do resumo executivo de um link de test-drive (D119), lidos numa sessão da imobiliária.

Tudo parte dos telefones fictícios dos visitantes **deste** link (`demo_visitor.link_id`), com
a mesma trava do expurgo (`is_test_drive_phone`): conversas reais do WhatsApp da imobiliária e
outros links dela nunca entram. A conta é de `app.domain.demo_summary.summarize`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain import demo_summary as ds
from app.domain import test_drive as td
from app.models import (
    AuditLog,
    Contact,
    Conversation,
    DemoLink,
    DemoVisitor,
    Handoff,
    Message,
    Property,
    SearchResult,
    Tenant,
)
from app.models.enums import MessageOrigin
from app.workers.handoffs import hours_of


async def collect(session: AsyncSession, link: DemoLink, tenant: Tenant) -> ds.Facts:
    phones = [
        p
        for p in await session.scalars(
            select(DemoVisitor.phone_e164).where(DemoVisitor.link_id == link.id)
        )
        if td.is_test_drive_phone(p)
    ]
    visitors = await session.scalar(
        select(func.count()).select_from(DemoVisitor).where(DemoVisitor.link_id == link.id)
    )
    conversations = (
        await session.execute(
            select(Conversation.id, Conversation.first_inbound_at).where(
                Conversation.contact_id.in_(
                    select(Contact.id).where(Contact.phone_e164.in_(phones))
                )
            )
        )
    ).all()
    ids = [row.id for row in conversations]
    return ds.Facts(
        tenant_name=tenant.name,
        link_id=str(link.id),
        mode=link.mode,
        created_at=link.created_at,
        expires_at=link.expires_at,
        visitors=visitors or 0,
        visits=link.visits,
        messages_used=link.messages_used,
        max_messages=link.max_messages,
        inbound=await _messages(session, ids, inbound=True),
        answered=await _messages(session, ids, inbound=False),
        first_inbound=sorted(r.first_inbound_at for r in conversations if r.first_inbound_at),
        hours=hours_of(tenant),
        turns=await _turns(session, ids),
        **await _shown(session, ids),
        handoff_reasons=sorted(
            await session.scalars(select(Handoff.reason).where(Handoff.conversation_id.in_(ids)))
        ),
        modalities=tuple(tenant.modalities or ()),
    )


async def _messages(session: AsyncSession, ids: list[uuid.UUID], *, inbound: bool) -> int:
    query = select(func.count()).select_from(Message).where(Message.conversation_id.in_(ids))
    if inbound:
        query = query.where(Message.direction == "in")
    else:
        query = query.where(
            Message.direction == "out", Message.origin == MessageOrigin.ASSISTANT.value
        )
    return await session.scalar(query) or 0


async def _turns(session: AsyncSession, ids: list[uuid.UUID]) -> list[ds.Turn]:
    payloads = await session.scalars(
        select(AuditLog.payload)
        .where(AuditLog.event_type == "response_sent", AuditLog.conversation_id.in_(ids))
        .order_by(AuditLog.seq)
    )
    return [ds.Turn.from_audit(p) for p in payloads]


async def _shown(session: AsyncSession, ids: list[uuid.UUID]) -> dict[str, Any]:
    """Códigos mostrados em cada busca e o título de cada um no snapshot da busca mais recente
    que o mostrou (só `code` e `title`: endereço e CEP ficam de fora, D101)."""
    rows = (
        await session.execute(
            select(SearchResult.snapshot_id, SearchResult.results, SearchResult.created_at)
            .where(SearchResult.conversation_id.in_(ids))
            .order_by(SearchResult.created_at, SearchResult.id)
        )
    ).all()
    codes: list[str] = []
    source: dict[str, tuple[uuid.UUID, datetime]] = {}
    for snapshot_id, results, created_at in rows:
        for item in results or []:
            code = str(item.get("code") or "") if isinstance(item, dict) else ""
            if code:
                codes.append(code)
                source[code] = (snapshot_id, created_at)
    titles: dict[str, str] = {}
    if source:
        found = await session.execute(
            select(Property.snapshot_id, Property.code, Property.title).where(
                Property.snapshot_id.in_({s for s, _ in source.values()}),
                Property.code.in_(set(source)),
            )
        )
        wanted = {(snap, code) for code, (snap, _) in source.items()}
        titles = {code: title for snap, code, title in found if (snap, code) in wanted}
    return {"shown_codes": sorted(codes), "titles": titles}
