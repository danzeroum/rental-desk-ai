"""Catálogo fictício de venda e locação anual: "Imobiliária Demo Litoral" (D052).

Para testes, conjunto de ouro e demonstrações de imobiliárias que vendem e alugam por ano
(como a Rodrigues Imóveis), sem usar dado real. Preços inventados; bairros de Bertioga só como
referência geográfica. Sem tarifas de temporada.
"""

from __future__ import annotations

from typing import Final

from app.domain.catalog import PropertyType
from app.domain.modality import Modality
from app.importer.model import PropertyData, WorkbookData

LISTING_TENANT_NAME: Final = "Imobiliária Demo Litoral"
PHOTOS_BASE: Final = "https://example.com/demo-litoral/fotos"  # RFC 2606: domínio reservado
SALE, RENT = (Modality.VENDA,), (Modality.LOCACAO_ANUAL,)
BOTH = (Modality.LOCACAO_ANUAL, Modality.VENDA)
CASA, APTO = PropertyType.CASA, PropertyType.APARTAMENTO

# código, título, tipo, bairro, quartos, suítes, vagas, piscina, pet, churrasqueira, mobiliado,
# modalidades, venda (R$), aluguel/mês (R$), condomínio/mês (R$), IPTU/mês (R$)
_ROWS: Final[tuple[tuple[object, ...], ...]] = (
    ("LT01", "Casa Maitinga Jardim", CASA, "Maitinga", 3, 1, 2,
     True, True, True, False, SALE, 850_000, None, None, 180),
    ("LT02", "Casa Indaiá Família", CASA, "Indaiá", 4, 2, 3,
     True, False, True, False, SALE, 1_250_000, None, 650, 320),
    ("LT03", "Apartamento Riviera Vista", APTO, "Riviera", 2, 1, 1,
     True, True, True, True, BOTH, 690_000, 4_500, 900, 150),
    ("LT04", "Casa Maitinga Quintal", CASA, "Maitinga", 2, 0, 1,
     False, True, True, False, RENT, None, 3_200, None, 95),
    ("LT05", "Apartamento Centro Prático", APTO, "Centro", 1, 0, 1,
     False, False, False, True, RENT, None, 2_100, 450, 60),
    ("LT06", "Casa Indaiá Alto Padrão", CASA, "Indaiá", 5, 3, 4,
     True, True, True, True, BOTH, 2_400_000, 12_000, 1_100, 610),
    ("LT07", "Apartamento Riviera Pé na Areia", APTO, "Riviera", 3, 2, 2,
     True, False, True, False, SALE, 1_480_000, None, 1_350, 290),
    ("LT08", "Casa Vista Linda Simples", CASA, "Vista Linda", 2, 1, 1,
     False, True, False, False, BOTH, 420_000, 2_600, None, 70),
)  # fmt: skip


def _cents(reais: object) -> int | None:
    return None if reais is None else int(str(reais)) * 100


def _property(row: tuple[object, ...]) -> PropertyData:
    (code, title, kind, where, bedrooms, suites, parking, pool, pets, bbq, furnished,
     modalities, sale, rent, condo, iptu) = row  # fmt: skip
    return PropertyData(
        code=str(code), title=str(title), neighborhood=str(where),
        photos_url=f"{PHOTOS_BASE}/{str(code).lower()}", max_guests=None,
        bedrooms=int(str(bedrooms)), suites=int(str(suites)), bathrooms=None,
        parking_spots=int(str(parking)), has_pool=bool(pool), accepts_pets=bool(pets),
        allows_parties=None, ac_in_bedrooms=None, has_wifi=None, has_barbecue=bool(bbq),
        beach_distance_m=None, public_notes=None,
        modalities=modalities,  # type: ignore[arg-type]
        property_type=kind,  # type: ignore[arg-type]
        sale_price_cents=_cents(sale), monthly_rent_cents=_cents(rent),
        condo_fee_cents=_cents(condo), iptu_cents=_cents(iptu), furnished=bool(furnished),
    )  # fmt: skip


def build_listing_sample() -> WorkbookData:
    return WorkbookData(
        properties=[_property(row) for row in _ROWS],
        rules={
            "visitas": "com hora marcada, de segunda a sábado",
            "garantia": "seguro fiança ou caução",
        },
    )
