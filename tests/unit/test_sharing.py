"""Domínio da Tela-Ponte (D129): DMN-04, origem, tipo de visitante, destinos e vista pública."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.domain import sharing
from app.domain.catalog import PropertyData, PropertyType
from app.domain.modality import Modality
from app.domain.sharing import Availability, EventType, Source, VisitorBucket

ALL = (Modality.TEMPORADA, Modality.LOCACAO_ANUAL, Modality.VENDA)


def prop(**changes: object) -> PropertyData:
    base = PropertyData(
        code="MA-101", title="Casa Maré Alta", neighborhood="Praia da Enseada",
        photos_url=None, max_guests=8, bedrooms=4, suites=2, bathrooms=3, parking_spots=2,
        has_pool=True, accepts_pets=True, allows_parties=False, ac_in_bedrooms=True,
        has_wifi=True, has_barbecue=True, beach_distance_m=120, public_notes="Rua Privada D101",
        property_type=PropertyType.CASA, address="Rua Privada D101, 999", postal_code="11260-999",
    )  # fmt: skip
    return replace(base, **changes)  # type: ignore[arg-type]


# --- DMN-04 -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("in_service", "active", "published", "expected"),
    [
        (True, True, False, Availability.ACTIVE),
        (True, True, True, Availability.ACTIVE),
        (True, False, True, Availability.WITHDRAWN),
        (True, False, False, Availability.NOT_FOUND),
        (False, True, True, Availability.NOT_FOUND),
        (False, False, True, Availability.NOT_FOUND),
    ],
)
def test_dmn04_table(
    in_service: bool, active: bool, published: bool, expected: Availability
) -> None:
    got = sharing.decide_listing(
        tenant_in_service=in_service, in_active_catalog=active, ever_published=published
    )
    assert got is expected


# --- Origem, referência e destino -------------------------------------------------------------


@pytest.mark.parametrize("raw", ["placa", "social", "pdf", "bio", "portal", "direto"])
def test_source_whitelist_accepts_each_value(raw: str) -> None:
    assert sharing.parse_source(raw).value == raw


@pytest.mark.parametrize(
    "raw", [None, "", "PLACA ", "olx", "placa;drop", "<script>", "x" * 300, "zap"]
)
def test_source_outside_whitelist_falls_to_direto(raw: str | None) -> None:
    expected = Source.PLACA if raw == "PLACA " else Source.DIRETO
    assert sharing.parse_source(raw) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("ma-101", "MA-101"), ("MA-101", "MA-101"), ("A", "A"), ("-X", None), ("MA 101", None),
     ("MA/101", None), ("A" * 21, None), ("", None)],
)  # fmt: skip
def test_parse_ref(raw: str, expected: str | None) -> None:
    assert sharing.parse_ref(raw) == expected


@pytest.mark.parametrize("raw", ["whatsapp", "site"])
def test_destination_whitelist(raw: str) -> None:
    assert sharing.parse_destination(raw) is not None


@pytest.mark.parametrize("raw", ["WHATSAPP", "https:", "//evil.example", "url", "", "site?x=1"])
def test_destination_outside_whitelist(raw: str) -> None:
    assert sharing.parse_destination(raw) is None


# --- Tipo de visitante (anti-fraude de contagem) ----------------------------------------------

HUMAN = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36"


@pytest.mark.parametrize(
    "agent",
    [
        "WhatsApp/2.23.20.0", "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
        "Facebot", "Twitterbot/1.0", "TelegramBot (like TwitterBot)",
        "LinkedInBot/1.0 (compatible; Mozilla/5.0)", "Slackbot-LinkExpanding 1.0",
        "Mozilla/5.0 (compatible; Discordbot/2.0)",
    ],
)  # fmt: skip
def test_social_previews(agent: str) -> None:
    assert sharing.classify_visitor(agent) is VisitorBucket.PREVIEW


@pytest.mark.parametrize(
    "agent",
    [None, "", "curl/8.5.0", "python-requests/2.32", "Googlebot/2.1",
     "Mozilla/5.0 (compatible; bingbot/2.0)", "Mozilla/5.0 HeadlessChrome/120",
     "Go-http-client/1.1", "Wget/1.21", "qualquer coisa"],
)  # fmt: skip
def test_other_bots(agent: str | None) -> None:
    assert sharing.classify_visitor(agent) is VisitorBucket.OUTRO


def test_human_browser() -> None:
    assert sharing.classify_visitor(HUMAN) is VisitorBucket.HUMANO


def test_page_event_counts_view_only_for_humans() -> None:
    assert sharing.page_event(VisitorBucket.HUMANO, Availability.ACTIVE) is EventType.VIEW
    assert (
        sharing.page_event(VisitorBucket.HUMANO, Availability.WITHDRAWN) is EventType.FALLBACK_VIEW
    )
    assert (
        sharing.page_event(VisitorBucket.PREVIEW, Availability.ACTIVE) is EventType.PREVIEW_SOCIAL
    )
    assert (
        sharing.page_event(VisitorBucket.PREVIEW, Availability.WITHDRAWN)
        is EventType.PREVIEW_SOCIAL
    )
    assert sharing.page_event(VisitorBucket.OUTRO, Availability.ACTIVE) is None


# --- Links do cadastro ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "ok"),
    [("https://imob.example.com/imovel/ma-101", True), ("http://imob.example.com/x", True),
     ("javascript:alert(1)", False), ("//evil.example.com", False), ("ftp://x.example.com", False),
     ("https://user:pw@evil.example.com", False), ("https://x.example.com/a b", False),
     ('https://x.example.com/"><script>', False), ("", False), (None, False),
     ("https://", False)],
)  # fmt: skip
def test_site_url(raw: str | None, ok: bool) -> None:
    assert (sharing.site_url(raw) is not None) is ok


def test_image_url_only_https_image() -> None:
    assert sharing.image_url("https://cdn.example.com/f/1.JPG") == "https://cdn.example.com/f/1.JPG"
    assert sharing.image_url("http://cdn.example.com/f/1.jpg") is None
    assert sharing.image_url("https://imob.example.com/anuncio/ma-101") is None


def test_whatsapp_link_carries_only_the_code() -> None:
    assert sharing.whatsapp_digits("+55 (00) 00000-0000") == "5500000000000"
    assert sharing.whatsapp_digits("123") is None
    url = sharing.whatsapp_url("5500000000000", "MA-101")
    assert (
        url
        == "https://wa.me/5500000000000?text=Ol%C3%A1%21%20Vi%20o%20im%C3%B3vel%20c%C3%B3d.%20MA-101%20e%20quero%20saber%20mais."
    )


# --- Vista pública e D101 ---------------------------------------------------------------------


def _all_text(view: sharing.PublicListing) -> str:
    return " ".join(
        [view.title, view.typology, view.location or "", *view.price_lines, view.fees or "",
         *view.amenities, sharing.og_title(view), sharing.og_description(view)]
    )  # fmt: skip


def test_public_listing_for_season_house() -> None:
    view = sharing.public_listing(prop(), ALL, season_from_cents=145_000, region="Litoral Norte")
    assert view.deals == ("TEMPORADA",)
    assert view.price_lines == ("Temporada: diárias a partir de R$ 1.450,00",)
    assert view.typology == "4 dorms. · 2 suítes · 3 banheiros · 2 vagas · até 8 pessoas"
    assert view.location == "Praia da Enseada · Litoral Norte"
    assert "Piscina" in view.amenities and "A 120 m da praia" in view.amenities
    assert sharing.og_title(view) == "Casa · Praia da Enseada — Cód. MA-101"
    assert sharing.og_description(view) == (
        f"Temporada: diárias a partir de R$ 1.450,00 · {sharing.PUBLIC_SEAL}"
    )


def test_public_listing_never_carries_address_cep_or_notes() -> None:
    view = sharing.public_listing(prop(), ALL, season_from_cents=145_000)
    text = _all_text(view)
    assert "Privada D101" not in text and "11260" not in text and "999" not in view.title
    assert not sharing.leaks_private(text, prop())


def test_title_repeating_address_is_replaced() -> None:
    leaky = prop(title="Casa na Rua Privada D101, 999")
    assert sharing.public_title(leaky) == "Casa · Praia da Enseada"
    cep = prop(title="Casa CEP 11260999")
    assert sharing.public_title(cep) == "Casa · Praia da Enseada"


def test_neighborhood_with_street_and_module_code_is_scrubbed() -> None:
    # Caso real (HZL0007): bairro carregado com logradouro/código interno vazava pela janela.
    sujo = "Passeio do Pontal, Riviera de São Lourenço, Bertioga, SP / IVV14L | Módulo 02"
    leaked = prop(
        title="Apartamento para locação em Riviera de São Lourenço, Bertioga, com 5 dorm.",
        neighborhood=sujo,
        address=sujo,
        postal_code="",
    )
    view = sharing.public_listing(leaked, ALL)
    text = _all_text(view)
    for secret in ("Passeio", "IVV14L", "Módulo"):
        assert secret not in text
    assert view.location is None


def test_has_private_shape_detects_logradouro_tokens() -> None:
    leaked_samples = (
        "Passeio do Pontal",
        "Alameda do Remo",
        "Estrada da Barra",
        "Praça Central",
        "Largo do Mercado",
        "Quadra 7",
        "Lote 12",
        "Módulo 08",
    )
    for sample in leaked_samples:
        assert sharing._has_private_shape(sample), sample
    clean_samples = ("Riviera de São Lourenço", "Centro", "Praia da Enseada", "Litoral Norte")
    for sample in clean_samples:
        assert not sharing._has_private_shape(sample), sample


def test_public_title_keeps_clean_even_if_bairro_is_dirty() -> None:
    sujo = "Passeio do Pontal / Módulo 02"
    clean_title = "Casa em Riviera de São Lourenço"
    dirty = prop(title=clean_title, neighborhood=sujo)
    assert sharing.public_title(dirty) == clean_title
    both = prop(title="Casa na Rua Privada D101, 999", neighborhood=sujo)
    assert sharing.public_title(both) == "Casa"
    assert sharing.public_title(prop()) == "Casa Maré Alta"


def test_sale_and_rent_with_fees() -> None:
    listing = prop(
        modalities=(Modality.VENDA, Modality.LOCACAO_ANUAL), property_type=PropertyType.APARTAMENTO,
        sale_price_cents=45_000_000, monthly_rent_cents=320_000, condo_fee_cents=60_000,
        iptu_cents=12_000, max_guests=None,
    )  # fmt: skip
    view = sharing.public_listing(listing, ALL)
    assert view.deals == ("VENDE-SE", "ALUGA-SE")
    assert view.price_lines == ("Venda: R$ 450.000,00", "Aluguel: R$ 3.200,00 por mês")
    assert view.fees == "Condomínio R$ 600,00/mês · IPTU R$ 120,00/mês"
    assert "pessoas" not in view.typology


def test_season_without_future_rate_has_no_number() -> None:
    view = sharing.public_listing(prop(), ALL)
    assert view.price_lines == (sharing.SEASON_FALLBACK,)


def test_unknown_attribute_is_not_shown_as_no() -> None:
    view = sharing.public_listing(prop(has_pool=None, accepts_pets=False), ALL)
    assert "Piscina" not in view.amenities and "Aceita pet" not in view.amenities


def test_site_and_image_come_from_photos_link() -> None:
    page = sharing.public_listing(prop(photos_url="https://imob.example.com/ma-101"), ALL)
    assert page.site == "https://imob.example.com/ma-101" and page.image is None
    photo = sharing.public_listing(prop(photos_url="https://imob.example.com/ma-101.webp"), ALL)
    assert photo.image == "https://imob.example.com/ma-101.webp"
    assert sharing.public_listing(prop(photos_url="javascript:x"), ALL).site is None


# --- Fallback: semelhantes --------------------------------------------------------------------


def test_similar_same_neighborhood_first_then_price_band() -> None:
    base = prop(
        code="MA-100", modalities=(Modality.VENDA,), sale_price_cents=100_000_000, max_guests=None
    )
    same_hood = prop(code="MA-103", modalities=(Modality.VENDA,), sale_price_cents=1)
    in_band = prop(
        code="MA-102", neighborhood="Centro", modalities=(Modality.VENDA,),
        sale_price_cents=125_000_000,
    )  # fmt: skip
    out = prop(
        code="MA-104", neighborhood="Centro", modalities=(Modality.VENDA,), sale_price_cents=1
    )
    other_modality = prop(code="MA-105")
    found = sharing.similar(base, [in_band, out, same_hood, other_modality, base])
    assert [p.code for p in found] == ["MA-103", "MA-102"]


def test_similar_without_base_is_empty() -> None:
    assert sharing.similar(None, [prop()]) == []


# --- Política zero-estimativa na exibição dos encargos (N+1) -----------------


def test_encargos_ausentes_aparecem_como_nao_informado() -> None:
    listing = prop(
        modalities=(Modality.LOCACAO_ANUAL,), property_type=PropertyType.CASA,
        monthly_rent_cents=320_000, condo_fee_cents=None, iptu_cents=None, max_guests=None,
    )  # fmt: skip
    view = sharing.public_listing(listing, ALL)
    assert view.fees == "Condomínio Não informado · IPTU Não informado"


def test_encargo_parcial_preserva_o_que_existe() -> None:
    listing = prop(
        modalities=(Modality.VENDA,), property_type=PropertyType.CASA,
        sale_price_cents=45_000_000, condo_fee_cents=None, iptu_cents=12_000, max_guests=None,
    )  # fmt: skip
    view = sharing.public_listing(listing, ALL)
    assert view.fees is not None
    assert "Condomínio Não informado" in view.fees
    assert "IPTU" in view.fees
