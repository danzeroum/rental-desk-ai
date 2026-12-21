"""Pulso operacional do Atlas BPM (D134): contagens agregadas, sem dado pessoal.

Mesmo caminho de leitura do Cockpit (D122): papel da aplicação, lista de imobiliárias pela
política `tenant_operator_read` e números de cada uma em `tenant_session` (RLS). O resultado
**só tem somas por estado**: nenhum nome, id, telefone, e-mail, slug, endereço ou hash sai daqui.
É a diferença, na tela, entre a definição do processo (Atlas) e as instâncias reais (Pulso).
"""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import TIMEZONE
from app.core.db import ping_database
from app.core.logging import get_logger
from app.core.redis import ping_redis
from app.core.rls import global_session, tenant_session
from app.domain import custos
from app.domain.report import week_before
from app.models import (
    AtribuicaoEvento,
    AuditLog,
    Conversation,
    CostEvent,
    Handoff,
    KitExpedicao,
    PartnerCuratedLink,
    QrTelemetryEvent,
    Tenant,
    Unidade,
)
from app.models.comercial import ComercialInteressado
from app.models.enums import HandoffStatus
from app.models.kit_fisico import KitFisicoOrder
from app.models.proposal import Proposal
from app.workers import resumo_quarto
from app.workers.custos import gasto_do_mes
from app.workers.operator_health import probe

log = get_logger(__name__)

FORMATO: Final = "atlas-pulso-v3"
JANELA_QR: Final = timedelta(days=30)
CONTADORES: Final = (
    ("propostas", Proposal),
    ("kit_pedidos", KitFisicoOrder),
    ("expedicoes", KitExpedicao),
    ("interessados", ComercialInteressado),
)


async def _por_status(session: AsyncSession, model: Any) -> Counter[str]:
    rows = await session.execute(select(model.status, func.count()).group_by(model.status))
    return Counter({str(status): int(total) for status, total in rows.all()})


async def _da_imobiliaria(session: AsyncSession, now: datetime) -> dict[str, Counter[str]]:
    out: dict[str, Counter[str]] = {
        nome: await _por_status(session, model) for nome, model in CONTADORES
    }
    takeovers = await session.scalar(
        select(func.count()).select_from(Conversation).where(Conversation.muted_until > now)
    )
    abertas = await session.scalar(
        select(func.count()).select_from(Handoff).where(Handoff.status == HandoffStatus.OPEN)
    )
    out["conversas"] = Counter({"takeover_ativo": int(takeovers or 0)})
    out["passagens"] = Counter({"abertas": int(abertas or 0)})
    out.update(await _unidade_quarto(session, now))
    return out


async def _unidade_quarto(session: AsyncSession, now: datetime) -> dict[str, Counter[str]]:
    """D135: unidades, funis do QR (Utilidade vs Descoberta), travas dos parceiros e custos."""
    unidades = await session.execute(select(Unidade.ativo, func.count()).group_by(Unidade.ativo))
    funis = await session.execute(
        select(QrTelemetryEvent.funil, func.count())
        .where(QrTelemetryEvent.occurred_at >= now - JANELA_QR)
        .group_by(QrTelemetryEvent.funil)
    )
    parceiros: Counter[str] = Counter()
    for link in (await session.execute(select(PartnerCuratedLink))).scalars():
        parceiros[_trava(link)] += 1
    mes = custos.inicio_do_mes(now)
    com_preco, sem_preco = (
        await session.execute(
            select(
                func.count(CostEvent.cost_brl),
                func.count().filter(CostEvent.cost_brl.is_(None)),
            ).where(CostEvent.created_at >= mes)
        )
    ).one()
    pausados = await session.scalar(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.event_type == "response_sent", AuditLog.created_at >= mes,
            AuditLog.payload["llm_cost_cap"].astext == "true",
        )
    )  # fmt: skip
    return {
        **await _ponte(session, now),
        "unidades": Counter({"ativas" if ativo else "inativas": int(n) for ativo, n in unidades}),
        "telemetria_qr_30d": Counter({str(funil): int(n) for funil, n in funis}),
        "parceiros": parceiros,
        "custos_llm_mes": Counter(
            {
                "turnos_com_custo": int(com_preco or 0),
                "turnos_sem_preco": int(sem_preco or 0),
                "turnos_pausados_por_teto": int(pausados or 0),
            }
        ),
    }


