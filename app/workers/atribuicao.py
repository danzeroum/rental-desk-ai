"""Ponte cross-container: aplica um `AtribuicaoTurismoV1` já autenticado (D136).

1. O `placement_id` acha a imobiliária pela rota global (`tenant_route`, canal `placement`),
   como o slug da Tela-Ponte: nada de papel com BYPASSRLS no caminho da requisição.
2. Sob RLS da imobiliária: a unidade e o vínculo (pelo prefixo de 8 hex da origem assinada).
3. `INSERT ... ON CONFLICT DO NOTHING` em `atribuicao_eventos` (único por `event_id`). Só um
   evento **novo** mexe no SLA e na telemetria; o reenvio responde `ja_processado` sem efeito.
4. `handoff_missed` soma falha e pausa no limite (`partner_sla_paused` na trilha);
   `partner_claimed` zera; `partner_claimed` e `booking_confirmed` entram no funil Descoberta.

Tudo numa transação. Logs só com `trace_id`, tipo e ids opacos.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.audit import append_audit
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain import atribuicao
from app.domain import telemetria_qr as tq
from app.models import AtribuicaoEvento, PartnerCuratedLink, QrTelemetryEvent, Unidade
from app.workers.unidade_quarto import tenant_do_placement

log = get_logger(__name__)


class Resultado(StrEnum):
    APLICADO = "aplicado"
    JA_PROCESSADO = "ja_processado"
    DESCONHECIDO = "desconhecido"
    """Placement ou vínculo que não existem (ou não batem com `origin_tenant_id`)."""


@dataclass(frozen=True)
class Aplicacao:
    resultado: Resultado
    sla_pausado_agora: bool = False


async def _alvos(
    session: AsyncSession, tenant_id: uuid.UUID, evento: atribuicao.AtribuicaoTurismoV1
) -> tuple[Unidade, PartnerCuratedLink] | None:
    unidades = await session.scalars(select(Unidade).where(Unidade.tenant_id == tenant_id))
    unidade = next((u for u in unidades if u.id.hex[:12] == evento.placement_id), None)
    ids = await session.scalars(
        select(PartnerCuratedLink.id).where(PartnerCuratedLink.tenant_id == tenant_id)
    )
    vinculo_id = next((i for i in ids if i.hex[:8] == evento.partner_link_id), None)
    if unidade is None or vinculo_id is None:
        return None
    vinculo = await session.get(PartnerCuratedLink, vinculo_id, with_for_update=True)
    return (unidade, vinculo) if vinculo is not None else None


async def _sla(
    session: AsyncSession, tenant_id: uuid.UUID, vinculo: PartnerCuratedLink,
    evento: atribuicao.AtribuicaoTurismoV1,
) -> bool:  # fmt: skip
    antes = atribuicao.EstadoSla(vinculo.missed_handoffs_streak, vinculo.sla_auto_paused)
    depois = atribuicao.sla_apos(evento.event_type, antes, vinculo.sla_miss_threshold)
    vinculo.missed_handoffs_streak, vinculo.sla_auto_paused = depois.streak, depois.pausado
    pausou = depois.pausado and not antes.pausado
    if pausou:
        await append_audit(
            session, tenant_id=tenant_id, event_type="partner_sla_paused",
            payload={"numero": vinculo.numero, "sequencia": depois.streak,
                     "limite": vinculo.sla_miss_threshold, "trace_id": evento.trace_id},
        )  # fmt: skip
    return pausou


async def _telemetria(
    session: AsyncSession, tenant_id: uuid.UUID, unidade_id: uuid.UUID, vinculo_id: uuid.UUID,
    evento: atribuicao.AtribuicaoTurismoV1,
) -> None:  # fmt: skip
    tipo = atribuicao.TELEMETRIA.get(evento.event_type)
    if tipo is None:
        return
    await session.execute(
        insert(QrTelemetryEvent)
        .values(
            tenant_id=tenant_id,
            occurred_at=evento.occurred_at,
            funil=tq.FUNIL[tipo].value,
            evento=tipo.value,
            unidade_id=unidade_id,
            partner_link_id=vinculo_id,
            idempotency_key=f"atr:{evento.event_id}",
            trace_id=evento.trace_id,
            rule_version=atribuicao.RULE_VERSION,
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "idempotency_key"])
    )


async def registrar(
    sessions: async_sessionmaker[AsyncSession], evento: atribuicao.AtribuicaoTurismoV1
) -> Aplicacao:
    tenant_id = await tenant_do_placement(sessions, evento.placement_id)
    if tenant_id is None or evento.origin_tenant_id not in {None, tenant_id}:
        return Aplicacao(Resultado.DESCONHECIDO)
    async with tenant_session(sessions, tenant_id) as session:
        alvos = await _alvos(session, tenant_id, evento)
        if alvos is None:
            return Aplicacao(Resultado.DESCONHECIDO)
        unidade, vinculo = alvos
        novo = await session.scalar(
            insert(AtribuicaoEvento)
            .values(
                tenant_id=tenant_id,
                occurred_at=evento.occurred_at,
                event_id=evento.event_id,
                event_type=evento.event_type.value,
                unidade_id=unidade.id,
                partner_link_id=vinculo.id,
                trace_id=evento.trace_id,
                estimated_value_cents=evento.estimated_value_cents,
                rule_version=atribuicao.RULE_VERSION,
            )
            .on_conflict_do_nothing(index_elements=["tenant_id", "event_id"])
            .returning(AtribuicaoEvento.id)
        )
        if novo is None:
            resultado = Aplicacao(Resultado.JA_PROCESSADO)
        else:
            pausou = await _sla(session, tenant_id, vinculo, evento)
            await _telemetria(session, tenant_id, unidade.id, vinculo.id, evento)
            resultado = Aplicacao(Resultado.APLICADO, pausou)
    log.info(
        "atribuicao_turismo", trace_id=evento.trace_id, tenant_id=str(tenant_id),
        event_type=evento.event_type.value, resultado=resultado.resultado.value,
        sla_pausado=resultado.sla_pausado_agora, rule_version=atribuicao.RULE_VERSION,
    )  # fmt: skip
    return resultado
