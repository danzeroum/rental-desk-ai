"""Contagens e estado do menu lateral do painel (D072), calculados uma vez por requisição.

Consultas baratas, sob RLS da imobiliária da sessão. `load_pendencias` lê os fatos da lista "Para
resolver" do Início (D073) e o menu conta os itens dessa mesma lista: o número ao lado de "Início"
e a lista nunca discordam."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.expedicao import ABERTOS
from app.domain.notices import summary_text
from app.domain.onboarding import current, steps
from app.domain.para_resolver import Falha, Pendencias, montar_fila
from app.domain.segment import Rotulos, rotulos
from app.models import (
    CalendarFeed,
    DataSnapshot,
    Handoff,
    KitExpedicao,
    SheetLink,
    Tenant,
    TenantChannel,
)
from app.models.comercial import ComercialInteressado, InteressadoStatus, TenantMode
from app.models.enums import HandoffStatus, SnapshotStatus, TenantStatus
from app.workers.calendars import ALERT_AFTER_FAILURES as FEED_ALERT
from app.workers.sheets import ALERT_AFTER_FAILURES as SHEET_ALERT

DATAS_HREFS = frozenset({"/painel/bloqueios", "/painel/calendarios"})


@dataclass(frozen=True)
class Nav:
    passagens_abertas: int
    planilha_pendentes: int
    datas_alerta: bool
    canais_erro: bool
    implantacao_concluida: bool
    pausado: bool
    rotulo: Rotulos
    para_resolver: int = 0
    """Itens da lista "Para resolver" (tipos de pendência, não a soma das passagens)."""
    comercial: bool = False
    """Tenant Zero (`tenant_mode = comercial_saas`, D130): mostra a caixa de Interessados."""
    interessados_pendentes: int = 0
    expedicao: bool = False
    """A imobiliária tem envelope do Kit Físico (D131): mostra a fila "Expedição Correios"."""
    expedicoes_abertas: int = 0
    kit: bool = False
    """Plano com Kit Físico ativado pela operação (D131): mostra "Meu Kit Físico"."""


async def _count(session: AsyncSession, query: object) -> int:
    return int(await session.scalar(query) or 0)  # type: ignore[call-overload]


async def _onboarding(
    session: AsyncSession, tenant: Tenant, now: datetime
) -> tuple[int, int, str] | None:
    if tenant.status == TenantStatus.ACTIVE:
        return None
    from app.web.routes_onboarding import onboarding_facts  # noqa: PLC0415 (ciclo com context)

    all_steps = steps(await onboarding_facts(session, tenant), now)
    nxt = current(all_steps)
    if nxt is None:
        return None
    return sum(s.done for s in all_steps), len(all_steps), nxt.title


def _falha(nome: str, row: CalendarFeed | SheetLink) -> Falha:
    return Falha(nome, row.consecutive_failures, row.last_success_at, row.last_error)


async def load_pendencias(session: AsyncSession, tenant: Tenant, now: datetime) -> Pendencias:
    """Fatos da lista "Para resolver"; reusa as mesmas condições das telas de cada área."""
    opened = await _count(session, select(func.count()).select_from(Handoff).where(
        Handoff.status == HandoffStatus.OPEN))  # fmt: skip
    oldest = await session.scalar(select(Handoff).where(Handoff.status == HandoffStatus.OPEN)
                                  .order_by(Handoff.created_at).limit(1))  # fmt: skip
    drafts = (
        await session.execute(
            select(DataSnapshot.version, DataSnapshot.id)
            .where(DataSnapshot.status == SnapshotStatus.DRAFT)
            .order_by(DataSnapshot.version.desc())
        )
    ).all()
    feeds = (
        await session.execute(
            select(CalendarFeed)
            .where(CalendarFeed.consecutive_failures >= FEED_ALERT)
            .order_by(CalendarFeed.property_code)
        )
    ).scalars()
    sheet = await session.scalar(
        select(SheetLink).where(SheetLink.consecutive_failures >= SHEET_ALERT)
    )
    telegram = await session.scalar(select(TenantChannel).where(
        TenantChannel.channel == "telegram", TenantChannel.enabled.is_(True),
        TenantChannel.webhook_registered_at.is_(None)))  # fmt: skip
    return Pendencias(
        telegram_parado=telegram is not None,
        telegram_ultimo_envio=telegram.last_outbound_at if telegram else None,
        passagens_abertas=opened,
        passagem_mais_antiga=oldest.created_at if oldest else None,
        passagem_resumo=summary_text(oldest.summary) if oldest and oldest.summary else None,
        pessoa_equipe=rotulos().pessoa_equipe,
        datas_atualizadas=tenant.availability_updated_at,
        rascunhos=tuple((version, str(snapshot_id)) for version, snapshot_id in drafts),
        calendarios_falhando=tuple(_falha(f.property_code, f) for f in feeds),
        planilha_google=_falha("planilha", sheet) if sheet else None,
        implantacao=await _onboarding(session, tenant, now),
    )  # fmt: skip


async def load_nav(session: AsyncSession, tenant: Tenant, now: datetime) -> Nav:
    p = await load_pendencias(session, tenant, now)
    fila = montar_fila(p, now)
    comercial = tenant.tenant_mode == TenantMode.COMERCIAL_SAAS
    pendentes = 0
    if comercial:
        pendente = ComercialInteressado.status == InteressadoStatus.PENDENTE
        pendentes = await _count(
            session, select(func.count()).select_from(ComercialInteressado).where(pendente)
        )
    envelopes = await _count(session, select(func.count()).select_from(KitExpedicao))
    abertas = 0
    if envelopes:
        aberto = KitExpedicao.status.in_([s.value for s in ABERTOS])
        abertas = await _count(
            session, select(func.count()).select_from(KitExpedicao).where(aberto)
        )
    return Nav(
        passagens_abertas=p.passagens_abertas, planilha_pendentes=len(p.rascunhos),
        datas_alerta=any(item.acao_href in DATAS_HREFS for item in fila),
        canais_erro=p.telegram_parado,
        implantacao_concluida=tenant.status == TenantStatus.ACTIVE,
        pausado=tenant.paused_at is not None, rotulo=rotulos(), para_resolver=len(fila),
        comercial=comercial, interessados_pendentes=pendentes,
        expedicao=envelopes > 0, expedicoes_abertas=abertas,
        kit=(tenant.plano_tier is not None and not tenant.is_demo) or envelopes > 0,
    )  # fmt: skip
