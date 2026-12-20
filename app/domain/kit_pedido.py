"""Pedido do Kit Físico (D131): cota por plano, seleção, trava e espelho da expedição. Puro.

- **Cota:** vem do catálogo comercial (`kit_fisico_politica`) pelo plano ativado pela operação
  (`tenant.plano_tier`). Imobiliária em test-drive (`is_demo`) ou sem plano: cota 0, sem kit.
- **Seleção:** só imóveis do catálogo aprovado em uso (P-01), sem repetir, até a cota. A conta
  de verdade é feita no banco, num `UPDATE` condicional (débito atômico contra clique duplo);
  aqui ficam as regras para a tela e para os testes.
- **Trava:** `rascunho` → `confirmado` exige ao menos um imóvel e o endereço da sede completo.
  Confirmado, o pedido não muda mais de seleção.
- **Espelho:** a etapa do envelope (`kit_expedicoes_correios`) move o pedido: lote pronto → na
  gráfica, postado → enviado, entregue → entregue. Exceção (endereço incompleto, extravio) não
  muda o pedido.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from enum import StrEnum
from typing import Final

from app.domain.expedicao import StatusExpedicao


class StatusKit(StrEnum):
    RASCUNHO = "rascunho"
    CONFIRMADO = "confirmado"
    NA_GRAFICA = "na_grafica"
    ENVIADO = "enviado"
    ENTREGUE = "entregue"
    CANCELADO = "cancelado"


class OrigemKit(StrEnum):
    PLANO = "plano"
    AVULSO = "avulso"


ROTULOS: Final = {
    StatusKit.RASCUNHO: "Escolhendo os imóveis",
    StatusKit.CONFIRMADO: "Confirmado",
    StatusKit.NA_GRAFICA: "Na gráfica",
    StatusKit.ENVIADO: "Enviado pelos Correios",
    StatusKit.ENTREGUE: "Entregue",
    StatusKit.CANCELADO: "Cancelado",
}
LINHA_DO_TEMPO: Final = (
    StatusKit.CONFIRMADO, StatusKit.NA_GRAFICA, StatusKit.ENVIADO, StatusKit.ENTREGUE,
)  # fmt: skip
ESPELHO: Final[Mapping[StatusExpedicao, StatusKit]] = {
    StatusExpedicao.LOTE_PRONTO: StatusKit.NA_GRAFICA,
    StatusExpedicao.POSTADO_CORREIOS: StatusKit.ENVIADO,
    StatusExpedicao.ENTREGUE: StatusKit.ENTREGUE,
}
CAMPOS_SEDE: Final = (
    "destinatario", "logradouro", "numero", "bairro", "cidade", "uf", "cep",
)  # fmt: skip
OPCIONAIS_SEDE: Final = ("complemento",)
LIMITES_SEDE: Final = {
    "destinatario": 80, "logradouro": 120, "numero": 12, "complemento": 60, "bairro": 80,
    "cidade": 80, "uf": 2, "cep": 8,
}  # fmt: skip
UFS: Final = frozenset(
    [
        "AC",
        "AL",
        "AP",
        "AM",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MT",
        "MS",
        "MG",
        "PA",
        "PB",
        "PR",
        "PE",
        "PI",
        "RJ",
        "RN",
        "RS",
        "RO",
        "RR",
        "SC",
        "SP",
        "SE",
        "TO",
    ]
)


class PedidoKitError(ValueError):
    """Regra do pedido recusou a operação; `codigo` vai para a mensagem fechada do painel."""

    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


def cota_liberada(cota_do_plano: int, *, is_demo: bool) -> int:
    """Test-drive nunca libera kit, qualquer que seja o plano gravado."""
    return 0 if is_demo else max(cota_do_plano, 0)


def pode_selecionar(refs: list[str], ref: str, cota: int) -> bool:
    return ref not in refs and len(refs) < cota


def sede_normalizada(dados: Mapping[str, object]) -> dict[str, str]:
    """Endereço da sede para o envelope: campos obrigatórios, limites, UF e CEP de 8 dígitos."""
    sede: dict[str, str] = {}
    for campo in (*CAMPOS_SEDE, *OPCIONAIS_SEDE):
        valor = " ".join(str(dados.get(campo) or "").split())
        if campo == "cep":
            valor = re.sub(r"\D", "", valor)
        if campo == "uf":
            valor = valor.upper()
        if len(valor) > LIMITES_SEDE[campo]:
            raise PedidoKitError("sede")
        if valor:
            sede[campo] = valor
    faltando = [c for c in CAMPOS_SEDE if c not in sede]
    if faltando or sede["uf"] not in UFS or len(sede["cep"]) != 8:  # noqa: PLR2004
        raise PedidoKitError("sede")
    return sede


def pode_confirmar(refs: list[str], sede: Mapping[str, str] | None, cota: int) -> bool:
    return bool(refs) and len(refs) <= cota and sede is not None and bool(sede)


def espelho(status: StatusExpedicao) -> StatusKit | None:
    return ESPELHO.get(status)


def etapa_na_linha(status: str) -> int:
    """Posição do pedido na linha do tempo do envelope (-1: rascunho ou cancelado)."""
    try:
        return LINHA_DO_TEMPO.index(StatusKit(status))
    except ValueError:
        return -1


__all__ = [
    "CAMPOS_SEDE",
    "ESPELHO",
    "LINHA_DO_TEMPO",
    "ROTULOS",
    "OrigemKit",
    "PedidoKitError",
    "StatusKit",
    "cota_liberada",
    "espelho",
    "etapa_na_linha",
    "pode_confirmar",
    "pode_selecionar",
    "sede_normalizada",
]
