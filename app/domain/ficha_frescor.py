"""DMN-07 por anúncio na Ficha Web (D137, PR-C1): a "leitura congelada" de cada imóvel.

A ficha não diz "disponível": mostra só se a agenda daquele imóvel foi conferida nas últimas
24 h. Vencida, a ficha troca a disponibilidade e a cotação por data por **"Sob consulta —
confirmar com a equipe"**, mas mantém o preço de referência do catálogo aprovado, as
características físicas e o botão de atendimento humano.

Qual leitura vale (fail-closed):
- imóvel com iCal próprio (`calendar_feed`): a leitura válida **mais antiga** entre os feeds
  dele (um feed quebrado já rebaixa, mesmo com os outros em dia);
- sem iCal: a confirmação de datas da imobiliária (`tenant.availability_updated_at`, RF13).

A janela, a tolerância de relógio e os limites (24 h exatas = conferida; 24 h e 1 min, nunca
lida ou no futuro = sob consulta) são os da DMN-07 (`dmn07_frescor.avaliar`).
Só vale para anúncio de temporada: venda e locação anual não têm agenda por data.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final

from app.domain import dmn07_frescor as dmn07


class EstadoAgenda(StrEnum):
    CONFERIDA = "conferida"
    SOB_CONSULTA = "sob_consulta"


ROTULO: Final = {
    EstadoAgenda.CONFERIDA: "Agenda conferida nas últimas 24 h",
    EstadoAgenda.SOB_CONSULTA: "Sob consulta — confirmar com a equipe",
}
DETALHE: Final = {
    EstadoAgenda.CONFERIDA: "Datas e valores por período são confirmados no atendimento.",
    EstadoAgenda.SOB_CONSULTA: (
        "A agenda deste imóvel não foi conferida nas últimas 24 h: disponibilidade e valor por "
        "data só com a equipe. O preço de referência acima é o do catálogo aprovado."
    ),
}


@dataclass(frozen=True)
class Agenda:
    estado: EstadoAgenda
    rotulo: str
    detalhe: str

    @property
    def conferida(self) -> bool:
        return self.estado is EstadoAgenda.CONFERIDA


def leitura_congelada(
    feeds_do_imovel: Sequence[datetime | None], confirmacao_imobiliaria: datetime | None
) -> datetime | None:
    """A leitura que vale para o anúncio (ver docstring do módulo)."""
    if feeds_do_imovel:
        if any(f is None for f in feeds_do_imovel):
            return None
        return min(f for f in feeds_do_imovel if f is not None)
    return confirmacao_imobiliaria


def avaliar(leitura: datetime | None, agora: datetime) -> Agenda:
    estado = EstadoAgenda.CONFERIDA if dmn07.fresco(leitura, agora) else EstadoAgenda.SOB_CONSULTA
    return Agenda(estado, ROTULO[estado], DETALHE[estado])
