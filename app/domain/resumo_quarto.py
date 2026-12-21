"""Resumo semanal de ROI do QR do quarto em exatamente 4 linhas (D136). Puro, Zero-PII.

Entradas são só contagens da semana (segunda a segunda, São Paulo), já limpas na gravação:
robôs fora, `DNT`/`Sec-GPC` fora, deduplicação de 30 min (D135). Nada aqui é estimado pelo LLM.

1. Escaneamentos únicos (`qr_scan_opened`).
2. Alívio na recepção, funil **Utilidade**: Wi-Fi copiado e regras/check-out abertos na tela;
   quem ainda chamou a recepção aparece à parte, sem descontar nada.
3. Descoberta local, funil **Descoberta**: cliques em parceiros curados e conversas iniciadas.
4. Resultado atribuído à indicação do quarto (ponte com o turismo): atendimentos assumidos e
   reservas confirmadas, com o valor estimado em centavos quando o emissor mandou. A demanda
   própria da hospedagem (passagens do assistente) fica no relatório da semana (RF18), nunca
   somada aqui.

Estado zero honesto: sem movimento, as quatro linhas dizem zero (nada de "—" disfarçado).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Final

from app.domain.render import brl

LINHAS: Final = 4


@dataclass(frozen=True)
class ContagemSemana:
    escaneamentos: int = 0
    wifi: int = 0
    regras: int = 0
    recepcao: int = 0
    cliques_parceiros: int = 0
    conversas_parceiros: int = 0
    assumidos: int = 0
    reservas: int = 0
    valor_estimado_cents: int = 0

    @property
    def vazio(self) -> bool:
        return not any(asdict(self).values())

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def _plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def linhas(c: ContagemSemana) -> tuple[str, str, str, str]:
    """As 4 linhas, sempre 4, na ordem fixa."""
    primeira = f"Escaneamentos únicos do QR do quarto: {c.escaneamentos}"
    primeira += (
        " (sem movimento na semana)." if c.vazio else " (sem robôs, 1 por pessoa a cada 30 min)."
    )
    alivio = c.wifi + c.regras
    segunda = (
        f"Alívio na recepção: {_plural(alivio, 'dúvida resolvida', 'dúvidas resolvidas')} na tela "
        f"(Wi-Fi {c.wifi}, regras e check-out {c.regras}); "
        f"{_plural(c.recepcao, 'pedido', 'pedidos')} de contato com a recepção."
    )
    terceira = (
        f"Descoberta local: {_plural(c.cliques_parceiros, 'clique', 'cliques')} "
        "em parceiros curados e "
        f"{_plural(c.conversas_parceiros, 'conversa iniciada', 'conversas iniciadas')} com eles."
    )
    quarta = (
        "Resultado atribuído à indicação do quarto: "
        f"{_plural(c.assumidos, 'atendimento assumido', 'atendimentos assumidos')} e "
        f"{_plural(c.reservas, 'reserva confirmada', 'reservas confirmadas')}"
    )
    if c.valor_estimado_cents:
        quarta += f" ({brl(c.valor_estimado_cents)} estimados pelo parceiro)"
    return primeira, segunda, terceira, quarta + "."


def texto(c: ContagemSemana) -> str:
    return "\n".join(linhas(c))
