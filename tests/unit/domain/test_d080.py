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


# --- 2. Atributos com dado no cadastro, regras certas e lacuna honesta ----------------------


async def test_r2_details_and_monthly_values_come_from_the_record() -> None:
    """R2: "me fala mais do X", "valor total por mês com condomínio e IPTU" e "quanto fica por
    mês?" respondem com o cadastro (antes: "vou confirmar com o corretor")."""
    chat = Chat([
        extraction("ask_attribute", refers_to="LT03", attribute_asked="detalhes do imóvel"),
        extraction("ask_attribute", refers_to="LT03",
                   attribute_asked="valor total mensal com condomínio e IPTU"),
        extraction("ask_attribute", refers_to="LT05", attribute_asked="valor mensal"),
    ])  # fmt: skip
    details = await chat.say("me fala mais do LT03")
    assert details.text.startswith("*Apartamento Riviera Vista* (LT03)")
    assert "Aluguel: R$ 4.500,00 por mês" in details.text
    assert "Condomínio: R$ 900,00 por mês · IPTU: R$ 150,00 por mês" in details.text
    assert "Total mensal estimado: R$ 5.550,00" in details.text
    assert render.LEGAL_NOTICE in details.text
    total = await chat.say("qual o valor total por mês com condomínio e IPTU?")
    assert "Total mensal estimado: R$ 5.550,00" in total.text
    other = await chat.say("e o LT05, quanto fica por mês?")
    assert "Aluguel: R$ 2.100,00 por mês" in other.text and "R$ 2.610,00" in other.text
    assert render.ATTRIBUTE_UNKNOWN not in other.text


async def test_r19_area_only_from_the_listing_title() -> None:
    chat = Chat([
        extraction("ask_attribute", refers_to="LT03", attribute_asked="metros quadrados"),
        extraction("ask_attribute", refers_to="LT05", attribute_asked="metros quadrados"),
    ])  # fmt: skip
    chat.catalog = replace(chat.catalog, properties=[
        replace(p, title="Apartamento de 73 m² Riviera") if p.code == "LT03" else p
        for p in chat.catalog.properties
    ])  # fmt: skip
    with_area = await chat.say("quantos metros quadrados tem o LT03?")
    assert "tem 73 m²" in with_area.text
    without = await chat.say("e o LT05, quantos metros?")
    assert without.text == render.ATTRIBUTE_UNKNOWN  # sem metragem no anúncio: não estima


async def test_l8_capacity_limit_from_the_record() -> None:
    """L8: "aguenta 15 pessoas? dá pra apertar" responde o limite real (CASA05: 6), sem
    sugerir passar dele; "qual é o limite dela?" responde o número."""
    chat = Chat([
        extraction("ask_attribute", refers_to="CASA05",
                   attribute_asked="capacidade para 15 pessoas", modality="temporada"),
        extraction("ask_attribute", refers_to="CASA05", attribute_asked="limite de hóspedes"),
    ], modalities=SEASON, season=True)  # fmt: skip
    over = await chat.say("a CASA05 aguenta 15 pessoas né? dá pra apertar")
    assert "acomoda até 6 pessoas, então não dá para esse grupo" in over.text
    assert "não dá para passar dela" in over.text
    limit = await chat.say("então qual é o limite dela?")
    assert "recebe até 6 pessoas" in limit.text


RULES = {
    "caução": "consultar condicoes na reserva.",
    "pet_porte": "quando aceito, confirmar porte do animal e eventual taxa.",
    "pet_taxa": "taxa de pet quando aplicavel - consultar equipe.",
    "check-in": "entrada a partir das 14h (confirmar no contato).",
}


@pytest.mark.parametrize(
    ("text", "expected"),
    [("tem taxa extra pra pet? quanto?", "Pet taxa: taxa de pet quando aplicavel"),
     ("aceita cachorro de pequeno porte?", "Pet porte: quando aceito"),
     ("tem caução?", "Caução: consultar condicoes"),
     ("para eu ficar com minha filha menor precisaria de quê?", None)],
)  # fmt: skip
def test_matching_rules_by_the_client_words(text: str, expected: str | None) -> None:
    found = render.matching_rules(RULES, text)
    assert found[0].startswith(expected) if expected else found == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [("tem taxa extra pra pet? quanto?", "Pet taxa: taxa de pet quando aplicavel"),
     ("para eu ficar com minha filha menor precisaria de quê?", render.RULE_UNKNOWN)],
)  # fmt: skip
async def test_l9_s6_rule_follows_the_question_not_the_ai_intent(text: str, expected: str) -> None:
    """L9/S6: a IA marcou "garantia" e a resposta era "Caução: consultar..."."""
    chat = Chat([extraction("guarantee", modality="temporada")], modalities=SEASON, season=True,
                rules=RULES)  # fmt: skip
    result = await chat.say(text)
    assert result.text.startswith(expected) and "Caução" not in result.text
    assert result.handoff is None
