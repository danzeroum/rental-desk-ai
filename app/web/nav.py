"""Contagens e estado do menu lateral do painel (D067), calculados uma vez por requisição.

Uma consulta barata por item, sob RLS da imobiliária da sessão. `para_resolver` conta os tipos de
pendência (não a soma das passagens): é o número do Início no menu, e cada tipo vira um item da
lista "Para resolver" (Fase 4)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.search import FRESHNESS_LIMIT
from app.domain.segment import Rotulos, rotulos
from app.models import CalendarFeed, DataSnapshot, Handoff, Tenant, TenantChannel
from app.models.enums import HandoffStatus, SnapshotStatus, TenantStatus


@dataclass(frozen=True)
class Nav:
    passagens_abertas: int
    planilha_pendentes: int
    datas_alerta: bool
    canais_erro: bool
    implantacao_concluida: bool
    pausado: bool
    rotulo: Rotulos

    @property
    def para_resolver(self) -> int:
        return sum((
            self.passagens_abertas > 0, self.planilha_pendentes > 0, self.datas_alerta,
            self.canais_erro, not self.implantacao_concluida,
        ))  # fmt: skip


async def _count(session: AsyncSession, query: object) -> int:
    return int(await session.scalar(query) or 0)  # type: ignore[call-overload]


async def load_nav(session: AsyncSession, tenant: Tenant, now: datetime) -> Nav:
    opened = await _count(session, select(func.count()).select_from(Handoff).where(
        Handoff.status == HandoffStatus.OPEN))  # fmt: skip
    drafts = await _count(session, select(func.count()).select_from(DataSnapshot).where(
        DataSnapshot.status == SnapshotStatus.DRAFT))  # fmt: skip
    failing_feeds = await _count(session, select(func.count()).select_from(CalendarFeed).where(
        CalendarFeed.consecutive_failures > 0))  # fmt: skip
    stopped = await _count(session, select(func.count()).select_from(TenantChannel).where(
        TenantChannel.channel == "telegram", TenantChannel.enabled.is_(True),
        TenantChannel.webhook_registered_at.is_(None)))  # fmt: skip
    updated = tenant.availability_updated_at
    stale = updated is None or now - updated > FRESHNESS_LIMIT
    return Nav(
        passagens_abertas=opened, planilha_pendentes=drafts,
        datas_alerta=stale or failing_feeds > 0, canais_erro=stopped > 0,
        implantacao_concluida=tenant.status == TenantStatus.ACTIVE,
        pausado=tenant.paused_at is not None, rotulo=rotulos(),
    )  # fmt: skip
