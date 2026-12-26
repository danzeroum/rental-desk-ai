"""`cost_events` e o disjuntor do teto mensal (D135), a fonte única de **custo** do LLM.

O livro de decisoes (D123) continua a fonte de turnos e tokens; aqui fica uma linha por turno que
chamou o LLM, com `cost_brl` (`NUMERIC(12,6)`) calculado pela tabela de preço do ambiente, ligada
ao turno pelo mesmo `correlation_id` (`trace_id` e `idempotency_key`). Reprocessar o turno não
duplica (`ON CONFLICT DO NOTHING`).

A partir do PR B (pilares BTV), este módulo também avalia a cota determinística dos pilotos com
`btv-meter`: inteiros em `cost_micros`, idempotência por evento/janela UTC e escada
aviso → desaceleração → bloqueio, sem nunca derrubar a Ficha Web estática.

Tudo fail-open: erro ao ler o gasto nunca pausa o atendimento; erro ao gravar só vira log.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.workers.deadman import alertar_deadman

if TYPE_CHECKING:
    from btv_meter.models import Policy
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain import cota_pilotos, custos
from app.domain.decision_ledger import DecisionRecord
from app.models import CostEvent, Message, Tenant

log = get_logger(__name__)

_MAX_JANELAS_VISTAS = 8192  # higiene de marcadores absorvidos (processo longo)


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

    # --- Cota determinística dos pilotos (PR B · btv-meter) -------------------

    def _politicas_por_teto(self) -> dict[str, Policy]:
        """Cache por valor de teto (instâncias da política são imutáveis)."""
        cache: dict[str, Policy] = self.__dict__.setdefault("_cota_politicas", {})
        return cache

    async def _contadores_do_dia(self, tenant_id: uuid.UUID, dia_utc: datetime) -> tuple[int, int]:
        """Turnos com LLM e saidas enviadas desde o inicio do dia UTC.

        Os dois vêm das fontes canônicas já existentes (`cost_events`, `message`);
        nenhuma contagem nova é criada aqui — só lida.
        """
        async with tenant_session(self.sessions, tenant_id) as session:
            turnos = await session.scalar(
                select(func.count())
                .select_from(CostEvent)
                .where(
                    CostEvent.tenant_id == tenant_id,
                    CostEvent.created_at >= dia_utc,
                    CostEvent.is_test_drive.is_(False),
                )
            )
            saidas = await session.scalar(
                select(func.count())
                .select_from(Message)
                .where(
                    Message.tenant_id == tenant_id,
                    Message.direction == "out",
                    Message.created_at >= dia_utc,
                )
            )
        return int(turnos or 0), int(saidas or 0)

    async def avaliar_cota(
        self,
        tenant_id: uuid.UUID,
        agora: datetime,
        *,
        pedido_llm: int = 1,
    ) -> dict[str, Any]:
        """Avalia a cota do piloto (day units + teto de custo em inteiros).

        Retorna `{"acao": ..., "bloqueio": bool, "decisoes": {...}}`; sem teto configurado o
        piloto não entra no regime de cota (retorna `sem_teto`) — a Ficha Web continua sempre no ar.
        Reavaliações repetidas (retry/rede) absorvidas pelo marcador de idempotência.
        """
        try:
            async with tenant_session(self.sessions, tenant_id) as session:
                teto = await session.scalar(
                    select(Tenant.cost_cap_monthly_brl).where(Tenant.id == tenant_id)
                )
                gasto = await gasto_do_mes(session, tenant_id, agora)
        except SQLAlchemyError as exc:
            log.warning("cota_indisponivel", error_type=type(exc).__name__)
            return {"acao": "indisponivel", "bloqueio": False}
        if teto is None:
            return {"acao": "sem_teto", "bloqueio": False}

        politicas = self._politicas_por_teto()
        chave = str(teto)
        if chave not in politicas:
            politicas[chave] = cota_pilotos.montar_politica(
                cota_pilotos.LimitesPiloto.com_teto_brl(teto)
            )
        politica = politicas[chave]

        dia_utc = _inicio_do_dia_utc(agora)
        turnos, saidas = await self._contadores_do_dia(tenant_id, dia_utc)
        custo_micros = cota_pilotos.micros_brl(gasto)

        unidades = {
            cota_pilotos.METRIC_LLM_TURNS: (turnos, pedido_llm),
            cota_pilotos.METRIC_OUTBOUND: (saidas, 0),
        }
        custos_unidade = {
            cota_pilotos.METRIC_LLM_TURNS: (custo_micros, 0),
            cota_pilotos.METRIC_OUTBOUND: (custo_micros, 0),
        }
        decisoes = cota_pilotos.decidir_cota(
            politica,
            tenant_ref=str(tenant_id),
            unidades=unidades,
            agora=agora.astimezone(UTC),
            custos=custos_unidade,
        )
        acoes = {m: d.action for m, d in decisoes.items()}
        bloqueio = cota_pilotos.houve_bloqueio(decisoes)
        nivel = cota_pilotos.nivel_escada(decisoes)
        # Idempotência de observação: um registro por metrica/janela (retries não duplicam).
        for metrica, decisao in decisoes.items():
            marcador = f"{decisao.policy_id}:{metrica}:{dia_utc.strftime('%Y-%m-%d')}"
            if self._marcador_absorvido(marcador):
                continue
            log.info(
                "cota_pilotos_avaliada",
                tenant_id=str(tenant_id),
                metric_name=metrica,
                acao=decisao.action,
                atual=decisao.current_usage,
                projetado=decisao.projected_usage,
                limite=decisao.hard_limit,
                orçamento_excedido=decisao.budget_exceeded,
            )  # fmt: skip
        return {"acao": nivel, "bloqueio": bloqueio, "decisoes": acoes}

    def _marcador_absorvido(self, marcador: str) -> bool:
        """Primeira vez que um marcador é visto retorna `False`; repetições da mesma janela
        UTC retornam `True` (retries/rede não duplicam contagem nem registro)."""
        vistas: dict[str, datetime] = self.__dict__.setdefault("_cota_janelas", {})
        agora = datetime.now(UTC)
        vencimento = vistas.get(marcador)
        if vencimento is not None and agora < vencimento:
            return True
        if len(vistas) > _MAX_JANELAS_VISTAS:  # pragma: no cover - higiene em processos longos
            vistas.clear()
        vistas[marcador] = agora.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
            days=1
        )
        return False


def _inicio_do_dia_utc(agora: datetime) -> datetime:
    """Primeiro instante do dia UTC que contém `agora` (mesma janela dos contadores)."""
    local = agora.astimezone(UTC)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


async def telemetria_janela(
    sessions: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    inicio: datetime,
    fim: datetime,
) -> dict[str, Any]:
    """Resumo semanal/operacional agregado **por tenant**, Zero-PII.

    Só metadados agregados (turnos com LLM, saidas enviadas, micros gastos); nenhum conteúdo
    de conversa existe nesta trilha — nem na fonte, nem aqui. É a forma auditável do resumo
    previsto no playbook do btv-meter.
    """
    async with tenant_session(sessions, tenant_id) as session:
        turnos = await session.scalar(
            select(func.count())
            .select_from(CostEvent)
            .where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.created_at >= inicio,
                CostEvent.created_at < fim,
                CostEvent.is_test_drive.is_(False),
            )
        )
        saidas = await session.scalar(
            select(func.count())
            .select_from(Message)
            .where(
                Message.tenant_id == tenant_id,
                Message.direction == "out",
                Message.created_at >= inicio,
                Message.created_at < fim,
            )
        )
        gasto = await session.scalar(
            select(func.coalesce(func.sum(CostEvent.cost_brl), 0)).where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.created_at >= inicio,
                CostEvent.created_at < fim,
                CostEvent.is_test_drive.is_(False),
            )
        )
    eventos = [
        {
            "tenant_ref": str(tenant_id),
            "metric_name": cota_pilotos.METRIC_LLM_TURNS,
            "quantity": int(turnos or 0),
            "cost_micros": cota_pilotos.micros_brl(gasto if gasto is not None else Decimal(0)),
        },
        {
            "tenant_ref": str(tenant_id),
            "metric_name": cota_pilotos.METRIC_OUTBOUND,
            "quantity": int(saidas or 0),
            "cost_micros": 0,
        },
    ]
    return cota_pilotos.resumo_operacional_zeropi(eventos, inicio=inicio, fim=fim)


async def pilotos_com_teto(ops_engine: AsyncEngine) -> list[uuid.UUID]:
    """Imobiliárias sob o regime de cota (teto mensal configurado) que atendem de verdade."""
    async with ops_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT id FROM tenant"
                " WHERE cost_cap_monthly_brl IS NOT NULL AND status = 'active'"
                " ORDER BY name"
            )
        )
        return [row[0] for row in rows]


# Semanas já emitidas no processo vivo (at-least-once por semana ISO/imobiliária).
_SEMANAS_EMITIDAS: set[str] = set()


async def run_cota_telemetria(
    sessions: async_sessionmaker[AsyncSession], ops_engine: AsyncEngine
) -> int:
    """Emite o resumo semanal operacional Zero-PII dos pilotos sob cota (PR B · btv-meter).

    Uma linha por imobiliária, apenas metadados agregados; nenhuma conversa existe nesta trilha.
    Repetições dentro da mesma semana ISO são absorvidas pelo próprio processo.
    """
    agora = datetime.now(UTC)
    semana = agora.strftime("%G-%V")
    total = 0
    for tenant_id in await pilotos_com_teto(ops_engine):
        chave = f"{tenant_id}:{semana}"
        if chave in _SEMANAS_EMITIDAS:
            continue
        inicio = agora - timedelta(days=7)
        resumo = await telemetria_janela(sessions, tenant_id, inicio, agora)
        totais = resumo["totais"]
        log.info(
            "cota_pilotos_semanal",
            tenant_id=str(tenant_id),
            semana=semana,
            turnos=totais[cota_pilotos.METRIC_LLM_TURNS],
            saidas=totais[cota_pilotos.METRIC_OUTBOUND],
            custo_micros=totais[cota_pilotos.METRIC_COST_MICROS],
            versao=resumo["versao"],
        )  # fmt: skip
        _SEMANAS_EMITIDAS.add(chave)
        total += 1
    await alertar_deadman("weekly_pilots")
    return total
