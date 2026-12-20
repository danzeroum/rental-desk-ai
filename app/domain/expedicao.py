"""Expedição do Kit Físico pelos Correios (D130/D131): máquina de estados pura.

Fluxo feliz: `aguardando_pagamento` → `pago_aguardando_selecao` → `lote_pronto` →
`postado_correios` (com código de rastreio e modalidade) → `entregue`. Exceções:
`endereco_incompleto` (antes ou depois da postagem; volta a `lote_pronto` quando o endereço é
corrigido) e `extraviado_devolvido` (depois da postagem; volta a `lote_pronto` para reenvio).

Prazo e frete dos Correios dependem do CEP e da modalidade e **não** são prazo do software: o
painel mostra só o estado e o código de rastreio, nunca uma data prometida.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Final


class StatusExpedicao(StrEnum):
    AGUARDANDO_PAGAMENTO = "aguardando_pagamento"
    PAGO_AGUARDANDO_SELECAO = "pago_aguardando_selecao"
    LOTE_PRONTO = "lote_pronto"
    POSTADO_CORREIOS = "postado_correios"
    ENTREGUE = "entregue"
    ENDERECO_INCOMPLETO = "endereco_incompleto"
    EXTRAVIADO_DEVOLVIDO = "extraviado_devolvido"


class Modalidade(StrEnum):
    PAC = "correios_pac"
    SEDEX = "correios_sedex"
    MINI_ENVIOS = "correios_mini_envios"
    CARTA_REGISTRADA = "correios_carta_registrada"


S = StatusExpedicao
TRANSICOES: Final[dict[StatusExpedicao, frozenset[StatusExpedicao]]] = {
    S.AGUARDANDO_PAGAMENTO: frozenset({S.PAGO_AGUARDANDO_SELECAO}),
    S.PAGO_AGUARDANDO_SELECAO: frozenset({S.LOTE_PRONTO, S.ENDERECO_INCOMPLETO}),
    S.LOTE_PRONTO: frozenset({S.POSTADO_CORREIOS, S.ENDERECO_INCOMPLETO}),
    S.POSTADO_CORREIOS: frozenset({S.ENTREGUE, S.EXTRAVIADO_DEVOLVIDO, S.ENDERECO_INCOMPLETO}),
    S.ENDERECO_INCOMPLETO: frozenset({S.LOTE_PRONTO}),
    S.EXTRAVIADO_DEVOLVIDO: frozenset({S.LOTE_PRONTO}),
    S.ENTREGUE: frozenset(),
}
EXCECOES: Final = frozenset({S.ENDERECO_INCOMPLETO, S.EXTRAVIADO_DEVOLVIDO})
ABERTOS: Final = frozenset(set(StatusExpedicao) - {S.ENTREGUE})

ROTULOS: Final = {
    S.AGUARDANDO_PAGAMENTO: "Aguardando pagamento",
    S.PAGO_AGUARDANDO_SELECAO: "Pago · aguardando a escolha dos imóveis",
    S.LOTE_PRONTO: "Lote pronto para postar",
    S.POSTADO_CORREIOS: "Postado nos Correios",
    S.ENTREGUE: "Entregue",
    S.ENDERECO_INCOMPLETO: "Endereço incompleto",
    S.EXTRAVIADO_DEVOLVIDO: "Extraviado ou devolvido",
}
MODALIDADES: Final = {
    Modalidade.PAC: "Correios · PAC",
    Modalidade.SEDEX: "Correios · SEDEX",
    Modalidade.MINI_ENVIOS: "Correios · Mini Envios",
    Modalidade.CARTA_REGISTRADA: "Correios · Carta registrada",
}
AVISO_PRAZO: Final = (
    "Frete e prazo dos Correios variam conforme o CEP e a modalidade de envio e não são prazo "
    "do software."
)

_RASTREIO: Final = re.compile(r"^[A-Z]{2}\d{9}[A-Z]{2}$")
"""Padrão UPU S10 usado pelos Correios (ex.: duas letras, nove números, `BR`)."""


class TransicaoInvalidaError(ValueError):
    pass


def pode(atual: str, nova: str) -> bool:
    try:
        return StatusExpedicao(nova) in TRANSICOES[StatusExpedicao(atual)]
    except ValueError:
        return False


def normalizar_rastreio(codigo: str) -> str | None:
    """Código de rastreio no padrão S10 (`AA123456789BR`), sem espaços; `None` se inválido."""
    limpo = re.sub(r"[\s.-]", "", codigo or "").upper()
    return limpo if _RASTREIO.fullmatch(limpo) else None


def validar(
    atual: str, nova: str, *, rastreio: str | None = None, modalidade: str | None = None
) -> tuple[StatusExpedicao, str | None, Modalidade | None]:
    """Confere a transição e os dados exigidos; devolve (status, rastreio, modalidade)."""
    if not pode(atual, nova):
        raise TransicaoInvalidaError(f"transição não permitida: {atual} → {nova}")
    status = StatusExpedicao(nova)
    if status is not S.POSTADO_CORREIOS:
        return status, None, None
    codigo = normalizar_rastreio(rastreio or "")
    if codigo is None:
        raise TransicaoInvalidaError("código de rastreio fora do padrão dos Correios")
    try:
        return status, codigo, Modalidade(modalidade or "")
    except ValueError as exc:
        raise TransicaoInvalidaError("modalidade de envio inválida") from exc
