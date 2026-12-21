"""`cost_events` e o disjuntor do teto mensal (D135), a fonte única de **custo** do LLM.

O livro de decisões (D123) continua a fonte de turnos e tokens; aqui fica uma linha por turno que
chamou o LLM, com `cost_brl` (`NUMERIC(12,6)`) calculado pela tabela de preço do ambiente, ligada
ao turno pelo mesmo `correlation_id` (`trace_id` e `idempotency_key`). Reprocessar o turno não
duplica (`ON CONFLICT DO NOTHING`).

Tudo fail-open: erro ao ler o gasto nunca pausa o atendimento; erro ao gravar só vira log.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain import custos
from app.domain.decision_ledger import DecisionRecord
from app.models import CostEvent, Tenant

log = get_logger(__name__)


async def gasto_do_mes(session: AsyncSession, tenant_id: uuid.UUID, agora: datetime) -> Decimal:
    total = await session.scalar(
        select(func.coalesce(func.sum(CostEvent.cost_brl), 0)).where(
            CostEvent.tenant_id == tenant_id,
            CostEvent.created_at >= custos.inicio_do_mes(agora),
            CostEvent.is_test_drive.is_(False),
        )
    )
    return Decimal(total or 0)


@dataclass
class CustosService:
    sessions: async_sessionmaker[AsyncSession]
    provider: str
    tabela: custos.PrecoModelo | None

    @classmethod
    def from_settings(
        cls, sessions: async_sessionmaker[AsyncSession], settings: Settings
    ) -> CustosService:
        tabela = custos.preco(
            settings.llm_preco_brl_por_mtok_entrada, settings.llm_preco_brl_por_mtok_saida
        )
        return cls(sessions, str(settings.llm_provider.value), tabela)

    async def pausado(self, tenant_id: uuid.UUID, agora: datetime) -> bool:
        """Teto mensal atingido? Sem teto ou sem preço configurado: nunca pausa."""
        try:
            async with tenant_session(self.sessions, tenant_id) as session:
                teto = await session.scalar(
                    select(Tenant.cost_cap_monthly_brl).where(Tenant.id == tenant_id)
                )
                if teto is None:
                    return False
                gasto = await gasto_do_mes(session, tenant_id, agora)
        except SQLAlchemyError as exc:
            log.warning("custo_teto_indisponivel", error_type=type(exc).__name__)
            return False
        atingido = custos.teto_atingido(gasto, teto)
        if atingido:
            log.warning(
                "llm_pausado_por_teto", tenant_id=str(tenant_id), motivo=custos.MOTIVO_TETO,
                rule_version=custos.RULE_VERSION,
            )  # fmt: skip
        return atingido

    def evento(self, record: DecisionRecord) -> custos.EventoCusto | None:
        """Só turno que chamou o LLM gera custo (pausa por teto e template puro não geram)."""
        if record.tokens_in + record.tokens_out <= 0:
            return None
        chave = record.correlation_id[:64]
        return custos.EventoCusto(
            provider=self.provider, model=record.llm_model, tokens_in=record.tokens_in,
            tokens_out=record.tokens_out, latency_ms=record.latency_ms,
            cost_brl=custos.custo_brl(record.tokens_in, record.tokens_out, self.tabela),
            trace_id=chave, idempotency_key=chave, is_test_drive=record.is_test_drive,
        )  # fmt: skip

    async def registrar(self, tenant_id: uuid.UUID, record: DecisionRecord) -> bool:
        evento = self.evento(record)
        if evento is None:
            return False
        statement = (
            insert(CostEvent)
            .values(tenant_id=tenant_id, **evento.model_dump())
            .on_conflict_do_nothing(index_elements=["tenant_id", "idempotency_key"])
        )
        try:
            async with tenant_session(self.sessions, tenant_id) as session:
                await session.execute(statement)
        except SQLAlchemyError as exc:
            log.warning("custo_registro_falhou", error_type=type(exc).__name__)
            return False
        log.info(
            "custo_llm", trace_id=evento.trace_id, tenant_id=str(tenant_id),
            rule_version=evento.rule_version, sem_preco=evento.cost_brl is None,
        )  # fmt: skip
        return True
