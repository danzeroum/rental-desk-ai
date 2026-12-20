"""Fila "Propostas / Lances pendentes" e números da Atividade (D129, P-02 subfluxo de lance).

Sempre numa sessão da imobiliária (RLS) **e** com filtro explícito por `tenant_id` (dupla
camada). O contato do cliente aparece só para o gestor ou para o corretor que assumiu a passagem
daquela conversa (a mesma regra dos cartões de passagem, D071/D100).
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import append_audit
from app.domain import proposal
from app.domain.handoff_card import can_contact, wa_link
from app.domain.sharing import CLICK_EVENTS, SOURCE_LABELS, EventType, Source, VisitorBucket
from app.models import AppUser, Contact, Conversation, Handoff, Proposal, ShareCounter
from app.workers.channels import guest_label

QUEUE_PAGE: Final = 100
RETURNED_EVENT: Final = "proposal_returned"


@dataclass(frozen=True)
class Viewer:
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    is_manager: bool


@dataclass(frozen=True)
class QueueItem:
    id: uuid.UUID
    property_ref: str | None
    summary: str
    conditions: tuple[str, ...]
    excerpt: str
    created_at: datetime
    in_business_hours: bool
    status: str
    returned_at: datetime | None
    returned_by: str | None
    contact: str | None
    """`None` = sem permissão para ver (assuma a passagem); texto = telefone ou canal."""
    wa_link: str | None
    handoff_id: uuid.UUID | None


def _summary(row: Proposal) -> str:
    kind = proposal.OfferKind(row.kind)
    conditions = tuple(proposal.Condition(c) for c in row.conditions or ())
    offer = proposal.Offer(kind, row.amount_cents, conditions, needs_focus=False)
    return offer.summary()


async def queue(session: AsyncSession, viewer: Viewer, *, pending: bool) -> list[QueueItem]:
    """Propostas da imobiliária, mais novas primeiro (pendentes ou já retornadas)."""
    status = proposal.ProposalStatus.PENDENTE if pending else proposal.ProposalStatus.RETORNADO
    returner = AppUser.__table__.alias("returner")
    rows = await session.execute(
        select(
            Proposal, Contact.phone_e164, Contact.channel, Contact.external_user_id,
            Handoff.assumed_by, returner.c.display_name,
        )
        .join(Conversation, Conversation.id == Proposal.conversation_id)
        .join(Contact, Contact.id == Conversation.contact_id)
        .outerjoin(Handoff, Handoff.id == Proposal.handoff_id)
        .outerjoin(returner, returner.c.id == Proposal.returned_by)
        .where(Proposal.tenant_id == viewer.tenant_id, Proposal.status == status)
        .order_by(Proposal.created_at.desc())
        .limit(QUEUE_PAGE)
    )  # fmt: skip
    items = []
    for row, phone, channel, chat, assumed_by, returned_name in rows.all():
        allowed = can_contact(
            is_manager=viewer.is_manager, assumed_by_me=assumed_by == viewer.user_id
        )
        label = guest_label(channel, phone, chat) or "(apagado a pedido)"
        items.append(
            QueueItem(
                id=row.id, property_ref=row.property_ref, summary=_summary(row),
                conditions=tuple(row.conditions or ()), excerpt=row.excerpt,
                created_at=row.created_at, in_business_hours=row.in_business_hours,
                status=row.status, returned_at=row.returned_at, returned_by=returned_name,
                contact=label if allowed else None,
                wa_link=wa_link(phone) if allowed and channel == "whatsapp" else None,
                handoff_id=row.handoff_id,
            )
        )  # fmt: skip
    return items


async def mark_returned(
    session: AsyncSession, viewer: Viewer, proposal_id: uuid.UUID, now: datetime
) -> bool:
    """Pendente → retornado, com quem e quando. `False` se não existe nesta imobiliária ou já
    foi retornada (o mesmo resultado nos dois casos: não revela proposta de outra)."""
    result = await session.execute(
        update(Proposal)
        .where(
            Proposal.id == proposal_id, Proposal.tenant_id == viewer.tenant_id,
            Proposal.status == proposal.ProposalStatus.PENDENTE,
        )
        .values(status=proposal.ProposalStatus.RETORNADO, returned_at=now,
                returned_by=viewer.user_id)
        .returning(Proposal.property_ref)
    )  # fmt: skip
    changed = result.first()
    if changed is None:
        return False
    await append_audit(
        session, tenant_id=viewer.tenant_id, event_type=RETURNED_EVENT,
        payload={"proposal_id": str(proposal_id), "user_id": str(viewer.user_id),
                 "property_ref": changed.property_ref},
    )  # fmt: skip
    return True


async def pending_count(session: AsyncSession, tenant_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(Proposal)
            .where(
                Proposal.tenant_id == tenant_id,
                Proposal.status == proposal.ProposalStatus.PENDENTE,
            )
        )
        or 0
    )


# --- Atividade (gestor, 7/30 dias) -----------------------------------------------------------


@dataclass(frozen=True)
class ProposalStats:
    total: int
    pending: int
    returned: int
    out_of_hours: int
    by_kind: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class SourceRow:
    label: str
    views: int
    whatsapp: int
    site: int


@dataclass(frozen=True)
class ShareStats:
    rows: tuple[SourceRow, ...]
    views: int
    whatsapp: int
    site: int
    fallbacks: int
    previews: int

    @property
    def empty(self) -> bool:
        return not (self.views or self.whatsapp or self.site or self.fallbacks or self.previews)


async def proposal_stats(
    session: AsyncSession, tenant_id: uuid.UUID, period: tuple[datetime, datetime]
) -> ProposalStats:
    start, end = period
    rows = await session.execute(
        select(Proposal.kind, Proposal.status, Proposal.in_business_hours, func.count())
        .where(
            Proposal.tenant_id == tenant_id,
            Proposal.created_at >= start,
            Proposal.created_at < end,
        )
        .group_by(Proposal.kind, Proposal.status, Proposal.in_business_hours)
    )
    kinds: Counter[str] = Counter()
    status: Counter[str] = Counter()
    out_of_hours = 0
    for kind, state, in_hours, count in rows.all():
        kinds[kind] += count
        status[state] += count
        out_of_hours += 0 if in_hours else count
    labels = [(proposal.KIND_LABELS[proposal.OfferKind(k)], n) for k, n in kinds.most_common()]
    return ProposalStats(
        total=sum(status.values()), pending=status[proposal.ProposalStatus.PENDENTE],
        returned=status[proposal.ProposalStatus.RETORNADO], out_of_hours=out_of_hours,
        by_kind=tuple(labels),
    )  # fmt: skip


async def share_stats(session: AsyncSession, tenant_id: uuid.UUID, first_day: date) -> ShareStats:
    """Divulgação: só origens rastreáveis por `?src=` (o Modo Número dos portais não entra)."""
    rows = await session.execute(
        select(ShareCounter.source, ShareCounter.visitor_bucket, ShareCounter.event_type,
               func.sum(ShareCounter.count))
        .where(ShareCounter.tenant_id == tenant_id, ShareCounter.day >= first_day)
        .group_by(ShareCounter.source, ShareCounter.visitor_bucket, ShareCounter.event_type)
    )  # fmt: skip
    table: Counter[tuple[str, str]] = Counter()
    fallbacks = previews = 0
    for source, bucket, event, count in rows.all():
        total = int(count or 0)
        if event == EventType.PREVIEW_SOCIAL or bucket == VisitorBucket.PREVIEW:
            previews += total
        elif event == EventType.FALLBACK_VIEW:
            fallbacks += total
        elif bucket == VisitorBucket.HUMANO and (
            event == EventType.VIEW or event in CLICK_EVENTS.values()
        ):
            table[(source, event)] += total
    out = tuple(
        SourceRow(SOURCE_LABELS[s], table[(s, EventType.VIEW)],
                  table[(s, EventType.CLICK_WHATSAPP)], table[(s, EventType.CLICK_SITE)])
        for s in Source
    )  # fmt: skip
    return ShareStats(
        rows=out, views=sum(r.views for r in out), whatsapp=sum(r.whatsapp for r in out),
        site=sum(r.site for r in out), fallbacks=fallbacks, previews=previews,
    )  # fmt: skip
