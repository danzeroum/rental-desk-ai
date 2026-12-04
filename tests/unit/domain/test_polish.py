"""Ajustes depois dos testes com o modelo real (D054): cidade no bairro, exigências sem base,
tipo do imóvel na frase da IA, modalidade recusada no resumo e arquivos estáticos versionados."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from app.domain import simulation as sim
from app.domain.catalog import PropertyType
from app.domain.extraction import Extraction, IntentKind, SlotsUpdate, ground_required
from app.domain.listing import ListingQuery, is_generic_place, neighborhood_terms, search_listings
from app.domain.modality import Modality
from app.domain.search import Attribute
from app.domain.state import ConversationState
from app.importer.listing_sample import build_listing_sample
from app.web.common import static_url
from app.workers.engine import Catalog, ConversationEngine, TurnContext

LISTINGS = build_listing_sample().properties


@pytest.mark.parametrize(
    "place", ["Bertioga", "município de Bertioga", "Litoral Norte", "em Bertioga"]
)
def test_city_name_does_not_filter_neighborhood(place: str) -> None:
    assert neighborhood_terms(place) == [] and is_generic_place(place)
    everywhere = search_listings(ListingQuery(Modality.VENDA, PropertyType.CASA), LISTINGS)
    in_city = search_listings(
        ListingQuery(Modality.VENDA, PropertyType.CASA, neighborhood=place), LISTINGS
    )
    assert in_city.offers and in_city.offers == everywhere.offers


def test_city_plus_neighborhood_keeps_the_neighborhood() -> None:
    assert neighborhood_terms("bairro Maitinga em Bertioga") == ["maitinga"]
    found = search_listings(
        ListingQuery(Modality.VENDA, neighborhood="Maitinga em Bertioga"), LISTINGS
    )
    assert {o.property.neighborhood for o in found.offers} == {"Maitinga"}
    assert not is_generic_place("Guarujá") and neighborhood_terms("Guarujá") == ["guaruja"]
    assert sim.neighborhood_label("Bertioga") == "Todos (Bertioga)"
    assert sim.neighborhood_label("Maitinga") == "Maitinga" and sim.neighborhood_label(None) == "—"


def _with_required(*items: str) -> Extraction:
    update = SlotsUpdate.model_validate({"required": list(items)})
    return Extraction(intent=IntentKind.SEARCH, slots_update=update)


def test_required_only_when_the_client_asked() -> None:
    copied = _with_required("churrasqueira", "piscina", "garagem")
    for text in ("Quero uma casa de 4 quartos", "Vocês aceitam caução?"):
        kept, dropped = ground_required(copied, text)
        assert kept.slots_update.required == [] and set(dropped) == {
            Attribute.CHURRASQUEIRA, Attribute.PISCINA, Attribute.GARAGEM,
        }  # fmt: skip
    asked, dropped = ground_required(copied, "Casa com piscina e vaga para 2 carros")
    assert asked.slots_update.required == [Attribute.PISCINA, Attribute.GARAGEM]
    assert dropped == [Attribute.CHURRASQUEIRA]
    pet, _ = ground_required(_with_required("pet", "mobiliado"), "Aceita cachorro? Mobiliado.")
    assert pet.slots_update.required == [Attribute.PET, Attribute.MOBILIADO]
    same, none = ground_required(_with_required(), "qualquer coisa")
    assert same.slots_update.required == [] and none == []


class CopyingLLM(FakeLLM):
    """Imita o qwen2.5:7b dos testes reais: copia exigências do esquema para `required`."""

    def _extract(self, user: str) -> dict[str, object]:
        data = super()._extract(user)
        data["slots_update"]["required"] = ["churrasqueira", "piscina", "garagem"]
        return data


def _ctx(text: str, *, catalog: Catalog, modalities: tuple[Modality, ...]) -> TurnContext:
    return TurnContext(
        today=date(2026, 12, 4), tenant_name="X", assistant_name="Lia", tone="formal",
        privacy_url="https://x/p", first_response=False, state=ConversationState(), history=[],
        new_text=text, catalog=catalog, data_fresh=True, modalities=modalities,
    )  # fmt: skip


async def test_engine_ignores_copied_requirements() -> None:
    data = build_listing_sample()
    catalog = Catalog("0" * 64, data.properties, data.rates, data.blocks)
    result = await ConversationEngine(CopyingLLM()).run(
        _ctx("Quero comprar uma casa de 4 quartos", catalog=catalog, modalities=(Modality.VENDA,))
    )
    assert result.state.slots.required == [] and result.listing is not None
    assert [o.property.code for o in result.listing.offers] == ["LT02", "LT06"]


def test_kind_term_and_wrong_kind() -> None:
    flats = [p for p in LISTINGS if p.property_type is PropertyType.APARTAMENTO]
    houses = [p for p in LISTINGS if p.property_type is PropertyType.CASA]
    assert render.kind_term(flats) == "apartamentos"
    assert render.kind_term(houses) == "casas"
    assert render.kind_term([*flats, *houses]) == "imóveis"
    assert render.kind_term([replace(flats[0], property_type=None)]) is None  # sem tipo
    assert render.wrong_kind("Temos várias casas para venda.", "apartamentos") == [
        "tipo_de_imovel_errado"
    ]
    assert render.wrong_kind("Separei apartamentos para você.", "apartamentos") == []
    assert render.wrong_kind("Veja estes apartamentos.", "casas") == ["tipo_de_imovel_errado"]
    assert render.wrong_kind("Separei casas e apartamentos.", "imóveis") == [
        "tipo_de_imovel_errado"
    ]
    assert render.wrong_kind("Qualquer frase.", None) == []


async def test_writer_calling_apartments_houses_is_rejected() -> None:
    data = build_listing_sample()
    catalog = Catalog("0" * 64, data.properties, data.rates, data.blocks)
    llm = FakeLLM(writer_text=("Temos várias casas para venda.", "Me diga qual casa prefere."))
    result = await ConversationEngine(llm).run(
        _ctx("Quero comprar apartamento", catalog=catalog, modalities=(Modality.VENDA,))
    )
    assert result.listing is not None
    assert {o.property.property_type for o in result.listing.offers} == {PropertyType.APARTAMENTO}
    assert result.validator["fallback"] is True
    assert result.validator["rejections"][0] == ["tipo_de_imovel_errado"]
    assert "casas" not in result.text.split("1)")[0]  # abertura fixa e neutra
    assert result.text.startswith(render.FALLBACK_OPENING)


def test_refused_modality_shown_in_summary() -> None:
    facts = sim.slot_facts({})
    refused = sim.with_refused_modality(
        facts, {"action": "unsupported_modality", "requested_modality": "temporada"}
    )
    assert {f.label: f.value for f in refused}["Modalidade"] == "Temporada (não atendida)"
    assert sim.with_refused_modality(facts, {"action": "search"}) == facts
    assert sim.with_refused_modality(facts, {}) == facts


def test_static_urls_carry_content_hash() -> None:
    url = static_url("simulador.js")
    assert url.startswith("/static/simulador.js?v=") and len(url.split("?v=")[1]) == 12
    assert static_url("simulador.js") == url
    for bad in ("../common.py", "nao-existe.js"):
        with pytest.raises(ValueError, match="inexistente"):
            static_url(bad)
