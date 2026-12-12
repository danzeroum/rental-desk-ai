"""Catálogo aprovado da imobiliária: imóveis, tarifas e bloqueios. Puro, sem I/O.

Períodos seguem a convenção da estadia: `start_date` ≤ noite < `end_date`.
Dinheiro em centavos.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Final

from app.domain.modality import DEFAULT_MODALITIES, Modality


class PropertyType(StrEnum):
    """Tipo do imóvel (planilha `tipo`, extração `property_type`)."""

    CASA = "casa"
    APARTAMENTO = "apartamento"
    TERRENO = "terreno"
    COMERCIAL = "comercial"


class SortOrder(StrEnum):
    """ "Mais barato" / "mais caro" (D055)."""

    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"


CEP_DIGITS: Final = 8

TYPE_LABELS: Final = {
    PropertyType.CASA: "Casa",
    PropertyType.APARTAMENTO: "Apartamento",
    PropertyType.TERRENO: "Terreno",
    PropertyType.COMERCIAL: "Comercial",
}
_TYPE_ALIASES: Final = {
    "casa": PropertyType.CASA, "sobrado": PropertyType.CASA, "chale": PropertyType.CASA,
    "casa de condominio": PropertyType.CASA, "apartamento": PropertyType.APARTAMENTO,
    "apto": PropertyType.APARTAMENTO, "ap": PropertyType.APARTAMENTO,
    "cobertura": PropertyType.APARTAMENTO, "kitnet": PropertyType.APARTAMENTO,
    "flat": PropertyType.APARTAMENTO, "studio": PropertyType.APARTAMENTO,
    "terreno": PropertyType.TERRENO, "lote": PropertyType.TERRENO,
    "comercial": PropertyType.COMERCIAL, "sala": PropertyType.COMERCIAL,
    "sala comercial": PropertyType.COMERCIAL, "loja": PropertyType.COMERCIAL,
    "galpao": PropertyType.COMERCIAL, "ponto comercial": PropertyType.COMERCIAL,
}  # fmt: skip


def parse_property_type(text: str) -> PropertyType | None:
    """ "Sobrado", "Apto", "Sala comercial"… → tipo; `None` se não reconhecido."""
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    folded = " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())
    return _TYPE_ALIASES.get(folded)


@dataclass(frozen=True)
class PropertyData:
    code: str
    title: str
    neighborhood: str | None
    photos_url: str | None
    max_guests: int | None
    """Obrigatório para temporada; venda e locação anual podem não ter."""
    bedrooms: int | None
    suites: int | None
    bathrooms: int | None
    parking_spots: int | None
    has_pool: bool | None
    accepts_pets: bool | None
    allows_parties: bool | None
    ac_in_bedrooms: bool | None
    has_wifi: bool | None
    has_barbecue: bool | None
    beach_distance_m: int | None
    public_notes: str | None
    modalities: tuple[Modality, ...] = DEFAULT_MODALITIES
    property_type: PropertyType | None = None
    sale_price_cents: int | None = None
    monthly_rent_cents: int | None = None
    condo_fee_cents: int | None = None
    """Condomínio por mês."""
    iptu_cents: int | None = None
    """IPTU por mês (o anual dividido por 12, como no anúncio de locação; D052)."""
    furnished: bool | None = None
    address: str | None = None
    """D101: rua e número (coluna opcional `endereco`). SÓ para a equipe e o mapa da visita:
    nunca entra em ficha, resposta ao cliente ou texto para o LLM (protege o proprietário)."""
    postal_code: str | None = None
    """D101: CEP `00000-000` (coluna opcional `cep`), mesma regra do endereço."""

    def offers(self, modality: Modality) -> bool:
        return modality in self.modalities

    def price_for(self, modality: Modality) -> int | None:
        """Preço cadastrado da modalidade (venda: total; locação anual: por mês)."""
        if modality is Modality.VENDA:
            return self.sale_price_cents
        if modality is Modality.LOCACAO_ANUAL:
            return self.monthly_rent_cents
        return None


@dataclass(frozen=True)
class RateData:
    """Período de tarifa; `end_date` exclusivo (noites de `start_date` até a véspera)."""

    property_code: str
    start_date: date
    end_date: date
    daily_cents: int
    min_nights: int
    package_name: str | None
    package_cents: int | None
    package_closed: bool
    cleaning_fee_cents: int

    def covers(self, night: date) -> bool:
        return self.start_date <= night < self.end_date

    @property
    def is_package(self) -> bool:
        return self.package_cents is not None


@dataclass(frozen=True)
class BlockData:
    property_code: str
    start_date: date
    end_date: date

    def overlaps(self, start: date, end: date) -> bool:
        return self.start_date < end and start < self.end_date


PRIVATE_FIELDS: Final = ("address", "postal_code")
"""D101: campos só da equipe. Vazios, ficam fora do hash do catálogo (planilha antiga mantém o
mesmo hash e não pede nova aprovação só por causa da coluna nova)."""


def postal_code(text: str | None) -> str | None:
    """CEP com 8 dígitos em qualquer formato (`88000000`, `88.000-000`) → `88000-000`.
    `None` se vazio; `ValueError` se não tiver 8 dígitos."""
    if text is None or not text.strip():
        return None
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) != CEP_DIGITS or len(digits) != sum(ch.isalnum() for ch in text):
        raise ValueError("CEP deve ter 8 dígitos, ex.: 88000-000")
    return f"{digits[:5]}-{digits[5:]}"


def maps_query(prop: PropertyData) -> str | None:
    """Busca do mapa da visita (D101): com endereço, `endereço, bairro, CEP`; sem, o de antes
    (`título, bairro`). O catálogo não tem cidade: o CEP desambigua quando existe."""
    if prop.address:
        parts: tuple[str | None, ...] = (prop.address, prop.neighborhood, prop.postal_code)
    else:
        parts = (prop.title, prop.neighborhood)
    text = ", ".join(x for x in parts if x)
    return text or None
