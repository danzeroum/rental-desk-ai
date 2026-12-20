"""Fila "Expedição Correios" (D130/D131): leitura e transições do envelope do Kit Físico.

Tudo sob `tenant_session` (RLS) da imobiliária da sessão. Só a operação (papel `operador`, em
modo suporte e auditado) muda o estado; gestor e corretor acompanham. Cada mudança grava
`audit_log` e uma linha anônima `COMERCIAL_CORREIOS_ATUALIZADO` no livro de decisões (sem
código de rastreio, endereço ou nome). Ao sair de/entrar em postado ou entregue, o pedido do
Kit Físico ligado acompanha (`kit_fisico_orders`, D131).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.audit import append_audit
from app.core.rls import tenant_session
from app.domain.comercial.livro import registro_comercial
from app.domain.comercial.motor import Evento
from app.domain.comercial.regras_dmn import Regra, em_horario_comercial
from app.domain.expedicao import (
    ABERTOS,
    ROTULOS,
    StatusExpedicao,
    TransicaoInvalidaError,
    validar,
)
from app.models import KitExpedicao
from app.workers.decision_ledger import DecisionLedgerWriter

MOTIVO_MAX: Final = 160
SyncKit = Callable[[AsyncSession, KitExpedicao, StatusExpedicao, datetime], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class LinhaExpedicao:
    id: uuid.UUID
    status: StatusExpedicao
    rotulo: str
    rastreio: str | None
    modalidade: str | None
    motivo: str | None
    atualizado_em: datetime
    kit_order_id: uuid.UUID | None


def _linha(row: KitExpedicao) -> LinhaExpedicao:
    status = StatusExpedicao(row.status)
    return LinhaExpedicao(
        row.id, status, ROTULOS[status], row.codigo_rastreio, row.transportadora_modalidade,
        row.motivo_excecao, row.updated_at, row.kit_order_id,
    )  # fmt: skip


async def listar(session: AsyncSession, *, abertos: bool) -> list[LinhaExpedicao]:
    query = select(KitExpedicao).order_by(KitExpedicao.updated_at.desc())
    if abertos:
        query = query.where(KitExpedicao.status.in_([s.value for s in ABERTOS]))
    return [_linha(r) for r in (await session.scalars(query.limit(200))).all()]


async def contar_abertos(session: AsyncSession) -> int:
    return len(await listar(session, abertos=True))


async def _sem_sync(*_: object) -> None:
    return None


async def atualizar(
    sessions: async_sessionmaker[AsyncSession], *, tenant_id: uuid.UUID, user_id: uuid.UUID,
    expedicao_id: uuid.UUID, novo: str, rastreio: str | None, modalidade: str | None,
    motivo: str | None, now: datetime, ledger: DecisionLedgerWriter | None,
    sync_kit: SyncKit = _sem_sync,
) -> LinhaExpedicao:  # fmt: skip
    """Aplica a transição (com trava de linha). `LookupError` se não existe neste tenant;
    `TransicaoInvalidaError` se a máquina de estados recusa."""
    async with tenant_session(sessions, tenant_id, user_id=user_id) as session:
        row = await session.get(KitExpedicao, expedicao_id, with_for_update=True)
        if row is None:
            raise LookupError("expedição não encontrada")
        anterior = row.status
        status, codigo, mod = validar(anterior, novo, rastreio=rastreio, modalidade=modalidade)
        row.status = status.value
        if codigo is not None and mod is not None:
            row.codigo_rastreio, row.transportadora_modalidade, row.postado_em = codigo, mod, now
        if status is StatusExpedicao.ENTREGUE:
            row.entregue_em = now
        row.motivo_excecao = (motivo or "").strip()[:MOTIVO_MAX] or None
        row.atualizado_por, row.updated_at = user_id, now
        await sync_kit(session, row, status, now)
        await append_audit(
            session, tenant_id=tenant_id, conversation_id=None,
            event_type="kit_expedicao_atualizada",
            payload={"expedicao": str(row.id), "de": anterior, "para": status.value,
                     "by": str(user_id)},
        )  # fmt: skip
        await session.flush()
        await session.refresh(row)
        linha = _linha(row)
    if ledger is not None:
        await ledger.record(
            tenant_id,
            registro_comercial(
                correlation_id=str(uuid.uuid4()), evento=Evento.CORREIOS_ATUALIZADO,
                regra=Regra.EXPEDICAO, fora_horario=not em_horario_comercial(now),
            ),
        )  # fmt: skip
    return linha


__all__ = ["LinhaExpedicao", "TransicaoInvalidaError", "atualizar", "contar_abertos", "listar"]
