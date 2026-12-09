"""D080: desvios da bateria de 65 blocos com IA real (Maritaca S5-br-sp).

Cada teste do motor usa a extração que a IA real devolveu na bateria (roteiro por turno), para
provar que a correção está no código e não depende da IA acertar.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMResponse
from app.domain import render
from app.domain.budget import completes_thousands, price_concern, scale
from app.domain.catalog import PropertyType, SortOrder
from app.domain.listing import ListingQuery, search_listings
from app.domain.modality import Modality
from app.domain.prompts import EXTRACTION_SYSTEM
from app.domain.state import ConversationState
from app.importer.listing_sample import build_listing_sample
from app.importer.sample import build_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 9)  # quarta-feira
BOTH = (Modality.LOCACAO_ANUAL, Modality.VENDA)
SEASON = (Modality.TEMPORADA,)
LISTINGS = build_listing_sample().properties


def extraction(intent: str = "search", **slots: Any) -> dict[str, Any]:
    refers_to = slots.pop("refers_to", None)
    attribute = slots.pop("attribute_asked", None)
    return {"intent": intent, "slots_update": slots, "refers_to": refers_to,
            "attribute_asked": attribute}  # fmt: skip


class ScriptLLM(FakeLLM):
    """Extração roteirizada (a da IA real na bateria); a redação fica com o FakeLLM."""

    def __init__(self, turns: list[dict[str, Any]]) -> None:
        super().__init__()
        self.turns = list(turns)

    async def complete_json(self, **kwargs: Any) -> LLMResponse:
        response = await super().complete_json(**kwargs)
        if kwargs.get("system") != EXTRACTION_SYSTEM:
            return response
        return LLMResponse(text=json.dumps(self.turns.pop(0)), model=response.model)


class Chat:
    def __init__(
        self,
        turns: list[dict[str, Any]],
        *,
        modalities: tuple[Modality, ...] = BOTH,
        season: bool = False,
        rules: dict[str, str] | None = None,
        profile: dict[str, str] | None = None,
    ) -> None:
        data = build_sample(2026) if season else build_listing_sample()
        self.catalog = Catalog("0" * 64, data.properties, data.rates, data.blocks, rules or {})
        self.engine = ConversationEngine(ScriptLLM(turns))
        self.state, self.modalities, self.profile = ConversationState(), modalities, profile or {}

    async def say(self, text: str) -> TurnResult:
        ctx = TurnContext(
            today=TODAY, tenant_name="X", assistant_name="Lia", tone="formal",
            privacy_url="https://x/p", first_response=False, state=self.state, history=[],
            new_text=text, catalog=self.catalog, data_fresh=True, modalities=self.modalities,
            institutional_profile=self.profile,
        )  # fmt: skip
        result = await self.engine.run(ctx)
        self.state = result.state
        return result


# --- 1. Escala do valor, fragmentos e modalidade presumida ----------------------------------


@pytest.mark.parametrize(
    ("text", "previous", "expected"),
    [("mil, tá? tá apertado rs", 450, 450_000), ("k", 300, 300_000), ("mil", 20_000, None),
     ("mil e duzentos", None, None), ("até 450 mil", 450, None)],
)  # fmt: skip
def test_thousands_fragment(text: str, previous: int | None, expected: int | None) -> None:
    assert completes_thousands(text, previous) == expected


def test_scale_rules() -> None:
    sale = scale(500_000, modality=Modality.LOCACAO_ANUAL, presumed=True, enabled=BOTH,
                 rental_said=False)  # fmt: skip
    assert sale.modality is Modality.VENDA  # R$ 500 mil nunca é aluguel mensal
    rent = scale(500_000, modality=None, presumed=True, enabled=BOTH, rental_said=True)
    assert rent.modality is None  # o cliente disse aluguel: não troca
    thousands = scale(450, modality=Modality.VENDA, presumed=False, enabled=BOTH,
                      rental_said=False)  # fmt: skip
    assert thousands.budget_brl == 450_000
    unclear = scale(450, modality=None, presumed=True, enabled=BOTH, rental_said=False)
    assert unclear.ambiguous and unclear.budget_brl == 450
    rent_only = scale(450, modality=None, presumed=True, enabled=(Modality.LOCACAO_ANUAL,),
                      rental_said=False)  # fmt: skip
    assert not rent_only.ambiguous
    season = scale(450, modality=Modality.TEMPORADA, presumed=False, enabled=SEASON,
                   rental_said=False)  # fmt: skip
    assert season.budget_brl == 450 and season.modality is None


@pytest.mark.parametrize(
    ("text", "concern"),
    [("achei as opções muito caras, sinceramente", True), ("tá apertado rs", True),
     ("fecho hoje se fizer um desconto", False), ("faz por 680?", False),
     ("quero casa com 2 quartos", False)],
)  # fmt: skip
def test_price_concern_is_not_negotiation(text: str, concern: bool) -> None:
    assert price_concern(text) is concern


async def test_r12_fragmented_value_becomes_sale_budget() -> None:
    """R12: "até 450" (sem modalidade) pergunta a escala; "mil, tá? tá apertado rs" completa
    450 mil, vira compra e não passa ao corretor; "sobe pra 500 mil, 2 quartos" mantém compra."""
    chat = Chat([
        extraction(budget_max_brl=450),
        extraction("negotiate"),
        extraction(bedrooms_min=2, budget_max_brl=500_000),
    ])  # fmt: skip
    first = await chat.say("procuro algo até 450")
    assert first.text == render.ask_budget_scale(450)
    assert "R$ 450,00 por mês" in first.text and "R$ 450.000,00 para compra" in first.text
    second = await chat.say("mil, tá? tá apertado rs")
    assert second.handoff is None
    assert chat.state.slots.budget_max_cents == 45_000_000
    assert chat.state.slots.modality is Modality.VENDA
    assert "Valor de venda" in second.text and "Aluguel:" not in second.text
    third = await chat.say("na verdade sobe pra 500 mil, mas só se tiver 2 quartos")
    assert chat.state.slots.modality is Modality.VENDA
    assert chat.state.slots.bedrooms_min == 2 and "Aluguel:" not in third.text


async def test_r20_price_complaint_asks_budget_without_handoff() -> None:
    chat = Chat([extraction("negotiate")])
    result = await chat.say("achei as opções muito caras, sinceramente")
    assert result.handoff is None and result.text == render.QUESTIONS["budget"]


async def test_explicit_discount_still_goes_to_broker() -> None:
    chat = Chat([extraction("negotiate")])
    result = await chat.say("se eu pagar à vista consigo desconto?")
    assert result.handoff is not None and result.handoff.reason == "negotiate"


async def test_small_sale_budget_is_in_thousands() -> None:
    chat = Chat([extraction(modality="venda", property_type="casa", budget_max_brl=450)])
    await chat.say("casa à venda até 450")
    assert chat.state.slots.budget_max_cents == 45_000_000


def test_budget_ceiling_lists_within_first_even_after_most_expensive() -> None:
    """R5: "e o mais caro?" seguido de "abaixo de 300 mil": o que cabe no teto vem antes."""
    sale = [p for p in LISTINGS if p.offers(Modality.VENDA)]
    budget = sorted(p.sale_price_cents or 0 for p in sale)[1]
    outcome = search_listings(
        ListingQuery(Modality.VENDA, budget_max_cents=budget, sort_order=SortOrder.PRICE_DESC),
        sale,
    )
    flags = [o.within_margin for o in outcome.offers]
    assert flags == sorted(flags)  # nenhum da faixa +10% antes de um dentro do teto


def test_residential_before_commercial_when_type_not_asked() -> None:
    """R1/R13: "os mais baratos para alugar" sem tipo: moradia antes de sala comercial."""
    rent = [p for p in LISTINGS if p.offers(Modality.LOCACAO_ANUAL)]
    room = replace(rent[0], code="SA01", property_type=PropertyType.COMERCIAL,
                   monthly_rent_cents=20_000)  # fmt: skip
    cheapest = search_listings(
        ListingQuery(Modality.LOCACAO_ANUAL, sort_order=SortOrder.PRICE_ASC), [room, *rent]
    )
    assert cheapest.offers[0].property.code != "SA01"
    asked = search_listings(
        ListingQuery(Modality.LOCACAO_ANUAL, property_type=PropertyType.COMERCIAL,
                     sort_order=SortOrder.PRICE_ASC), [room, *rent],
    )  # fmt: skip
    assert asked.offers[0].property.code == "SA01"
