"""DMN-05 (D129): textos de divulgação, placa e ficha, a partir só do cadastro aprovado."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.domain import divulgacao, sharing
from app.domain.catalog import PropertyData, PropertyType
from app.domain.divulgacao import Agency
from app.domain.modality import Modality

ALL = (Modality.TEMPORADA, Modality.LOCACAO_ANUAL, Modality.VENDA)
ORIGIN = "https://SEU-SUBDOMINIO.example.com"
MARE = Agency(name="Imobiliária Maré Alta", slug="mare-alta", creci="00000-J", origin=ORIGIN)
SEM_CRECI = replace(MARE, creci=None)


def season(**changes: object) -> PropertyData:
    base = PropertyData(
        code="MA-101", title="Casa Maré Alta", neighborhood="Praia da Enseada", photos_url=None,
        max_guests=8, bedrooms=4, suites=2, bathrooms=3, parking_spots=2, has_pool=True,
        accepts_pets=True, allows_parties=False, ac_in_bedrooms=True, has_wifi=True,
        has_barbecue=True, beach_distance_m=120, public_notes="chave com o zelador",
        property_type=PropertyType.CASA, address="Rua Privada D101, 999", postal_code="11260-999",
    )  # fmt: skip
    return replace(base, **changes)  # type: ignore[arg-type]


def rental(**changes: object) -> PropertyData:
    values: dict[str, object] = {
        "code": "MA-102", "title": "Apartamento Vista Mar",
        "property_type": PropertyType.APARTAMENTO, "modalities": (Modality.LOCACAO_ANUAL,),
        "monthly_rent_cents": 320_000, "condo_fee_cents": 60_000, "iptu_cents": 12_000,
        "max_guests": None,
    }  # fmt: skip
    return season(**{**values, **changes})


def kit(prop: PropertyData, agency: Agency = MARE, **kw: object) -> divulgacao.Kit:
    listing = sharing.public_listing(prop, ALL, region="Litoral Norte", **kw)  # type: ignore[arg-type]
    return divulgacao.build_kit(listing, prop, agency)


def test_post_completo_literal_for_season() -> None:
    assert kit(season(), season_from_cents=145_000).post_completo == (
        "Casa · Praia da Enseada · Litoral Norte · Cód. MA-101\n"
        "TEMPORADA\n"
        "4 dorms. · 2 suítes · 3 banheiros · 2 vagas · até 8 pessoas\n"
        "Temporada: diárias a partir de R$ 1.450,00\n"
        "Piscina · Aceita pet · Ar-condicionado nos quartos · Wi-Fi · Churrasqueira · "
        "A 120 m da praia\n"
        "Valor conferido na ficha aprovada · Atendimento 24h\n"
        "Valores e disponibilidade sujeitos à confirmação do corretor.\n"
        "\n"
        f"Fotos, valores e proposta pelo WhatsApp: {ORIGIN}/i/mare-alta/MA-101?src=social\n"
        "Endereço exato informado somente no atendimento direto.\n"
        "CRECI 00000-J · Imobiliária Maré Alta"
    )


def test_post_completo_with_fees_and_without_creci() -> None:
    text = kit(rental(), SEM_CRECI).post_completo
    assert "Aluguel: R$ 3.200,00 por mês\nCondomínio R$ 600,00/mês · IPTU R$ 120,00/mês" in text
    assert text.endswith(
        "Endereço exato informado somente no atendimento direto.\nImobiliária Maré Alta"
    )
    assert "CRECI" not in text


def test_post_without_fees_has_no_empty_line_for_them() -> None:
    text = kit(rental(condo_fee_cents=None, iptu_cents=None)).post_completo
    assert "Condomínio" not in text and "IPTU" not in text and "\n\n\n" not in text


def test_status_curto_is_one_or_two_lines() -> None:
    text = kit(season(), season_from_cents=145_000).status_curto
    assert text == (
        "Casa · Praia da Enseada (Cód. MA-101) · diárias a partir de R$ 1.450,00"
        " (sujeito à confirmação do corretor)\n"
        f"Veja fotos e fale com o atendimento 24h: {ORIGIN}/i/mare-alta/MA-101?src=social"
        " · CRECI 00000-J"
    )
    assert len(text.splitlines()) <= 2
    short = kit(rental(), SEM_CRECI).status_curto
    assert (
        short.splitlines()[0]
        == "Apartamento · Praia da Enseada (Cód. MA-102) · R$ 3.200,00 por mês"
        " (sujeito à confirmação do corretor)"
    )
    assert "CRECI" not in short


def test_every_format_with_value_carries_broker_notice() -> None:
    """DMN-05 linha 3 (C04): onde há valor, há o aviso de confirmação do corretor."""
    priced = kit(season(), season_from_cents=145_000)
    assert sharing.SUBJECT_NOTICE in priced.post_completo
    assert "(sujeito à confirmação do corretor)" in priced.status_curto
    bare = kit(season())
    assert "R$" not in bare.status_curto and "sujeito à confirmação" not in bare.status_curto
    assert "R$" not in priced.chamada_portal  # portal no Modo Número: sem valor, sem aviso


def test_status_curto_without_price_number() -> None:
    first = kit(season()).status_curto.splitlines()[0]
    assert first == "Casa · Praia da Enseada (Cód. MA-101)"


def test_chamada_portal_has_no_link() -> None:
    text = kit(season()).chamada_portal
    assert text == (
        "Atendimento 24h pelo WhatsApp desta imobiliária — informe o cód. MA-101 para receber "
        "valor atualizado, condições e falar com o plantão."
    )
    assert "http" not in text and "www" not in text


def test_links_per_source() -> None:
    k = kit(season())
    assert k.link_placa.endswith("/i/mare-alta/MA-101?src=placa")
    assert k.link_pdf.endswith("?src=pdf") and k.link_bio.endswith("?src=bio")
    assert k.link_portal.endswith("?src=portal")
    assert all(x.startswith(f"{ORIGIN}/i/") for x in (k.link_placa, k.link_bio, k.link_portal))


@pytest.mark.parametrize("prop", [season(), rental()])
def test_d101_no_address_cep_or_notes_anywhere(prop: PropertyData) -> None:
    k = kit(prop)
    listing = sharing.public_listing(prop, ALL)
    plate = divulgacao.placa(listing, MARE)
    sheet = divulgacao.ficha(listing, MARE)
    blob = " ".join([k.post_completo, k.status_curto, k.chamada_portal, repr(plate), repr(sheet)])
    for private in ("Privada D101", "999", "11260", "zelador"):
        assert private not in blob.replace("MA-1", ""), private
    assert not divulgacao.leaks_private_any(plate, prop)
    assert not divulgacao.leaks_private_any(sheet, prop)


def test_leaking_region_fails_closed() -> None:
    prop = season()
    listing = sharing.public_listing(prop, ALL)
    leaky = replace(listing, location="Rua Privada D101, 999")
    with pytest.raises(divulgacao.PrivateLeakError):
        divulgacao.build_kit(leaky, prop, MARE)
    assert divulgacao.leaks_private_any(divulgacao.placa(leaky, MARE), prop)
    assert divulgacao.leaks_private_any(divulgacao.ficha(leaky, MARE), prop)
    cep_in_title = replace(listing, title="Casa perto do CEP 11260-999")
    assert divulgacao.leaks_private_any(divulgacao.ficha(cep_in_title, MARE), prop)
    assert not divulgacao.leaks_private_any(divulgacao.ficha(listing, MARE), prop)


def test_not_approved_has_no_kit() -> None:
    with pytest.raises(divulgacao.NotApprovedError):
        divulgacao.build_kit(None, season(), MARE)
    other = sharing.public_listing(rental(), ALL)
    with pytest.raises(divulgacao.NotApprovedError):
        divulgacao.build_kit(other, season(), MARE)


def test_placa_fields() -> None:
    plate = divulgacao.placa(sharing.public_listing(season(), ALL), MARE)
    assert plate.header == "PLANTÃO 24H NO WHATSAPP"
    assert plate.deal == "TEMPORADA" and plate.ref == "MA-101"
    assert plate.neighborhood == "Praia da Enseada"
    assert plate.qr_target == f"{ORIGIN}/i/mare-alta/MA-101?src=placa"
    assert plate.footer.startswith("Escaneie o QR Code para ver fotos")


def test_ficha_rows_with_and_without_photo() -> None:
    sheet = divulgacao.ficha(sharing.public_listing(rental(), ALL), MARE)
    rows = dict(sheet.rows)
    assert rows["Código"] == "MA-102" and rows["Negócio"] == "ALUGA-SE"
    assert rows["Taxas"] == "Condomínio R$ 600,00/mês · IPTU R$ 120,00/mês"
    assert sheet.image is None and sheet.qr_target.endswith("?src=pdf")
    assert sheet.notice == "Valores e disponibilidade sujeitos à ficha aprovada."
    photo = rental(photos_url="https://imob.example.com/f/ma-102.jpg")
    assert divulgacao.ficha(sharing.public_listing(photo, ALL), MARE).image is not None


def test_ficha_without_creci() -> None:
    sheet = divulgacao.ficha(sharing.public_listing(season(), ALL), SEM_CRECI)
    assert sheet.creci is None and divulgacao.signature(SEM_CRECI) == "Imobiliária Maré Alta"