async def _ponte(session: AsyncSession, now: datetime) -> dict[str, Counter[str]]:
    """D136: eventos da ponte com o turismo (30 dias), fonte do frescor e o resumo de 4 linhas
    da semana anterior somado entre as imobiliárias (só contagens e centavos)."""
    eventos = await session.execute(
        select(AtribuicaoEvento.event_type, func.count())
        .where(AtribuicaoEvento.occurred_at >= now - JANELA_QR)
        .group_by(AtribuicaoEvento.event_type)
    )
    ical: Counter[str] = Counter()
    for link in (await session.execute(select(PartnerCuratedLink))).scalars():
        if link.ical_url_enc is not None:
            ical["falhando" if link.ical_consecutive_failures else "conectado"] += 1
    semana = await resumo_quarto.contagem(session, week_before(now.astimezone(TIMEZONE).date()))
    return {
        "ponte_turismo_30d": Counter({str(tipo): int(n) for tipo, n in eventos}),
        "parceiros_ical": ical,
        "resumo_quarto_semana": Counter(semana.to_json()) if semana is not None else Counter(),
    }


def _trava(link: PartnerCuratedLink) -> str:
    """Qual das 3 travas segura o cartão (a primeira que falhar), ou `visivel`."""
    if not link.active:
        return "inativo"
    if link.sla_auto_paused:
        return "pausado_por_sla"
    return "visivel" if link.freshness_ok else "sob_consulta_sem_frescor"


async def _teto(session: AsyncSession, tenant: Tenant, now: datetime, *, preco: bool) -> str:
    """Estado do teto mensal (D139): sem_teto, sem_preco, abaixo, alerta_70 ou atingido."""
    if tenant.cost_cap_monthly_brl is None:
        return custos.EstadoTeto.SEM_TETO.value
    gasto = await gasto_do_mes(session, tenant.id, now)
    estado = custos.estado_teto(gasto, tenant.cost_cap_monthly_brl, preco_configurado=preco)
    if estado is custos.EstadoTeto.ALERTA_70:
        log.warning("custo_alerta_70", tenant_id=str(tenant.id), rule_version=custos.RULE_VERSION)
    return estado.value


async def _force_rls(session: AsyncSession) -> int:
    """Tabelas com `FORCE ROW LEVEL SECURITY` no catálogo do Postgres (leitura pública)."""
    total = await session.scalar(
        text("SELECT count(*) FROM pg_class WHERE relkind = 'r' AND relforcerowsecurity")
    )
    return int(total or 0)


async def coletar(
    *,
    sessions: async_sessionmaker[AsyncSession],
    engine: AsyncEngine,
    redis: Redis,
    git_sha: str | None,
    probe_seconds: float,
    preco_configurado: bool = False,
    now: datetime,
    user_id: uuid.UUID | None,
) -> dict[str, Any]:
    postgres, redis_probe = await asyncio.gather(
        probe("postgres", lambda: ping_database(engine), probe_seconds),
        probe("redis", lambda: ping_redis(redis), probe_seconds),
    )
    base: dict[str, Any] = {
        "formato": FORMATO,
        "gerado_em": now.isoformat(timespec="seconds"),
        "versao_app": git_sha or None,
        "servicos": {
            "postgres": {"ok": postgres.ok, "latencia_ms": postgres.latency_ms},
            "redis": {"ok": redis_probe.ok, "latencia_ms": redis_probe.latency_ms},
        },
    }
    if not postgres.ok:
        return {**base, "disponivel": False}
    async with global_session(sessions, user_id=user_id) as session:
        tenants = list((await session.execute(select(Tenant))).scalars())
        force = await _force_rls(session)
    soma: dict[str, Counter[str]] = {}
    tetos: Counter[str] = Counter()
    for tenant in tenants:
        async with tenant_session(sessions, tenant.id, user_id=user_id) as session:
            for chave, contagem in (await _da_imobiliaria(session, now)).items():
                soma.setdefault(chave, Counter()).update(contagem)
            tetos[await _teto(session, tenant, now, preco=preco_configurado)] += 1
    return {
        **base,
        "disponivel": True,
        "imobiliarias": {
            "total": len(tenants),
            "por_status": dict(sorted(Counter(str(t.status) for t in tenants).items())),
            "por_modo": dict(sorted(Counter(str(t.tenant_mode) for t in tenants).items())),
        },
        "tabelas_force_rls": force,
        # D135 (D3): sem tabela de preço no ambiente, `cost_brl` fica nulo e o teto não pausa.
        "custo_preco_configurado": preco_configurado,
        "teto_custo": dict(sorted(tetos.items())),
        **{chave: dict(sorted(c.items())) for chave, c in sorted(soma.items())},
    }
