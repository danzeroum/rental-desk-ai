"""Captura estruturada de lance/proposta (DMN-02, D129). Puro, sem I/O.

O assistente **nunca negocia**: não aceita, recusa, aprova nem comenta valor fora da ficha. Quando
o cliente oferece valor, condição ou permuta, o código:

1. detecta a oferta de forma determinística (`detect_offer`), sobre o texto já dobrado como o
   validador o lê (D126: sem invisíveis, sem acento);
2. responde com um **template versionado e imutável** (`reply`), diferente dentro e fora do
   horário comercial (DMN-03, a mesma régua nacional da D127);
3. devolve uma `Offer` estruturada para a fila de propostas (RLS) e, no livro de decisões, só o
   evento anônimo `proposta_recebida` com o código do imóvel e a flag de horário.

O valor citado pelo cliente vai para a fila do corretor, **nunca** para a resposta ao cliente.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Final

TEMPLATE_VERSION: Final = "proposta-v1"
EVENT: Final = "proposta_recebida"
QUALIFICATION: Final = "intencao_nao_vinculante"
MAX_EXCERPT: Final = 280
MIN_OFFER_CENTS: Final = 100_00
"""Abaixo de R$ 100 não é lance ("tenho 2 cachorros", "dou 5 estrelas")."""


class ProposalStatus(StrEnum):
    PENDENTE = "pendente"
    RETORNADO = "retornado"


class OfferKind(StrEnum):
    VALOR = "valor"
    """Valor oferecido ("pago 3.200", "ofereço 450 mil")."""
    PERMUTA = "permuta"
    """Bem como parte do pagamento ("aceita carro?")."""
    DESCONTO = "desconto"
    """Pedido de desconto ou de "fechar por" sem valor."""
    CONDICAO = "condicao"
    """Condição especial sem valor ("sem caução", "financiamento")."""


class Condition(StrEnum):
    A_VISTA = "a_vista"
    FINANCIAMENTO = "financiamento"
    ENTRADA = "entrada"
    SEM_CAUCAO = "sem_caucao"
    PERMUTA = "permuta"
    PARCELADO = "parcelado"


CONDITION_LABELS: Final = {
    Condition.A_VISTA: "à vista", Condition.FINANCIAMENTO: "financiamento",
    Condition.ENTRADA: "entrada", Condition.SEM_CAUCAO: "sem caução",
    Condition.PERMUTA: "permuta", Condition.PARCELADO: "parcelado",
}  # fmt: skip
KIND_LABELS: Final = {
    OfferKind.VALOR: "Valor oferecido", OfferKind.PERMUTA: "Permuta",
    OfferKind.DESCONTO: "Pedido de desconto", OfferKind.CONDICAO: "Condição especial",
}  # fmt: skip


@dataclass(frozen=True)
class Offer:
    kind: OfferKind
    amount_cents: int | None
    conditions: tuple[Condition, ...]
    needs_focus: bool
    """Só vale com imóvel em foco: "pago 3.200" sem imóvel é orçamento de busca, não lance."""

    def summary(self) -> str:
        """Resumo estruturado para a Ficha da Proposta (fila do corretor, nunca o cliente)."""
        parts = [KIND_LABELS[self.kind]]
        if self.amount_cents is not None:
            parts.append(_brl(self.amount_cents))
        parts.extend(CONDITION_LABELS[c] for c in self.conditions)
        return " · ".join(parts)


def _brl(cents: int) -> str:
    reais, centavos = divmod(cents, 100)
    return f"R$ {reais:,}".replace(",", ".") + f",{centavos:02d}"


def fold(text: str) -> str:
    """Minúsculas, sem acento e sem caracteres invisíveis (como o validador lê, D126)."""
    no_format = "".join(c for c in text if unicodedata.category(c) != "Cf")
    decomposed = unicodedata.normalize("NFKD", no_format).lower()
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(plain.split())


_NUMBER: Final = (
    r"(?:r\$\s*)?(\d{1,3}(?:[.\s]\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)"
    r"(?:\s*(milhoes|milhao|mil|mi|k)\b)?"
)
_OFFER_VERB: Final = re.compile(
    r"\b(?:ofere[cç]o|oferto|proponho|minha proposta|uma proposta|proposta de|faco uma proposta"
    r"|meu lance|um lance|lance de|dou|daria|pago|pagaria|posso pagar|consigo pagar"
    r"|fecho por|fechamos por|fecha por|fechar por|faz por|faria por|sai por|deixa por"
    r"|tenho)\s*:?\s*(?:ate\s+|so\s+|uns\s+|cerca de\s+)?" + _NUMBER
)
_TRADE: Final = re.compile(
    r"\baceit\w*\s+(?:um\s+|uma\s+|meu\s+|minha\s+)?"
    r"(carro|moto|veiculo|caminhao|terreno|lote|apartamento|casa|imovel|permuta|troca)\b"
    r"|\bpermuta\b|\b(?:dar|dou|entrar com|entra)\s+(?:o\s+|meu\s+|um\s+)?(carro|moto|terreno)"
    r"\s+(?:na|como|de)\b|\b(carro|moto|terreno)\s+(?:na|como)\s+(?:troca|parte|entrada)\b"
)
_DISCOUNT: Final = re.compile(
    r"\bdesconto\b|\bnegociavel\b|\bnegociar\b|\bpechinch|\bvalor melhor\b|\bmelhorar o valor\b"
    r"|\b(?:abaix|baix|reduz|diminu)\w*\s+(?:o |a |um pouco )?(?:valor|preco|diaria|aluguel)"
    r"|\b(?:fecha|fechar|faz|faria|sai|deixa)\s+por\s+(?:esse|este|isso|menos|um valor)"
)
_CONDITIONS: Final = (
    (Condition.A_VISTA, re.compile(r"\ba vista\b")),
    (Condition.FINANCIAMENTO, re.compile(r"\bfinanci\w*")),
    (Condition.ENTRADA, re.compile(r"\bentrada\b")),
    (Condition.SEM_CAUCAO, re.compile(r"\bsem (?:caucao|deposito|fiador)\b")),
    (Condition.PARCELADO, re.compile(r"\bparcel\w*|\bem \d+ ?x\b")),
)
_FOCUS_ONLY: Final = frozenset({"tenho", "pago", "pagaria", "posso", "consigo", "dou", "daria"})
"""Verbos que, sem imóvel em foco, costumam ser orçamento de busca ("tenho 400 mil")."""
_NEEDS_MONEY_CUE: Final = frozenset({"tenho", "dou", "daria"})
"""Verbos ambíguos: só contam com sinal de dinheiro (R$, reais, mil, à vista)."""
_MONEY_CUE: Final = re.compile(r"r\$|\breais\b|\bmil\b|\d\s*k\b|\bmilh|\ba vista\b")
_SCALE: Final = {
    "mil": 1_000,
    "k": 1_000,
    "milhao": 1_000_000,
    "milhoes": 1_000_000,
    "mi": 1_000_000,
}


def parse_amount(number: str, scale: str | None) -> int | None:
    """ "400" + "mil" → 40_000_000 centavos; "3.200" → 320_000; "450.000" → 45_000_000."""
    digits = re.sub(r"[.\s]", "", number).replace(",", ".")
    try:
        value = Decimal(digits)
    except InvalidOperation:
        return None
    value *= _SCALE.get(scale or "", 1)
    if value <= 0 or value > Decimal(1_000_000_000):  # teto de sanidade
        return None
    return int(value * 100)


def _conditions(folded: str) -> list[Condition]:
    return [c for c, pattern in _CONDITIONS if pattern.search(folded)]


def detect_offer(text: str | None) -> Offer | None:
    """Lance, proposta, permuta, desconto ou condição especial do cliente; `None` se não."""
    folded = fold(text or "")
    if not folded:
        return None
    conditions = _conditions(folded)
    if match := _OFFER_VERB.search(folded):
        verb = match.group(0).split()[0]
        amount = parse_amount(match.group(1), match.group(2))
        money = verb not in _NEEDS_MONEY_CUE or _MONEY_CUE.search(folded)
        if amount is not None and amount >= MIN_OFFER_CENTS and money:
            trade = _TRADE.search(folded)
            found = [*conditions, *([Condition.PERMUTA] if trade else [])]
            return Offer(OfferKind.VALOR, amount, tuple(dict.fromkeys(found)), verb in _FOCUS_ONLY)
    if _TRADE.search(folded):
        return Offer(OfferKind.PERMUTA, None, (Condition.PERMUTA, *conditions), False)
    if _DISCOUNT.search(folded):
        return Offer(OfferKind.DESCONTO, None, tuple(conditions), False)
    if Condition.SEM_CAUCAO in conditions:
        return Offer(OfferKind.CONDICAO, None, tuple(conditions), True)
    return None


def excerpt(masked_text: str) -> str:
    """Trecho literal (já mascarado: CPF, cartão, e-mail, Pix) e curto para a ficha da proposta."""
    text = " ".join(masked_text.split())
    return text if len(text) <= MAX_EXCERPT else text[: MAX_EXCERPT - 1].rstrip() + "…"


# --- Templates versionados (proposta-v1): conferidos literalmente nos testes de ouro ----------

REPLY_IN_HOURS: Final = (
    "Anotei sua proposta{para}. Eu não tenho autonomia para negociar nem alterar valores da "
    "ficha aprovada: encaminhei agora ao corretor de plantão, que retorna em breve."
)
REPLY_OUT_OF_HOURS: Final = (
    "Anotei sua proposta{para}. Eu não tenho autonomia para negociar nem alterar valores da "
    "ficha aprovada: ela ficou registrada e o corretor retorna assim que o expediente abrir."
)


def reply(property_ref: str | None, *, in_business_hours: bool) -> str:
    """Resposta fixa ao cliente: sem o valor citado, sem aceitar nem recusar nada."""
    template = REPLY_IN_HOURS if in_business_hours else REPLY_OUT_OF_HOURS
    return template.format(para=f" para o imóvel cód. {property_ref}" if property_ref else "")
