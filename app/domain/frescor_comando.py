"""Comando curto de frescor pelo WhatsApp (D136, DMN-07). Puro, determinístico, sem LLM.

O parceiro curado (pelo número de WhatsApp cadastrado no vínculo) ou o gestor da hospedagem
escreve ao número da hospedagem:

- `OK HOJE` ou `AGENDA OK`: "a agenda do parceiro está conferida agora";
- `AGENDA OK 2` (ou `OK HOJE 2`): o mesmo, para o parceiro de número 2 do painel.

Só o texto exato conta (maiúsculas, acentos, espaços e um `!`/`.` no fim não importam): qualquer
outra frase segue o atendimento normal. Quem confirma e qual vínculo vale é decidido aqui, a
partir de dados do banco; a resposta é uma frase fixa.

Regras de escolha:

| Remetente | Número no comando | Resultado                                                    |
|-----------|-------------------|--------------------------------------------------------------|
| parceiro  | nenhum            | todos os vínculos ativos daquele WhatsApp                    |
| parceiro  | n                 | só o vínculo n, se for daquele WhatsApp; senão número errado |
| gestor    | nenhum            | o único parceiro ativo; com dois ou mais, pede o número      |
| gestor    | n                 | o parceiro ativo n; senão número errado com a lista válida   |
| outro     | —                 | não é comando (segue o atendimento)                          |
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

RULE_VERSION: Final = "frescor-comando-v1"
NUMERO_MAXIMO: Final = 99
_COMANDO: Final = re.compile(r"^(?:OK HOJE|AGENDA OK)(?: (\d{1,2}))?$")


@dataclass(frozen=True)
class Comando:
    numero: int | None


class Via(StrEnum):
    PARCEIRO = "whatsapp_parceiro"
    GESTOR = "whatsapp_gestor"
    ICAL = "ical"


class Resultado(StrEnum):
    CONFIRMADO = "confirmado"
    PEDIR_NUMERO = "pedir_numero"
    NUMERO_INVALIDO = "numero_invalido"
    SEM_PARCEIRO = "sem_parceiro"


@dataclass(frozen=True)
class Escolha:
    resultado: Resultado
    numeros: tuple[int, ...] = ()
    """Confirmado: os números aplicados. Pedir/inválido: os números válidos para a resposta."""


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return " ".join(sem_acento.upper().split()).rstrip("!. ").strip()


def parse(texto: str) -> Comando | None:
    """`None` se não é exatamente o comando (nada de "ok hoje à tarde")."""
    if len(texto) > 40:  # noqa: PLR2004 - o comando cabe folgado em 40 caracteres
        return None
    achado = _COMANDO.fullmatch(_normalizar(texto))
    if achado is None:
        return None
    numero = int(achado.group(1)) if achado.group(1) else None
    if numero is not None and not 1 <= numero <= NUMERO_MAXIMO:
        return None
    return Comando(numero)


def escolher(
    comando: Comando, *, ativos: Sequence[int], do_remetente: Sequence[int] | None
) -> Escolha:
    """`ativos`: números dos parceiros ativos da hospedagem. `do_remetente`: números dos vínculos
    ativos do WhatsApp que escreveu (parceiro) ou `None` quando quem escreveu é o gestor."""
    validos = tuple(sorted(set(do_remetente if do_remetente is not None else ativos)))
    if not validos:
        return Escolha(Resultado.SEM_PARCEIRO)
    if comando.numero is not None:
        if comando.numero in validos:
            return Escolha(Resultado.CONFIRMADO, (comando.numero,))
        return Escolha(Resultado.NUMERO_INVALIDO, validos)
    if do_remetente is not None or len(validos) == 1:
        return Escolha(Resultado.CONFIRMADO, validos)
    return Escolha(Resultado.PEDIR_NUMERO, validos)


def _lista(numeros: Sequence[int]) -> str:
    return ", ".join(str(n) for n in numeros)


def resposta(escolha: Escolha) -> str:
    """Frase fixa de volta (sem nome, telefone ou data)."""
    if escolha.resultado is Resultado.CONFIRMADO:
        alvo = "Parceiro" if len(escolha.numeros) == 1 else "Parceiros"
        return (
            f"Agenda conferida. {alvo} {_lista(escolha.numeros)} com cotação liberada "
            "pelas próximas 24 h na tela do quarto."
        )
    if escolha.resultado is Resultado.PEDIR_NUMERO:
        return (
            "Há mais de um parceiro ativo. Responda AGENDA OK e o número do parceiro "
            f"(válidos: {_lista(escolha.numeros)})."
        )
    if escolha.resultado is Resultado.NUMERO_INVALIDO:
        return (
            f"Esse número não é de um parceiro ativo. Números válidos: {_lista(escolha.numeros)}."
        )
    return "Nenhum parceiro ativo para conferir. Cadastre ou ligue um parceiro no painel."
