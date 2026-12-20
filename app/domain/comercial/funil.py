"""Janela de 24 h, prioridade da fila e funil enxuto da caixa de Interessados (D130). Puro.

- **Janela:** a Cloud API só aceita texto livre até 24 h depois da última mensagem do cliente
  (`last_inbound_at + 24 h`). O card mostra quanto falta ("Janela fecha em 14h32").
- **Prioridade:** `pendente`/`em_atendimento` com menos de 2 h de janela sobem ao topo, com
  destaque (sem push noturno: o painel só ordena e pinta, `DMN-03` continua valendo).
- **Funil:** quatro números das fichas criadas no período: conversas novas, % com triagem
  completa, pedidos de test-drive e fechamentos (status `fechado`, separado de `encerrado`).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from app.domain.activity import percent
from app.domain.app_rules import WHATSAPP_WINDOW

URGENTE: Final = timedelta(hours=2)
ABERTOS: Final = frozenset({"pendente", "em_atendimento"})
FILTROS: Final = {
    "pendentes": ("pendente",),
    "em_atendimento": ("em_atendimento",),
    "test_drive": ("test_drive",),
    "fechados": ("fechado", "encerrado"),
}
FILTRO_PADRAO: Final = "pendentes"
PERIODO_DIAS: Final = 30


@dataclass(frozen=True, slots=True)
class Janela:
    aberta: bool
    restante: timedelta
    fecha_em: datetime | None

    @property
    def rotulo(self) -> str:
        if self.fecha_em is None:
            return "Sem mensagem do cliente"
        if not self.aberta:
            return "Janela de 24 h fechada"
        minutos = int(self.restante.total_seconds() // 60)
        return f"Janela fecha em {minutos // 60}h{minutos % 60:02d}"


def janela(last_inbound_at: datetime | None, now: datetime) -> Janela:
    if last_inbound_at is None:
        return Janela(False, timedelta(0), None)
    fecha = last_inbound_at + WHATSAPP_WINDOW
    restante = max(fecha - now, timedelta(0))
    return Janela(restante > timedelta(0), restante, fecha)


def urgente(status: str, j: Janela) -> bool:
    return status in ABERTOS and j.aberta and j.restante < URGENTE


def filtro(valor: str | None) -> str:
    return valor if valor in FILTROS else FILTRO_PADRAO


@dataclass(frozen=True, slots=True)
class FichaResumo:
    """O mínimo de uma ficha para ordenar e contar (sem contato)."""

    status: str
    created_at: datetime
    last_inbound_at: datetime | None
    triagem_completa: bool
    test_drive: bool


def ordenar[T](
    itens: Sequence[tuple[FichaResumo, T]], now: datetime
) -> list[tuple[FichaResumo, T]]:
    """Urgentes (< 2 h de janela) primeiro, pela janela que fecha antes; depois as mais novas."""

    def chave(item: tuple[FichaResumo, T]) -> tuple[int, float, float]:
        ficha = item[0]
        j = janela(ficha.last_inbound_at, now)
        if urgente(ficha.status, j):
            return (0, j.restante.total_seconds(), 0.0)
        return (1, 0.0, -ficha.created_at.timestamp())

    return sorted(itens, key=chave)


@dataclass(frozen=True, slots=True)
class Funil:
    conversas_novas: int
    triagem_completa: int
    test_drives: int
    fechamentos: int

    @property
    def triagem_percentual(self) -> int:
        return percent(self.triagem_completa, self.conversas_novas)


def funil(fichas: Iterable[FichaResumo]) -> Funil:
    lista = list(fichas)
    return Funil(
        conversas_novas=len(lista),
        triagem_completa=sum(f.triagem_completa for f in lista),
        test_drives=sum(f.test_drive for f in lista),
        fechamentos=sum(f.status == "fechado" for f in lista),
    )
