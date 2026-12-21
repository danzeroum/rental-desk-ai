"""Trava de linha compartilhada, o "Bug do Mesmo Turista" (D136). Puro, sem I/O.

No `rental-desk-ai` cada hospedagem tem o próprio número (`tenant_route` único por
`phone_number_id`), então o caso não acontece aqui. Ele existe na **linha compartilhada** do
`assistente-certo-turismo`, que recebe turistas vindos do QR de várias hospedagens. Esta regra é
a referência testada que o contrato do emissor (`docs/integracao/emissor-atribuicao-turismo.md`)
obriga aquele contêiner a seguir:

| # | Contexto ativo (≤ 24 h) do mesmo contato | Nova origem      | Confirmação | Decisão          |
|---|------------------------------------------|------------------|-------------|------------------|
| 1 | nenhum (ou vencido)                      | qualquer         | —           | adotar a nova    |
| 2 | mesma origem                             | igual            | —           | manter           |
| 3 | outra origem                             | diferente        | não         | pedir troca      |
| 4 | outra origem                             | diferente        | `TROCAR`    | trocar           |

**Origem primeiro:** enquanto a troca não é confirmada, vale a tarifa e a regra da origem ativa;
nada da nova origem é aplicado e nada de outra hospedagem é oferecido sem pedido do hóspede. A
pergunta cabe em **uma linha** e não cita nome, preço ou data.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

RULE_VERSION: Final = "contexto-linha-v1"
JANELA: Final = timedelta(hours=24)
CONFIRMACAO: Final = "TROCAR"
PERGUNTA: Final = (
    "Você chegou por outro QR. Para seguir com o novo lugar, responda TROCAR; "
    "sem isso, sigo com o atendimento anterior."
)


class Decisao(StrEnum):
    ADOTAR = "adotar_nova_origem"
    MANTER = "manter_origem"
    PEDIR_TROCA = "pedir_troca"
    TROCAR = "trocar_origem"


@dataclass(frozen=True)
class ContextoAtivo:
    origem: str
    """Identificador opaco da origem (ex.: `placement_id`), nunca nome ou telefone."""
    desde: datetime


def confirmou_troca(texto: str) -> bool:
    sem_acento = unicodedata.normalize("NFKD", texto)
    limpo = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return " ".join(limpo.upper().split()).rstrip("!. ") == CONFIRMACAO


def decidir(
    ativo: ContextoAtivo | None, nova_origem: str, agora: datetime, *, confirmou: bool = False
) -> Decisao:
    if ativo is None or agora - ativo.desde > JANELA:
        return Decisao.ADOTAR
    if ativo.origem == nova_origem:
        return Decisao.MANTER
    return Decisao.TROCAR if confirmou else Decisao.PEDIR_TROCA


def origem_vigente(ativo: ContextoAtivo | None, nova_origem: str, decisao: Decisao) -> str:
    """Origem cujas tarifas e regras valem neste turno (origem primeiro)."""
    if decisao in {Decisao.ADOTAR, Decisao.TROCAR} or ativo is None:
        return nova_origem
    return ativo.origem
