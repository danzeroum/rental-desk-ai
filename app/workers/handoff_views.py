"""Leituras de passagem usadas pelo painel e pelo app móvel (D098), na mesma conta."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.handoff_card import option_estimate
from app.models import Handoff, Property, SearchResult, Tenant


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
