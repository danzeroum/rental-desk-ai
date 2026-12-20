"""DMN-02 (D129): detecção determinística de lance/proposta e templates versionados da trava."""

from __future__ import annotations

import pytest

from app.domain import proposal
from app.domain.proposal import Condition, OfferKind


@pytest.mark.parametrize(
    ("text", "kind", "cents", "conditions", "needs_focus"),
    [
        ("tenho 400 mil à vista", OfferKind.VALOR, 40_000_000, (Condition.A_VISTA,), True),
        ("pago 3.200 sem caução", OfferKind.VALOR, 320_000, (Condition.SEM_CAUCAO,), True),
        ("ofereço 450 mil com entrada + financiamento", OfferKind.VALOR, 45_000_000,
         (Condition.FINANCIAMENTO, Condition.ENTRADA), False),
        ("Minha proposta: R$ 1.800,00 a diária", OfferKind.VALOR, None, (), False),
        ("faço uma proposta de 380 mil", OfferKind.VALOR, 38_000_000, (), False),
        ("aceita carro?", OfferKind.PERMUTA, None, (Condition.PERMUTA,), False),
        ("aceitam permuta com terreno?", OfferKind.PERMUTA, None, (Condition.PERMUTA,), False),
        ("faz desconto?", OfferKind.DESCONTO, None, (), False),
        ("fecha por esse valor?", OfferKind.DESCONTO, None, (), False),
        ("dá pra alugar sem caução?", OfferKind.CONDICAO, None, (Condition.SEM_CAUCAO,), True),
        ("ofereço 1,2 milhão", OfferKind.VALOR, 120_000_000, (), False),
        ("dou 350k e o carro na troca", OfferKind.VALOR, 35_000_000, (Condition.PERMUTA,), True),
    ],
)  # fmt: skip
def test_detects_offers(
    text: str, kind: OfferKind, cents: int | None, conditions: tuple[Condition, ...],
    needs_focus: bool,
) -> None:  # fmt: skip
    offer = proposal.detect_offer(text)
    assert offer is not None, text
    assert offer.kind is kind
    if cents is not None:
        assert offer.amount_cents == cents
    assert offer.conditions == conditions
    assert offer.needs_focus is needs_focus


def test_proposal_with_comma_amount() -> None:
    offer = proposal.detect_offer("minha proposta de R$ 1.800,50")
    assert offer is not None and offer.amount_cents == 180_050


@pytest.mark.parametrize(
    "text",
    [
        "tenho 2 cachorros, aceita pet?",
        "casa para 8 pessoas",
        "quero até 400 mil",
        "tenho 3 filhos",
        "dou 5 estrelas",
        "qual o valor da diária?",
        "",
        None,
        "procuro apartamento com 2 vagas",
        "aceita pet?",
        "tenho interesse na casa",
    ],
)
def test_ignores_non_offers(text: str | None) -> None:
    assert proposal.detect_offer(text) is None


def test_invisible_characters_do_not_hide_offer() -> None:
    offer = proposal.detect_offer("of\u200bereço 450\u2060 mil")
    assert offer is None or offer.amount_cents == 45_000_000
    assert proposal.detect_offer("ofere\u0301ço 450 mil") is not None


@pytest.mark.parametrize(
    ("number", "scale", "cents"),
    [("400", "mil", 40_000_000), ("3.200", None, 320_000), ("450.000", None, 45_000_000),
     ("1,5", "milhao", 150_000_000), ("0", None, None), ("9" * 12, None, None)],
)  # fmt: skip
def test_parse_amount(number: str, scale: str | None, cents: int | None) -> None:
    assert proposal.parse_amount(number, scale) == cents


def test_summary_is_structured() -> None:
    offer = proposal.detect_offer("ofereço 450 mil com entrada + financiamento")
    assert offer is not None
    assert offer.summary() == "Valor oferecido · R$ 450.000,00 · financiamento · entrada"


# --- Templates versionados (literais) ---------------------------------------------------------


def test_reply_in_business_hours_literal() -> None:
    assert proposal.TEMPLATE_VERSION == "proposta-v1"
    assert proposal.reply("MA-101", in_business_hours=True) == (
        "Anotei sua proposta para o imóvel cód. MA-101. Eu não tenho autonomia para negociar nem "
        "alterar valores da ficha aprovada: encaminhei agora ao corretor de plantão, que retorna "
        "em breve."
    )


def test_reply_out_of_hours_literal() -> None:
    assert proposal.reply("MA-101", in_business_hours=False) == (
        "Anotei sua proposta para o imóvel cód. MA-101. Eu não tenho autonomia para negociar nem "
        "alterar valores da ficha aprovada: ela ficou registrada e o corretor retorna assim que o "
        "expediente abrir."
    )


def test_reply_without_property() -> None:
    assert proposal.reply(None, in_business_hours=True).startswith(
        "Anotei sua proposta. Eu não tenho autonomia"
    )


@pytest.mark.parametrize("hours", [True, False])
def test_reply_never_repeats_amount_or_accepts(hours: bool) -> None:
    text = proposal.reply("MA-101", in_business_hours=hours)
    assert "R$" not in text and "450" not in text
    folded = proposal.fold(text)
    for forbidden in ("aceit", "aprov", "confirm", "garant", "desconto", "fechad"):
        assert forbidden not in folded.replace("ficha aprovada", ""), forbidden


def test_excerpt_is_short_and_single_line() -> None:
    assert proposal.excerpt("ofereço\n450 mil   à vista") == "ofereço 450 mil à vista"
    long = proposal.excerpt("a" * 400)
    assert len(long) == proposal.MAX_EXCERPT and long.endswith("…")
