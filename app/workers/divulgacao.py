"""Leitura da Central "Divulgar este imóvel" no painel (D129, DMN-05).

Sempre numa sessão da imobiliária (RLS) com filtro explícito por `tenant_id`, e só do catálogo
**aprovado em uso** (`tenant.active_snapshot_id`): rascunho e retirado não têm kit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain import divulgacao
from app.domain.catalog import PropertyData
from app.domain.sharing import PublicListing
from app.models import Property, Tenant
from app.workers.sharing import Storefront, active_property, public_view, storefront

PAGE_SIZE = 30


@dataclass(frozen=True)
class KitItem:
    prop: PropertyData
    listing: PublicListing
    kit: divulgacao.Kit


@dataclass(frozen=True)
class KitPage:
    items: tuple[KitItem, ...]
    total: int
    page: int
    pages: int
    store: Storefront | None


def agency(store: Storefront, origin: str) -> divulgacao.Agency:
    return divulgacao.Agency(
        name=store.name, slug=store.slug, creci=store.creci, origin=origin.rstrip("/")
    )


def _search(query: str | None) -> list[ColumnElement[bool]]:
    text = (query or "").strip()[:60]
    if not text:
        return []
    like = f"%{text.replace('%', '').replace('_', '')}%"
    return [
        or_(
            Property.code.ilike(like), Property.title.ilike(like), Property.neighborhood.ilike(like)
        )
    ]


async def kit_page(
    session: AsyncSession, tenant: Tenant, origin: str, *, query: str | None, page: int, today: date
) -> KitPage:
    """Uma página de imóveis aprovados com o kit de cada um (texto pronto, links e QR)."""
    if tenant.active_snapshot_id is None:
        return KitPage((), 0, 1, 1, None)
    store = await storefront(session, tenant)
    where: list[ColumnElement[bool]] = [
        Property.tenant_id == tenant.id,
        Property.snapshot_id == tenant.active_snapshot_id,
        *_search(query),
    ]
    total = int(await session.scalar(select(func.count()).select_from(Property).where(*where)) or 0)
    pages = max(1, -(-total // PAGE_SIZE))
    current = min(max(page, 1), pages)
    rows = await session.execute(
        select(Property)
        .where(*where)
        .order_by(Property.code)
        .offset((current - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    )
    owner = agency(store, origin)
    items = []
    for row in rows.scalars():
        prop = row.to_data()
        listing = await public_view(session, tenant, store, prop, today)
        try:
            items.append(KitItem(prop, listing, divulgacao.build_kit(listing, prop, owner)))
        except divulgacao.PrivateLeakError:
            continue  # D101: nunca mostra texto que repita o endereço privado
    return KitPage(tuple(items), total, current, pages, store)


async def approved_listing(
    session: AsyncSession, tenant: Tenant, code: str, today: date
) -> tuple[PublicListing, PropertyData, Storefront] | None:
    """Imóvel do catálogo aprovado em uso; `None` para rascunho, retirado ou inexistente."""
    prop = await active_property(session, tenant, code)
    if prop is None:
        return None
    store = await storefront(session, tenant)
    return await public_view(session, tenant, store, prop, today), prop, store
