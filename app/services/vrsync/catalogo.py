"""Estado por item do catálogo VRSync (Fase N+2).

Camada PURA: recebe os dados já extraídos do XML pelo adaptador e devolve o estado
canônico de cada imóvel — sem banco, sem rede, relógio injetado.

Regras de ouro:
- Valor ausente NÃO é zero: campos numéricos ficam `None` quando não informados;
  só entram como número quando o dado existe (distinção obrigatória `0` ≠ `None`).
- Preços/encargos saem em centavos (inteiros), na mesma semântica do caminho
  VRSync→planilha oficial do painel, para paridade total entre os dois caminhos.
- O hash canônico usa o pacote `btv-sync` (S5): dicionário puro, sem float,
  NFC nas strings, chaves ordenadas e distinção estrita 0/None/False/"".
- Textos públicos passam pelo saneamento D101 (`app/domain/privacidade.py`);
  campo com forma privada (logradouro/código interno) não vai para ficha nem para IA.
- Nada é inventado: foto só existe se o feed trouxer um link válido.

O tipo deste conector é fixo: `source_kind = xml_feed`; domínio = `catalog`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any, Final

import btv_sync

from app.domain.catalog import PropertyData
from app.domain.privacidade import (
    has_private_shape,
    leaks_private,
    limpar_frases_privadas,
)

SOURCE_KIND_XML_FEED: Final = "xml_feed"
SYNC_DOMAIN_CATALOGO: Final = "catalog"
HASH_ALGORITHM: Final = "sha256"


def _cent(value: Decimal | None) -> int | None:
    """Decimal (reais) → centavos; `None` permanece `None` (nunca vira 0)."""
    if value is None:
        return None
    quantizado = value.quantize(Decimal("0.01"))
    if quantizado <= 0:
        return None
    return int(quantizado * 100)


def texto_publico(texto: str | None, *, prop_code: str = "") -> str | None:
    """Higieniza um texto destinado à superfície pública; `None` se não servir.

    - remove logradouro/parcelamento e códigos internos colados (D101);
    - recusa tudo que ainda tenha forma privada;
    - recusa texto onde reaparece código interno do próprio imóvel.
    """
    if not texto:
        return None
    base = limpar_frases_privadas(texto) or ""
    if not base.strip() or has_private_shape(base):
        return None
    if prop_code and prop_code.lower() in base.lower():
        return None
    return base.strip()


def bairro_publico(bairro: str | None, endereco: str | None, cep: str | None) -> str | None:
    """Bairro pronto para exibição pública: some quando tiver forma privada ou repetir
    o endereço/CEP cadastrado — a mesma régua D101 da ficha e do chat."""
    base = (bairro or "").strip()
    if not base or has_private_shape(base):
        return None
    probe = PropertyData(
        code="", title="", neighborhood=base, photos_url=None, max_guests=None,
        bedrooms=None, suites=None, bathrooms=None, parking_spots=None, has_pool=None,
        accepts_pets=None, allows_parties=None, ac_in_bedrooms=None, has_wifi=None,
        has_barbecue=None, beach_distance_m=None, public_notes=None,
        address=endereco or "", postal_code=cep or "",
    )  # fmt: skip
    return None if leaks_private(base, probe) else base


def item_payload(
    campos: Mapping[str, Any],
    *,
    synced_at: datetime | None = None,
) -> dict[str, Any]:
    """Payload canônico de UM imóvel (base do hash S5).

    Recebe o mapeamento já normalizado pelo adaptador e produz o dicionário que será
    gravado em `property.catalog_content_hash`. Endereço físico e CEP **nunca** entram;
    fotos nunca entram no hash público (são outro subdomínio).
    """
    codigo = str(campos.get("code") or "")
    titulo = texto_publico(campos.get("title"), prop_code=codigo)
    bairro = bairro_publico(
        campos.get("neighborhood"), campos.get("address"), campos.get("postal_code")
    )
    mensal_anual = campos.get("price_rent_yearly")
    mensal = None
    if isinstance(mensal_anual, Decimal) and mensal_anual > 0:
        mensal = int((mensal_anual / Decimal(12)).quantize(Decimal("0.01")) * 100)
    return {
        "external_ref": str(campos.get("ref") or codigo),
        "sync_domain": SYNC_DOMAIN_CATALOGO,
        "source_kind": SOURCE_KIND_XML_FEED,
        "title": titulo,
        "neighborhood": bairro,
        "zone": campos.get("zone"),
        "modalities": sorted({str(m) for m in (campos.get("modalities") or [])}),
        "property_type": campos.get("property_type"),
        "bedrooms": campos.get("bedrooms"),
        "suites": campos.get("suites"),
        "bathrooms": campos.get("bathrooms"),
        "parking_spots": campos.get("parking_spots"),
        "max_guests": campos.get("capacity"),
        "sale_price_cents": _cent(campos.get("price_sale")),
        "monthly_rent_cents": mensal,
        "condo_fee_cents": _cent(campos.get("condo_fee")),
        "iptu_cents": _cent(campos.get("iptu_monthly")),
        "photos_url": campos.get("photos_url"),
        "item_synced_at": synced_at.isoformat() if synced_at is not None else None,
    }


def hash_item(payload: Mapping[str, Any]) -> str:
    """Hash canônico delegando ao pacote btv-sync (S5) — fonte única de verdade."""
    return btv_sync.canonical_item_hash(payload, algorithm=HASH_ALGORITHM)
