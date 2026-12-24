"""Modo demonstração (RF25): "Imobiliária Demo Riviera" com 10 casas fictícias.

`make seed-demo` cria (ou renova) a imobiliária de demonstração: dados da temporada
corrente aprovados, imobiliária ativa e marcada `is_demo` (não recebe lembrete nem
relatório, e o painel avisa que os dados são fictícios). Com o número de teste da Meta,
o assistente atende de verdade: `make seed-demo PNID=<phone_number_id>` com o token na
variável `DEMO_WHATSAPP_TOKEN` do shell (nunca em argumento nem no código).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.link_checker import FakeLinkChecker
from app.core.crypto import Keyring
from app.core.rls import global_session, route_session, tenant_session
from app.domain.modality import Modality
from app.importer.convert import Conversion, Mode, convert_catalog
from app.importer.listing_sample import LISTING_TENANT_NAME, build_listing_sample
from app.importer.model import BlockData, RateData, WorkbookData
from app.importer.sample import DEMO_TENANT_NAME, build_sample
from app.importer.service import approve_snapshot, prepare_import, save_draft
from app.importer.workbook import build_workbook
from app.models import (
    AppUser,
    DataSnapshot,
    Property,
    Rate,
    Tenant,
    TenantMember,
    TenantRoute,
    WhatsAppAccount,
)
from app.models.enums import MemberRole, TenantStatus
from app.onboarding import SLUG_CHANNEL, create_tenant, slugify
from app.workers.channel import seal_token

DEMO_GESTOR_EMAIL = "gestor-demo@rentaldesk.invalid"
"""Domínio reservado (.invalid): ninguém recebe e-mail; o operador entra como suporte."""
WHATSAPP_CHANNEL = "whatsapp"


class DemoError(Exception):
    pass


@dataclass(frozen=True)
class DemoResult:
    tenant_id: uuid.UUID
    slug: str
    created: bool
    snapshot_version: int
    phone_connected: bool


def season_year(today: date) -> int:
    """Temporada de dezembro a março: em janeiro-março ainda vale a do ano anterior."""
    return today.year if today.month >= 4 else today.year - 1  # noqa: PLR2004


async def existing_tenant(app: async_sessionmaker[AsyncSession], slug: str) -> uuid.UUID | None:
    async with route_session(app, SLUG_CHANNEL, slug) as session:
        tenant_id: uuid.UUID | None = await session.scalar(
            select(TenantRoute.tenant_id).where(
                TenantRoute.channel == SLUG_CHANNEL, TenantRoute.external_id == slug
            )
        )
    return tenant_id


async def seed_demo(
    ops: async_sessionmaker[AsyncSession],
    app: async_sessionmaker[AsyncSession],
    keyring: Keyring,
    *,
    now: datetime,
    phone_number_id: str | None = None,
    access_token: str | None = None,
) -> DemoResult:
    if phone_number_id and not access_token:
        raise DemoError("defina DEMO_WHATSAPP_TOKEN no shell para ligar o número de teste")
    slug = slugify(DEMO_TENANT_NAME)
    tenant_id, created = await existing_tenant(app, slug), False
    if tenant_id is None:
        new = await create_tenant(
            ops, app, name=DEMO_TENANT_NAME, gestor_email=DEMO_GESTOR_EMAIL,
            gestor_name="Gestor da demonstração", is_demo=True,
        )  # fmt: skip
        tenant_id, slug, created = new.tenant_id, new.slug, True
    snapshot_version = await load_catalog(
        app, tenant_id, DEMO_GESTOR_EMAIL, build_sample(season_year(now.date())),
        now=now, file_name="demo-riviera.xlsx",
    )  # fmt: skip
    await set_demo_profile(app, tenant_id)
    if phone_number_id and access_token:
        async with tenant_session(app, tenant_id) as session:
            await connect_number(session, keyring, tenant_id, phone_number_id, access_token)
    return DemoResult(tenant_id, slug, created, snapshot_version, bool(phone_number_id))


DEMO_PROFILE: Final = {
    "business_hours": "Segunda a sábado, das 9h às 18h",
    "service_region": "Bertioga e Riviera de São Lourenço",
}
"""Perfil institucional das imobiliárias fictícias (D058): sem endereço, telefone nem CRECI
inventados — a pergunta de endereço mostra a resposta "confirmo com a equipe"."""


async def set_demo_profile(app: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID) -> None:
    async with tenant_session(app, tenant_id) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(institutional_profile=DEMO_PROFILE)
        )


LISTING_GESTOR_EMAIL = "gestor-demo-litoral@rentaldesk.invalid"
LISTING_MODALITIES_DEMO = [Modality.LOCACAO_ANUAL.value, Modality.VENDA.value]


async def seed_listing_demo(
    ops: async_sessionmaker[AsyncSession],
    app: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
) -> DemoResult:
    """ "Imobiliária Demo Litoral": só venda e locação anual, catálogo fictício (D052)."""
    slug = slugify(LISTING_TENANT_NAME)
    tenant_id, created = await existing_tenant(app, slug), False
    if tenant_id is None:
        new = await create_tenant(
            ops, app, name=LISTING_TENANT_NAME, gestor_email=LISTING_GESTOR_EMAIL,
            gestor_name="Gestor da demonstração", is_demo=True,
        )  # fmt: skip
        tenant_id, slug, created = new.tenant_id, new.slug, True
    version = await load_catalog(
        app, tenant_id, LISTING_GESTOR_EMAIL, build_listing_sample(), now=now,
        file_name="demo-litoral.xlsx",
    )  # fmt: skip
    async with tenant_session(app, tenant_id) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(modalities=LISTING_MODALITIES_DEMO)
        )
    await set_demo_profile(app, tenant_id)
    return DemoResult(tenant_id, slug, created, version, phone_connected=False)


async def load_catalog(
    app: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, gestor_email: str,
    workbook: WorkbookData, *, now: datetime, file_name: str, activate: bool = True,
) -> int:  # fmt: skip
    """Valida e aprova a planilha (como uma importação); com `activate`, deixa a imobiliária
    atendendo. Devolve a versão."""
    report = await prepare_import(
        build_workbook(workbook), today=now.date(), link_checker=FakeLinkChecker()
    )
    if not report.ok:
        problems = "; ".join(i.describe() for i in report.errors[:3])
        raise DemoError(f"a planilha convertida não passou na validação: {problems}")
    async with global_session(app) as session:
        gestor_id = await session.scalar(select(AppUser.id).where(AppUser.email == gestor_email))
    if gestor_id is None:  # pragma: no cover - criado junto com a imobiliária
        raise DemoError("gestor da demonstração não encontrado")
    async with tenant_session(app, tenant_id, user_id=gestor_id) as session:
        draft = await save_draft(
            session, tenant_id=tenant_id, user_id=gestor_id, report=report, file_name=file_name
        )
    async with tenant_session(app, tenant_id, user_id=gestor_id) as session:
        snapshot = await approve_snapshot(
            session, tenant_id=tenant_id, snapshot_id=draft.id, user_id=gestor_id, now=now
        )
        if activate:
            await session.execute(
                update(Tenant).where(Tenant.id == tenant_id).values(status=TenantStatus.ACTIVE)
            )
    return snapshot.version


async def connect_number(
    session: AsyncSession, keyring: Keyring, tenant_id: uuid.UUID, pnid: str, token: str,
    *, display_phone: str = "teste da Meta",
) -> None:  # fmt: skip
    sealed = seal_token(keyring, tenant_id, token)
    account = await session.scalar(
        select(WhatsAppAccount).where(WhatsAppAccount.phone_number_id == pnid)
    )
    if account is None:
        session.add(
            WhatsAppAccount(
                tenant_id=tenant_id, phone_number_id=pnid, display_phone=display_phone,
                access_token_enc=sealed, is_test_number=True,
            )
        )  # fmt: skip
        session.add(TenantRoute(channel=WHATSAPP_CHANNEL, external_id=pnid, tenant_id=tenant_id))
    else:
        account.access_token_enc = sealed


# --- Conversão do catálogo de demonstração (D053) ------------------------------------------


@dataclass(frozen=True)
class ConversionResult:
    slug: str
    total: int
    changed: list[Conversion]
    snapshot_version: int | None
    """Versão aprovada com os imóveis convertidos; `None` no ensaio ou sem nada a mudar."""


async def _demo_catalog(
    session: AsyncSession, tenant_id: uuid.UUID
) -> tuple[Tenant, DataSnapshot, WorkbookData]:
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise DemoError("imobiliária não encontrada")
    if not tenant.is_demo:
        raise DemoError(
            f"{tenant.slug} não é imobiliária de demonstração (is_demo = falso): a conversão "
            "inventa preços e nunca roda em catálogo de cliente real"
        )
    snapshot = (
        await session.get(DataSnapshot, tenant.active_snapshot_id)
        if tenant.active_snapshot_id
        else None
    )
    if snapshot is None:
        raise DemoError(f"{tenant.slug} não tem planilha aprovada para converter")
    props = await session.scalars(select(Property).where(Property.snapshot_id == snapshot.id))
    rates = await session.scalars(select(Rate).where(Rate.snapshot_id == snapshot.id))
    data = WorkbookData(
        properties=[p.to_data() for p in props],
        rates=[
            RateData(
                r.property_code,
                r.start_date,
                r.end_date,
                r.daily_cents,
                r.min_nights,
                r.package_name,
                r.package_cents,
                r.package_closed,
                r.cleaning_fee_cents,
            )
            for r in rates
        ],
        blocks=[
            BlockData(
                b["codigo"], date.fromisoformat(b["start_date"]), date.fromisoformat(b["end_date"])
            )
            for b in snapshot.blocks or []
        ],
        rules=dict(snapshot.rules or {}),
    )
    return tenant, snapshot, data


async def _approver(session: AsyncSession) -> uuid.UUID:
    gestor = await session.scalar(
        select(TenantMember.user_id).where(TenantMember.role == MemberRole.GESTOR).limit(1)
    )
    if gestor is None:
        raise DemoError("a imobiliária não tem gestor para registrar a aprovação da nova versão")
    return gestor


async def convert_demo_listings(
    app: async_sessionmaker[AsyncSession],
    slug: str,
    *,
    mode: Mode,
    now: datetime,
    dry_run: bool = False,
) -> ConversionResult:
    """Imóveis só de temporada viram venda/locação anual com valores estimados, numa versão
    nova da planilha (validada, aprovada e na trilha), como uma importação. Idempotente."""
    tenant_id = await existing_tenant(app, slug)
    if tenant_id is None:
        raise DemoError(f"imobiliária {slug!r} não encontrada")
    async with tenant_session(app, tenant_id) as session:
        _, _, data = await _demo_catalog(session, tenant_id)
        approver = await _approver(session)
    conversions = convert_catalog(data.properties, data.rates, mode)
    changed = [c for c in conversions if c.changed]
    if dry_run or not changed:
        return ConversionResult(slug, len(conversions), changed, None)
    converted = WorkbookData(
        properties=[c.after for c in conversions], rates=data.rates, blocks=data.blocks,
        rules=data.rules,
    )  # fmt: skip
    gestor_email = await _email(app, approver)
    version = await load_catalog(
        app, tenant_id, gestor_email, converted, now=now, file_name=f"conversao-{mode}.xlsx",
        activate=False,
    )  # fmt: skip
    return ConversionResult(slug, len(conversions), changed, version)


async def _email(app: async_sessionmaker[AsyncSession], user_id: uuid.UUID) -> str:
    async with global_session(app) as session:
        email = await session.scalar(select(AppUser.email).where(AppUser.id == user_id))
    if email is None:  # pragma: no cover - membro sempre tem usuário
        raise DemoError("gestor não encontrado")
    return email
