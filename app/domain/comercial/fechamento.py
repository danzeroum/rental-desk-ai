"""Fechamento pelo chat do Tenant Zero (D130). Puro: máquina de estados fora da IA.

Etapas: `nenhuma` → (pedido de assinatura) `plano` → (plano reconhecido) `dados` → (e-mail e
CNPJ válidos) `cobranca` → (webhook assinado do pagamento) `pago`. "Cancelar" ou "desistir"
volta para `nenhuma`.

- Benefício + link privado de demonstração (passagem ao responsável, que prepara o link) + Kit
  Físico só quando o catálogo não o marca como `futuro`.
- Os dados da cobrança (e-mail e CNPJ) nunca entram no livro de decisões nem nos logs: o motor
  devolve os valores para quem grava a tabela de cobrança (RLS, retenção D097).
- O link de pagamento vem do adaptador de cobrança (I/O), nunca do texto: o motor devolve o
  marcador `{link_pagamento}` e `gerar_cobranca=True`; sem cobrança configurada ou sem preço do
  plano no catálogo, a cobrança vai para o responsável.
- Número de cartão no chat: recusa fixa (`DMN-C06`), sem eco do número.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from app.domain.comercial.catalogo import Catalogo, Maturidade, Tier
from app.domain.validator import fold


class Etapa(StrEnum):
    NENHUMA = "nenhuma"
    PLANO = "plano"
    DADOS = "dados"
    COBRANCA = "cobranca"
    PAGO = "pago"


EM_CURSO: Final = frozenset({Etapa.PLANO, Etapa.DADOS})
"""Etapas em que a próxima mensagem é lida primeiro como resposta do fechamento."""

_QUER_ASSINAR: Final = re.compile(
    r"\b(quero|queria|vamos|bora|gostaria de|desejo|como (eu )?(faco|faço) (pra|para))\s+"
    r"(contratar|assinar|fechar|comecar|aderir)\b"
    r"|\bcomo (contrato|assino|faco a assinatura|faco para assinar|pago|faco o pagamento)\b"
    r"|\b(link|boleto|cobranca) (de|do|para o?) pagamento\b"
    r"|\bmanda (o )?link\b"
    r"|\bquero (o )?plano\b"
)
_DESISTE: Final = re.compile(
    r"\b(cancela\w*|desist\w*|deixa pra la|nao quero mais|depois eu vejo)\b"
)
_PAGUEI: Final = re.compile(r"\b(paguei|ja pago|pagamento feito|fiz o pagamento|ja paguei)\b")
_EMAIL: Final = re.compile(r"[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", re.IGNORECASE)
_CNPJ: Final = re.compile(r"(?<!\d)(\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2})(?!\d)")
_CARTAO: Final = re.compile(r"(?<!\d)(?:\d[ .-]?){13,19}(?!\d)")
EMAIL_MAX: Final = 254


def cnpj_valido(numeros: str) -> bool:
    """Dígitos verificadores do CNPJ (só os 14 números)."""
    if len(numeros) != 14 or not numeros.isdigit() or len(set(numeros)) == 1:  # noqa: PLR2004
        return False

    def digito(base: str, pesos: tuple[int, ...]) -> str:
        resto = sum(int(d) * p for d, p in zip(base, pesos, strict=True)) % 11
        return "0" if resto < 2 else str(11 - resto)  # noqa: PLR2004

    p1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    p2 = (6, *p1)
    d1 = digito(numeros[:12], p1)
    return numeros[12:] == d1 + digito(numeros[:12] + d1, p2)


def tem_cartao(texto: str) -> bool:
    """Sequência de 13 a 19 dígitos que passa no Luhn (número de cartão)."""
    for achado in _CARTAO.finditer(texto):
        digitos = re.sub(r"\D", "", achado.group(0))
        if _CNPJ.fullmatch(achado.group(0).strip()) and cnpj_valido(digitos):
            continue
        if _luhn(digitos):
            return True
    return False


def _luhn(digitos: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digitos)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n  # noqa: PLR2004
    return total % 10 == 0


def quer_assinar(texto: str) -> bool:
    return bool(_QUER_ASSINAR.search(fold(texto)))


def desiste(texto: str) -> bool:
    return bool(_DESISTE.search(fold(texto)))


def pagou(texto: str) -> bool:
    return bool(_PAGUEI.search(fold(texto)))


def plano_citado(texto: str, catalogo: Catalogo) -> Tier | None:
    """Plano do Kit/assinatura pelo nome do catálogo (dobrado, sem hífen) ou pelo `tier`."""
    dobrado = fold(texto).replace("-", " ")
    for plano in catalogo.kit_fisico_politica.planos:
        nomes = {fold(plano.nome).replace("-", " "), plano.tier.value.replace("_", " ")}
        if any(re.search(rf"\b{re.escape(n)}\b", dobrado) for n in nomes):
            return plano.tier
    return None


def email_citado(texto: str) -> str | None:
    achado = _EMAIL.search(texto)
    if achado is None or len(achado.group(0)) > EMAIL_MAX:
        return None
    return achado.group(0).lower()


def cnpj_citado(texto: str) -> tuple[str | None, bool]:
    """(CNPJ com 14 números, se válido; se havia algo com cara de CNPJ)."""
    achado = _CNPJ.search(texto)
    if achado is None:
        return None, False
    numeros = re.sub(r"\D", "", achado.group(1))
    return (numeros if cnpj_valido(numeros) else None), True


def lista_planos(catalogo: Catalogo) -> str:
    nomes = [p.nome for p in catalogo.kit_fisico_politica.planos]
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " ou " + nomes[-1]


def kit_vendavel(catalogo: Catalogo) -> bool:
    """O Kit Físico só entra no texto quando não é capacidade `futuro` (D130)."""
    return catalogo.kit_fisico_politica.maturidade is not Maturidade.FUTURO


def plano_tem_kit(catalogo: Catalogo, tier: Tier | None) -> bool:
    return kit_vendavel(catalogo) and catalogo.kit_fisico_politica.cota(tier) > 0


@dataclass(frozen=True, slots=True)
class EstadoFechamento:
    """O que a ficha sabe do fechamento (sem os dados da cobrança em si)."""

    etapa: Etapa = Etapa.NENHUMA
    plano: Tier | None = None
    tem_email: bool = False
    tem_cnpj: bool = False
    link_pagamento: str | None = None
