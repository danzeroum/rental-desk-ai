"""Leitura e contagem da Tela-Ponte `/i/{slug}/{ref}` (D129).

O slug acha a imobiliária pela rota global (`tenant_route`, canal `slug`, sem RLS e sem segredo);
todo o resto roda numa `tenant_session` (RLS) com filtro explícito por `tenant_id`. A decisão
(ativo, retirado, inexistente) é do domínio (`sharing.decide_listing`, DMN-04).

A contagem é um `INSERT ... ON CONFLICT DO UPDATE count = count + 1` numa linha agregada por dia,
imóvel, origem, tipo de visitante e evento. Falha na contagem nunca derruba a página (fail-open,
como o livro de decisões).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.ficha_storage import foto_key
from app.core.config import TIMEZONE
from app.core.logging import get_logger
from app.core.rls import route_session, tenant_session
from app.domain import ficha_web as ficha_dominio
from app.domain import sharing
from app.domain.catalog import PropertyData
from app.domain.lifecycle import OUT_OF_SERVICE
from app.domain.modality import Modality
from app.models import (
    DataSnapshot,
    Property,
    PropertyPhoto,
    Rate,
    ShareCounter,
    Tenant,
    TenantRoute,
)
from app.models.enums import SnapshotStatus
from app.models.tenant import WhatsAppAccount
from app.onboarding import SLUG_CHANNEL
from app.workers import ficha_web
from app.workers.ficha_web import FichaExtra, extras_da_ficha

log = get_logger(__name__)

PUBLISHED: tuple[str, ...] = (SnapshotStatus.APPROVED.value, SnapshotStatus.SUPERSEDED.value)


@dataclass(frozen=True)
class Storefront:
    """O que a imobiliária mostra em público: nome, CRECI, região e o WhatsApp do atendimento."""

    tenant_id: uuid.UUID
    slug: str
    name: str
    creci: str | None
    region: str | None
    whatsapp: str | None
    modalities: tuple[Modality, ...]


@dataclass(frozen=True)
class ListingPage:
    store: Storefront
    availability: sharing.Availability
    listing: sharing.PublicListing | None = None
    similar: tuple[sharing.PublicListing, ...] = ()
    ficha: FichaExtra | None = None
    """D137: galeria, agenda por anúncio e `og:image` próprio; `None` com o modo `off`."""


async def tenant_by_slug(sessions: async_sessionmaker[AsyncSession], slug: str) -> uuid.UUID | None:
    async with route_session(sessions, SLUG_CHANNEL, slug) as session:
        tenant_id: uuid.UUID | None = await session.scalar(
            select(TenantRoute.tenant_id).where(
                TenantRoute.channel == SLUG_CHANNEL, TenantRoute.external_id == slug
            )
        )
    return tenant_id


def _profile_text(tenant: Tenant, key: str) -> str | None:
    value = (tenant.institutional_profile or {}).get(key)
    return value.strip() if isinstance(value, str) and value.strip() else None


async def storefront(session: AsyncSession, tenant: Tenant) -> Storefront:
    number = await session.scalar(
        select(WhatsAppAccount.display_phone)
        .where(WhatsAppAccount.tenant_id == tenant.id)
        .order_by(WhatsAppAccount.is_test_number, WhatsAppAccount.created_at)
        .limit(1)
    )
    return Storefront(
        tenant_id=tenant.id, slug=tenant.slug, name=tenant.name,
        creci=_profile_text(tenant, "creci"), region=_profile_text(tenant, "service_region"),
        whatsapp=sharing.whatsapp_digits(number),
        modalities=tuple(Modality(m) for m in tenant.modalities or ["temporada"]),
    )  # fmt: skip


async def season_from_cents(
    session: AsyncSession, tenant: Tenant, code: str, today: date
) -> int | None:
    """Menor diária aprovada de um período que ainda não terminou (temporada)."""
    value = await session.scalar(
        select(func.min(Rate.daily_cents)).where(
            Rate.tenant_id == tenant.id,
            Rate.snapshot_id == tenant.active_snapshot_id,
            Rate.property_code == code,
            Rate.end_date > today,
        )
    )
    return int(value) if value is not None else None


async def active_properties(session: AsyncSession, tenant: Tenant) -> list[PropertyData]:
    if tenant.active_snapshot_id is None:
        return []
    rows = await session.execute(
        select(Property)
        .where(Property.tenant_id == tenant.id, Property.snapshot_id == tenant.active_snapshot_id)
        .order_by(Property.code)
    )
    return [p.to_data() for p in rows.scalars()]


async def active_property(session: AsyncSession, tenant: Tenant, code: str) -> PropertyData | None:
    if tenant.active_snapshot_id is None:
        return None
    row = await session.scalar(
        select(Property).where(
            Property.tenant_id == tenant.id,
            Property.snapshot_id == tenant.active_snapshot_id,
            Property.code == code,
        )
    )
    return row.to_data() if row is not None else None


async def last_published(session: AsyncSession, tenant: Tenant, code: str) -> PropertyData | None:
    """O imóvel como estava no último catálogo **aprovado** em que apareceu (rascunho não conta)."""
    row = await session.scalar(
        select(Property)
        .join(DataSnapshot, DataSnapshot.id == Property.snapshot_id)
        .where(
            Property.tenant_id == tenant.id,
            Property.code == code,
            DataSnapshot.status.in_(PUBLISHED),
            DataSnapshot.approved_at.is_not(None),
        )
        .order_by(DataSnapshot.version.desc())
        .limit(1)
    )
    return row.to_data() if row is not None else None


async def public_view(
    session: AsyncSession, tenant: Tenant, store: Storefront, prop: PropertyData, today: date
) -> sharing.PublicListing:
    season = (
        await season_from_cents(session, tenant, prop.code, today)
        if prop.offers(Modality.TEMPORADA)
        else None
    )
    return sharing.public_listing(
        prop, store.modalities, season_from_cents=season, region=store.region
    )


async def load_listing_page(
    sessions: async_sessionmaker[AsyncSession], slug: str, ref: str, now: datetime
) -> ListingPage | None:
    """DMN-04 completo. `None` = 404 (slug, imóvel ou imobiliária fora de serviço: a mesma
    resposta, para não dizer qual dos três falhou)."""
    tenant_id = await tenant_by_slug(sessions, slug)
    if tenant_id is None:
        return None
    today = now.astimezone(TIMEZONE).date()
    async with tenant_session(sessions, tenant_id) as session:
        tenant = await session.scalar(select(Tenant).where(Tenant.id == tenant_id))
        if tenant is None:
            return None
        current = await active_property(session, tenant, ref)
        withdrawn = None if current else await last_published(session, tenant, ref)
        availability = sharing.decide_listing(
            tenant_in_service=tenant.status not in OUT_OF_SERVICE,
            in_active_catalog=current is not None,
            ever_published=withdrawn is not None,
        )
        if availability is sharing.Availability.NOT_FOUND:
            return None
        store = await storefront(session, tenant)
        if current is not None:
            listing = await public_view(session, tenant, store, current, today)
            ficha = await extras_da_ficha(session, tenant, current, now)
            return ListingPage(store, availability, listing, ficha=ficha)
        others = sharing.similar(withdrawn, await active_properties(session, tenant))
        views = tuple([await public_view(session, tenant, store, p, today) for p in others])
        return ListingPage(store, availability, similar=views)


def _hash_confere(row: PropertyPhoto, hash_: str, extensao: str) -> bool:
    if extensao == "webp":
        return row.webp_hash == hash_
    return hash_ in {row.jpg_hash, row.og_hash}


async def foto_publica(
    sessions: async_sessionmaker[AsyncSession], slug: str, code: str, hash_: str, extensao: str
) -> tuple[uuid.UUID, str] | None:
    """(imobiliária, chave no disco) se a foto pode ir a público; senão `None` (404)."""
    tenant_id = await tenant_by_slug(sessions, slug)
    if tenant_id is None:
        return None
    async with tenant_session(sessions, tenant_id) as session:
        tenant = await session.scalar(select(Tenant).where(Tenant.id == tenant_id))
        if tenant is None or tenant.status in OUT_OF_SERVICE:
            return None
        if not ficha_dominio.com_galeria(ficha_dominio.parse(tenant.ficha_web)):
            return None
        if await active_property(session, tenant, code) is None:
            return None
        rows = await ficha_web.fotos_do_imovel(session, tenant_id, code)
    if not any(_hash_confere(r, hash_, extensao) for r in rows):
        return None
    return tenant_id, foto_key(tenant_id, hash_, extensao)


async def count_event(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    key: tuple[str, sharing.Source, sharing.VisitorBucket, sharing.EventType],
    now: datetime,
) -> None:
    """+1 na linha agregada do dia; fail-open (erro vira log, a página segue)."""
    ref, source, bucket, event = key
    values = {
        "tenant_id": tenant_id, "day": now.astimezone(TIMEZONE).date(), "property_ref": ref,
        "source": source.value, "visitor_bucket": bucket.value, "event_type": event.value,
        "count": 1,
    }  # fmt: skip
    statement = insert(ShareCounter).values(**values)
    statement = statement.on_conflict_do_update(
        constraint="uq_share_counter_key", set_={"count": ShareCounter.count + 1}
    )
    try:
        async with tenant_session(sessions, tenant_id) as session:
            await session.execute(statement)
    except SQLAlchemyError as exc:
        log.warning("divulgacao_contagem_falhou", error_type=type(exc).__name__)
