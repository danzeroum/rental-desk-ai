"""Cobrança oficial do fechamento pelo chat do Tenant Zero (D130).

- `estado`: o que o motor lê (etapa, plano, se já tem e-mail/CNPJ, link pendente), sem nunca
  entregar o e-mail ou o CNPJ ao domínio.
- `salvar`: grava a etapa na ficha e o pedido `pendente` da conversa (um só, índice único
  parcial), com e-mail e CNPJ só em `checkout_orders` (RLS, retenção D097).
- `gerar_link`: idempotente. Reaproveita o link já gerado; senão chama o adaptador com a chave
  `{conversa}:{pedido}`, que o provedor também usa para não cobrar duas vezes.
- `evento_pagamento`: aplica o webhook assinado (`pagamento_confirmado`, `cobranca_expirada`,
  `cobranca_cancelada`). Reentrega do mesmo evento não muda nada (`ja_processado`).

Nada de e-mail, CNPJ, valor ou link nos logs nem no livro de decisões.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.cobranca import CobrancaError, CobrancaGateway, PedidoCobranca
from app.core.audit import append_audit
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain.comercial.catalogo import Catalogo, Tier
from app.domain.comercial.fechamento import EstadoFechamento, Etapa
from app.domain.comercial.motor import SaidaFechamento
from app.models import CheckoutOrder, ComercialInteressado
from app.models.comercial import CheckoutStatus, InteressadoStatus

log = get_logger(__name__)
REFERENCIA_SEP: Final = "."


class ResultadoEvento(StrEnum):
    APLICADO = "aplicado"
    JA_PROCESSADO = "ja_processado"
    IGNORADO = "ignorado"
    """Pedido desconhecido, de outro tenant ou já em estado final incompatível."""
    DIVERGENTE = "divergente"
    """Valor ou id externo diferente do pedido: não muda nada e fica no log para conferência."""


class TipoEvento(StrEnum):
    PAGO = "pagamento_confirmado"
    EXPIRADO = "cobranca_expirada"
    CANCELADO = "cobranca_cancelada"


@dataclass(frozen=True, slots=True)
class Aplicado:
    resultado: ResultadoEvento
    conversation_id: uuid.UUID | None = None
    plano: str | None = None


def referencia(tenant_id: uuid.UUID, pedido_id: uuid.UUID) -> str:
    return f"{tenant_id}{REFERENCIA_SEP}{pedido_id}"


def ler_referencia(valor: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    try:
        tenant, pedido = valor.split(REFERENCIA_SEP)
        return uuid.UUID(tenant), uuid.UUID(pedido)
    except ValueError:
        return None


async def pedido_pendente(
    session: AsyncSession, conversation_id: uuid.UUID, *, travar: bool = False
) -> CheckoutOrder | None:
    query = select(CheckoutOrder).where(
        CheckoutOrder.conversation_id == conversation_id,
        CheckoutOrder.status == CheckoutStatus.PENDENTE,
    )
    pedido: CheckoutOrder | None = await session.scalar(
        query.with_for_update() if travar else query
    )
    return pedido


def estado(row: ComercialInteressado | None, pedido: CheckoutOrder | None) -> EstadoFechamento:
    if row is None:
        return EstadoFechamento()
    etapa = Etapa(row.fechamento_etapa)
    plano = Tier(row.fechamento_plano) if row.fechamento_plano else None
    return EstadoFechamento(
        etapa=etapa, plano=plano,
        tem_email=bool(pedido and pedido.email), tem_cnpj=bool(pedido and pedido.cnpj),
        link_pagamento=pedido.link_url if pedido else None,
    )  # fmt: skip


async def salvar(
    session: AsyncSession, *, tenant_id: uuid.UUID, row: ComercialInteressado,
    saida: SaidaFechamento, catalogo: Catalogo,
) -> CheckoutOrder | None:  # fmt: skip
    """Etapa na ficha e pedido pendente com os dados da cobrança. Devolve o pedido pendente."""
    row.fechamento_etapa = saida.etapa.value
    row.fechamento_plano = saida.plano.value if saida.plano else row.fechamento_plano
    pedido = await pedido_pendente(session, row.conversation_id, travar=True)
    if saida.etapa is Etapa.NENHUMA:
        row.fechamento_plano = None
        if pedido is not None:
            pedido.status = CheckoutStatus.CANCELADO
        return None
    if saida.etapa not in {Etapa.DADOS, Etapa.COBRANCA} or saida.plano is None:
        return pedido
    if pedido is None:
        pedido = CheckoutOrder(
            tenant_id=tenant_id, conversation_id=row.conversation_id,
            plano_tier=saida.plano.value, chave_idempotencia=uuid.uuid4().hex,
        )  # fmt: skip
        session.add(pedido)
    if pedido.link_url is None:  # depois do link, o plano e o valor não mudam mais
        preco = catalogo.politica_preco.plano(saida.plano)
        pedido.plano_tier = saida.plano.value
        pedido.valor_centavos = preco.valor_mensal if preco else None
    pedido.email = saida.email or pedido.email
    pedido.cnpj = saida.cnpj or pedido.cnpj
    await session.flush()
    return pedido


class CheckoutService:
    def __init__(
        self, *, sessions: async_sessionmaker[AsyncSession], gateway: CobrancaGateway | None,
        validade: timedelta,
    ) -> None:  # fmt: skip
        self.sessions, self.gateway, self.validade = sessions, gateway, validade

    @property
    def ativa(self) -> bool:
        return self.gateway is not None

    async def gerar_link(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, *, descricao: str,
        now: datetime,
    ) -> str | None:  # fmt: skip
        """O link oficial do pedido pendente (o mesmo em toda chamada). `None` se não der."""
        if self.gateway is None:
            return None
        async with tenant_session(self.sessions, tenant_id) as session:
            pedido = await pedido_pendente(session, conversation_id)
            if pedido is None or not pedido.email or not pedido.valor_centavos:
                return None
            if pedido.link_url:
                return pedido.link_url
            dados = PedidoCobranca(
                chave_idempotencia=f"{conversation_id}:{pedido.id}",
                referencia=referencia(tenant_id, pedido.id), descricao=descricao,
                valor_centavos=pedido.valor_centavos, email=pedido.email,
                expira_em=now + self.validade,
            )  # fmt: skip
            pedido_id = pedido.id
        try:
            cobranca = await self.gateway.criar(dados)
        except CobrancaError as exc:
            log.warning("cobranca_falhou", error_type=type(exc).__name__)
            return None
        async with tenant_session(self.sessions, tenant_id) as session:
            pedido = await session.get(CheckoutOrder, pedido_id, with_for_update=True)
            if pedido is None or pedido.status != CheckoutStatus.PENDENTE:
                return None
            pedido.link_url = pedido.link_url or cobranca.url
            pedido.id_externo = pedido.id_externo or cobranca.id_externo
            pedido.expira_em = dados.expira_em
            await append_audit(
                session, tenant_id=tenant_id, conversation_id=conversation_id,
                event_type="comercial_checkout_gerado",
                payload={"pedido": str(pedido_id), "plano": pedido.plano_tier},
            )  # fmt: skip
            return pedido.link_url

    async def evento_pagamento(
        self, tenant_id: uuid.UUID, pedido_id: uuid.UUID, *, tipo: TipoEvento, evento_id: str,
        id_externo: str | None, valor_centavos: int | None, now: datetime,
    ) -> Aplicado:  # fmt: skip
        async with tenant_session(self.sessions, tenant_id) as session:
            pedido = await session.get(CheckoutOrder, pedido_id, with_for_update=True)
            if pedido is None:
                return Aplicado(ResultadoEvento.IGNORADO)
            if _divergente(pedido, id_externo, valor_centavos, tipo):
                log.warning("cobranca_evento_divergente", tipo=tipo.value)
                return Aplicado(ResultadoEvento.DIVERGENTE)
            resultado = _transicao(pedido, tipo, evento_id, now)
            if resultado is ResultadoEvento.APLICADO:
                await _atualizar_ficha(session, pedido, tipo)
                await append_audit(
                    session, tenant_id=tenant_id, conversation_id=pedido.conversation_id,
                    event_type=f"comercial_{tipo.value}",
                    payload={"pedido": str(pedido.id), "plano": pedido.plano_tier},
                )  # fmt: skip
            return Aplicado(resultado, pedido.conversation_id, pedido.plano_tier)


def _divergente(
    pedido: CheckoutOrder, id_externo: str | None, valor: int | None, tipo: TipoEvento
) -> bool:
    if id_externo and pedido.id_externo and id_externo != pedido.id_externo:
        return True
    return tipo is TipoEvento.PAGO and valor is not None and valor != pedido.valor_centavos


def _transicao(
    pedido: CheckoutOrder, tipo: TipoEvento, evento_id: str, now: datetime
) -> ResultadoEvento:
    """Pago é final (dinheiro recebido vence expirado); expirado/cancelado só saem de pendente."""
    if tipo is TipoEvento.PAGO:
        if pedido.status == CheckoutStatus.PAGO:
            return ResultadoEvento.JA_PROCESSADO
        if pedido.status == CheckoutStatus.CANCELADO:
            return ResultadoEvento.IGNORADO
        pedido.status, pedido.pago_em = CheckoutStatus.PAGO, now
        pedido.evento_pagamento_id = evento_id[:80]
        return ResultadoEvento.APLICADO
    novo = CheckoutStatus.EXPIRADO if tipo is TipoEvento.EXPIRADO else CheckoutStatus.CANCELADO
    if pedido.status == novo:
        return ResultadoEvento.JA_PROCESSADO
    if pedido.status != CheckoutStatus.PENDENTE:
        return ResultadoEvento.IGNORADO
    pedido.status = novo
    return ResultadoEvento.APLICADO


async def _atualizar_ficha(session: AsyncSession, pedido: CheckoutOrder, tipo: TipoEvento) -> None:
    if pedido.conversation_id is None:
        return
    row = await session.scalar(
        select(ComercialInteressado)
        .where(ComercialInteressado.conversation_id == pedido.conversation_id)
        .with_for_update()
    )
    if row is None:
        return
    if tipo is TipoEvento.PAGO:
        row.fechamento_etapa = Etapa.PAGO.value
        row.status = InteressadoStatus.FECHADO
    else:  # link vencido ou cancelado: o próximo "quero assinar" recomeça do plano
        row.fechamento_etapa = Etapa.NENHUMA.value
