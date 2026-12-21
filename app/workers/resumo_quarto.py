"""Coleta do resumo semanal de 4 linhas do QR do quarto (D136), sob RLS da imobiliária.

Só contagens por categoria: `qr_telemetry_events` (já sem robôs, sem DNT/GPC e deduplicada na
gravação, D135) e a soma do valor estimado em centavos de `booking_confirmed` no livro da ponte
(`atribuicao_eventos`). Hospedagem sem unidade → `None` (o resumo não aparece).
"""

from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import TIMEZONE
from app.domain import resumo_quarto
from app.domain.atribuicao import TipoEvento
from app.domain.telemetria_qr import EventoQR
from app.models import AtribuicaoEvento, QrTelemetryEvent, Unidade


def _meia_noite(dia: date) -> datetime:
    return datetime.combine(dia, time(0), tzinfo=TIMEZONE)


async def contagem(
    session: AsyncSession, periodo: tuple[date, date]
) -> resumo_quarto.ContagemSemana | None:
    """Semana em dias locais (fim exclusivo), a mesma janela do relatório RF18."""
    if await session.scalar(select(func.count()).select_from(Unidade)) == 0:
        return None
    inicio, fim = _meia_noite(periodo[0]), _meia_noite(periodo[1])
    linhas = await session.execute(
        select(QrTelemetryEvent.evento, func.count())
        .where(QrTelemetryEvent.occurred_at >= inicio, QrTelemetryEvent.occurred_at < fim)
        .group_by(QrTelemetryEvent.evento)
    )
    n = {evento: int(total) for evento, total in linhas.all()}
    valor = await session.scalar(
        select(func.coalesce(func.sum(AtribuicaoEvento.estimated_value_cents), 0)).where(
            AtribuicaoEvento.event_type == TipoEvento.BOOKING_CONFIRMED.value,
            AtribuicaoEvento.occurred_at >= inicio,
            AtribuicaoEvento.occurred_at < fim,
        )
    )
    return resumo_quarto.ContagemSemana(
        escaneamentos=n.get(EventoQR.QR_SCAN_OPENED, 0), wifi=n.get(EventoQR.WIFI_COPIED, 0),
        regras=n.get(EventoQR.RULES_VIEWED, 0), recepcao=n.get(EventoQR.RECEPTION_CLICKED, 0),
        cliques_parceiros=n.get(EventoQR.TOUR_CARD_CLICKED, 0),
        conversas_parceiros=n.get(EventoQR.WHATSAPP_HANDOFF_STARTED, 0),
        assumidos=n.get(EventoQR.PARTNER_CLAIMED, 0),
        reservas=n.get(EventoQR.BOOKING_CONFIRMED, 0), valor_estimado_cents=int(valor or 0),
    )  # fmt: skip


def para_json(c: resumo_quarto.ContagemSemana) -> dict[str, object]:
    return {"linhas": list(resumo_quarto.linhas(c)), "contagem": c.to_json()}
