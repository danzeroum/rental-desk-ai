"""Agenda externa do corretor (D089): porta do motor de agendamento. Puro, sem I/O.

O motor consulta e grava a agenda por `CalendarProvider`, com duas implementações em
`app/workers/calendar_sync.py`:

- **interna** (padrão): a própria base (`availability_rule` + `booking`) já é a agenda; o
  provedor não acrescenta ocupado nem cria evento em outro lugar;
- **Google Agenda**, quando o corretor conecta a conta: soma o free/busy dele ao ocupado e
  cria o evento da visita confirmada. Erro ou token vencido: volta para a interna, sem travar
  a oferta ao cliente.

O evento leva só o imóvel, o horário e o link da passagem no painel: nome e telefone do
cliente ficam no painel (D085 §2.4, mantido na D089).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final, Protocol

from app.domain.agenda import Interval

EVENT_TITLE_MAX: Final = 120


class CalendarStatus(StrEnum):
    """Situação mostrada no painel, por corretor."""

    CONNECTED = "connected"
    EXPIRED = "expired"
    INTERNAL = "internal"


STATUS_LABELS: Final = {
    CalendarStatus.CONNECTED: "Conectado",
    CalendarStatus.EXPIRED: "Token expirado",
    CalendarStatus.INTERNAL: "Apenas agenda interna",
}


class CalendarAuthError(Exception):
    """Token recusado ou revogado: a conexão passa a "Token expirado" e o corretor reconecta."""


class CalendarUnavailableError(Exception):
    """Agenda externa fora do ar ou lenta: vale a agenda interna nesta consulta."""


@dataclass(frozen=True)
class VisitEvent:
    """Evento da visita confirmada, já com o texto final (montado por `visit_event`)."""

    title: str
    description: str
    start: datetime
    end: datetime


class CalendarProvider(Protocol):
    """Agenda de um corretor. Horários sempre com fuso (UTC ou `America/Sao_Paulo`)."""

    async def busy(self, window: Interval) -> list[Interval]: ...

    async def create_event(self, event: VisitEvent) -> str | None:
        """Cria o evento; devolve o id externo (`None` na agenda interna)."""
        ...

    async def delete_event(self, event_id: str) -> None: ...


def visit_event(
    *, property_code: str | None, property_title: str | None, neighborhood: str | None,
    start: datetime, end: datetime, panel_url: str,
) -> VisitEvent:  # fmt: skip
    """Título padronizado e descrição sem dado pessoal do cliente."""
    where = property_code or "imóvel a definir"
    title = f"Visita {where}"
    if property_title:
        title = f"{title} · {property_title}"
    lines = [f"Imóvel: {where}"]
    if property_title:
        lines.append(f"Anúncio: {property_title}")
    if neighborhood:
        lines.append(f"Bairro: {neighborhood}")
    lines += [
        "Contato do cliente e conversa: na passagem do painel.",
        panel_url,
        "Agendada pelo Assistente Certo.",
    ]
    return VisitEvent(title[:EVENT_TITLE_MAX], "\n".join(lines), start, end)


def merge_busy(*groups: list[Interval]) -> list[Interval]:
    """Junta ocupados de origens diferentes, em ordem, sem repetir."""
    return sorted({interval for group in groups for interval in group})
