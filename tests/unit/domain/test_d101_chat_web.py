"""D101 ponta-a-ponta no chat web e nos textos ao cliente (regressão com dados sintéticos).

Toda superfície pública — página da ficha, cards e respostas do assistente — deve consumir o
mesmo saneamento de dados privados (logradouro, códigos internos tipo IVV14L/AP00059 e
"Módulo NN"). Este arquivo reproduz o caso real (HZL0007) apenas com dados fabricados.
"""

import typing
from datetime import date

from app.domain import render, sharing
from app.domain.catalog import PropertyData
from app.domain.listing import ListingOffer, ListingOutcome
from app.domain.modality import Modality
from app.domain.pricing import Quote, Stay
from app.domain.search import Offer, SearchOutcome

SUJO = "Passeio do Pontal, Riviera de São Lourenço, Bertioga, SP / IVV14L | Módulo 02"
SEGREDOES: tuple[str, ...] = ("Passeio", "IVV14L", "Módulo")
IN, OUT = date(2026, 12, 28), date(2027, 1, 2)


@typing.no_type_check
def make_prop(**over: object) -> PropertyData:
    base: dict[str, object] = {
        "code": "CASA12",
        "title": "Casa Azul",
        "neighborhood": SUJO,
        "photos_url": "https://f/casa12",
        "max_guests": 12,
        "bedrooms": 5,
        "suites": 3,
        "bathrooms": 4,
        "parking_spots": 2,
        "has_pool": True,
        "accepts_pets": None,
        "allows_parties": False,
        "ac_in_bedrooms": True,
        "has_wifi": True,
        "has_barbecue": True,
        "beach_distance_m": 150,
        "public_notes": None,
    }
    return PropertyData(**{**base, **over})


def sem_vazamento(texto: str) -> None:
    for segredo in SEGREDOES:
        assert segredo not in texto, f"{segredo!r} vazou em:\n{texto}"


def oferta_temporada(prop: PropertyData) -> Offer:
    quote = Quote(prop.code, 5, 1_530_000, 30_000, frozenset(), None, None)
    return Offer(prop, quote, over_budget=False, availability_confirmed=True)


def resultado_busca(prop: PropertyData) -> SearchOutcome:
    return SearchOutcome((oferta_temporada(prop),), data_stale=False, over_budget=False)


def quote_card(prop: PropertyData) -> str:
    quote = Quote(prop.code, 5, 1_530_000, 30_000, frozenset(), None, None)
    return render.render_quote_card(prop, quote, Stay(IN, OUT))


def listing_card(prop: PropertyData) -> str:
    offer = ListingOffer(prop, Modality.VENDA, 500_000_00, over_budget=False)
    return render.render_listing_card(offer)


def outcome_listingagens(prop: PropertyData) -> ListingOutcome:
    return ListingOutcome(
        Modality.VENDA, (ListingOffer(prop, Modality.VENDA, 500_000_00, False),), over_budget=False
    )


# --- Superfícies de texto ao cliente (render) ---------------------------------------------------


def test_contaminacao_nao_vaza_no_card_da_busca() -> None:
    sem_vazamento(render.render_offers(resultado_busca(make_prop()), IN, OUT))


def test_contaminacao_nao_vaza_no_card_de_cotacao() -> None:
    sem_vazamento(quote_card(make_prop()))


def test_contaminacao_nao_vaza_no_card_de_venda_e_locacao() -> None:
    sem_vazamento(listing_card(make_prop()))


def test_contaminacao_nao_vaza_no_brief_do_imovel_citado() -> None:
    sem_vazamento(render.render_brief(make_prop(), (Modality.TEMPORADA,)))


def test_contaminacao_nao_vaza_nas_respostas_de_atributos() -> None:
    prop = make_prop()
    for asked in ("capacidade", "piscina", "suítes", "praia"):
        resposta = render.answer_attribute(prop, asked)
        if resposta is not None:
            sem_vazamento(resposta)
    prices = render._prices_answer(prop, (Modality.LOCACAO_ANUAL,))
    if prices is not None:
        sem_vazamento(prices)


def test_area_do_titulo_sai_sem_os_segreodos_do_restante_do_titulo() -> None:
    prop = make_prop(title="Apartamento de 73 m² — " + SUJO)
    area = render.area_from_title(prop)
    assert area == "73 m²"
    sem_vazamento(render._area_answer(prop) or "")


# --- Página da ficha (sharing): mantém título/bairro limpos -------------------------------------


def test_sharing_publico_continua_limpo_com_bairro_contaminado() -> None:
    prop = make_prop()
    listing = sharing.public_listing(prop, (Modality.VENDA,), region="Bertioga")
    sem_vazamento(listing.title)
    sem_vazamento(listing.location or "")
    sem_vazamento(sharing.og_title(listing))
    sem_vazamento(sharing.og_description(listing))


def test_bairro_sujo_nao_entra_nem_no_ogt_itle_nem_na_localizacao() -> None:
    prop = make_prop(address="Rua Sintética, 10", postal_code="00000-000")
    listing = sharing.public_listing(prop, (Modality.VENDA,), region="Bertioga")
    assert "Sintética" not in (listing.title + (listing.location or ""))
    assert "00000-000" not in (listing.title + (listing.location or ""))
