"""Exibição dos encargos na Ficha Web e nas respostas do assistente (N+1).

Política zero-estimativa: campo ausente vira "Não informado", nunca um valor inventado
e nunca zero enganoso.
"""

from __future__ import annotations

import typing

from app.domain.catalog import PropertyData
from app.domain.modality import Modality
from app.domain.render import _fees


@typing.no_type_check
def prop(**over: object) -> PropertyData:
    base: dict[str, object] = {
        "code": "CASA01",
        "title": "Casa Teste",
        "neighborhood": "Centro",
        "photos_url": "https://f/casa01",
        "max_guests": None,
        "bedrooms": 3,
        "suites": 1,
        "bathrooms": 2,
        "parking_spots": 1,
        "has_pool": None,
        "accepts_pets": None,
        "allows_parties": None,
        "ac_in_bedrooms": None,
        "has_wifi": None,
        "has_barbecue": None,
        "beach_distance_m": None,
        "public_notes": None,
        "modalities": (Modality.LOCACAO_ANUAL,),
        "monthly_rent_cents": 320_000,
    }
    return PropertyData(**{**base, **over})


def test_encargos_ausentes_nao_desaparecem() -> None:
    texto = _fees(prop(condo_fee_cents=None, iptu_cents=None))
    assert "Condomínio: Não informado" in texto
    assert "IPTU: Não informado" in texto


def test_encargos_presentes_formatados() -> None:
    texto = _fees(prop(condo_fee_cents=60_000, iptu_cents=12_000))
    assert "Condomínio:" in texto and "por mês" in texto
    assert "IPTU:" in texto
