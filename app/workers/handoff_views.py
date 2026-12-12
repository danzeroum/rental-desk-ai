"""Leituras de passagem usadas pelo painel e pelo app móvel (D098, D100), na mesma conta.

Quem vê o quê (`visible_to`): o gestor, tudo; o corretor, as passagens abertas (para assumir) e
as que ele assumiu. A mesma regra vale na lista, nas contagens e no tempo real.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.handoff_card import option_estimate
from app.models import (
    AppUser,
    Contact,
    Conversation,
    Handoff,
    Message,
    Property,
    SearchResult,
    Tenant,
    TenantMember,
)
from app.models.enums import Direction, HandoffStatus

FILTERS = ("abertas", "sem_desfecho", "todas")
"""Abas da lista de passagens, iguais no app e no painel."""


class Viewer(Protocol):
    """Quem está olhando: o contexto do app (D098) e o do painel servem."""

    @property
    def user_id(self) -> uuid.UUID: ...

    @property
    def is_manager(self) -> bool: ...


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


def visible_to(viewer: Viewer) -> Any:
    """Filtro SQL do que o corretor vê: abertas e as que ele assumiu (gestor: tudo)."""
    if viewer.is_manager:
        return True
    return or_(Handoff.status == HandoffStatus.OPEN, Handoff.assumed_by == viewer.user_id)


def filter_clause(filtro: str) -> Any:
    if filtro == "abertas":
        return Handoff.status != HandoffStatus.CLOSED
    if filtro == "sem_desfecho":
        return and_(Handoff.status == HandoffStatus.ASSUMED, Handoff.outcome.is_(None))
    return True


async def load_rows(session: AsyncSession, query: Any) -> list[HandoffRow]:
    return [HandoffRow(h, c, name) for h, c, name in (await session.execute(query)).all()]


async def counts(session: AsyncSession, viewer: Viewer) -> dict[str, int]:
    """Contagem de cada aba, só com o que esta pessoa vê."""

    async def total(filtro: str) -> int:
        query = (
            select(func.count())
            .select_from(Handoff)
            .where(visible_to(viewer), filter_clause(filtro))
        )
        return int(await session.scalar(query) or 0)

    return {filtro: await total(filtro) for filtro in FILTERS}


async def unread(session: AsyncSession, conversation_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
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


async def user_names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Nome de quem é da equipe (gente de fora, como o suporte, fica sem nome)."""
    if not ids:
        return {}
    rows = await session.execute(
        select(AppUser.id, AppUser.display_name)
        .join(TenantMember, TenantMember.user_id == AppUser.id)
        .where(AppUser.id.in_(ids))
    )
    return dict(rows.all())


async def handoff_options(
    session: AsyncSession, tenant_id: uuid.UUID, handoffs: list[Handoff]
) -> dict[uuid.UUID, dict[str, str | None]]:
    """Opção escolhida de cada passagem: título do catálogo aprovado e o valor que a busca
    mostrou ao cliente (`search_result`). Sem busca com o imóvel, só código e título."""
    chosen = {
        h.id: h.summary.get("casa_escolhida") for h in handoffs if h.summary.get("casa_escolhida")
    }
    if not chosen:
        return {}
    conversations = {h.conversation_id for h in handoffs if h.id in chosen}
    tenant = await session.get(Tenant, tenant_id)
    titles: dict[str, str] = {}
    if tenant is not None and tenant.active_snapshot_id is not None:
        result = await session.execute(
            select(Property.code, Property.title).where(
                Property.snapshot_id == tenant.active_snapshot_id,
                Property.code.in_(set(chosen.values())),
            )
        )
        titles = dict(result.all())
    searches = list(
        await session.scalars(
            select(SearchResult)
            .where(SearchResult.conversation_id.in_(conversations))
            .order_by(SearchResult.created_at.desc())
        )
    )
    found = {}
    for h in handoffs:
        code = chosen.get(h.id)
        if not code:
            continue
        row = next(
            (r for s in searches if s.conversation_id == h.conversation_id
             for r in s.results if isinstance(r, dict) and r.get("code") == code),
            None,
        )  # fmt: skip
        found[h.id] = {
            "code": code, "title": titles.get(code),
            "estimate_label": option_estimate(h.summary.get("pedido") or {}, row),
        }  # fmt: skip
    return found
