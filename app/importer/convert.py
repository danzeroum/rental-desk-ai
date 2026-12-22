"""Conversão de catálogo de demonstração: temporada → venda e locação anual (D053). Puro.

Só para imobiliárias `is_demo` (o comando recusa as demais): os valores são **estimados** a
partir da diária cadastrada e servem para demonstrar a busca de compra e de aluguel anual com
um catálogo realista, nunca para cliente real. Determinístico (hash do código do imóvel):
rodar de novo dá o mesmo resultado, e imóvel já com preço de venda/aluguel não é alterado.

- Diária base: mediana das diárias do imóvel; sem tarifa, estimativa por tipo e quartos.
- Aluguel mensal: diária vezes 18 a 22, em centenas de reais, entre R$ 2.800 e R$ 12.000.
- Venda: aluguel vezes 180 a 220, em milhares de reais, entre R$ 450.000 e R$ 3.500.000.
- Condomínio (apartamento ou casa em condomínio): ~0,11% do valor de venda por mês.
- IPTU por mês: 0,4% do valor de venda ao ano ÷ 12.
- Valores gerados por heurística (aluguel/venda e os encargos acima) ganham **rastro**:
  ficam marcados em `Conversion.estimados` e saem no log `conversao_valores_estimados`,
  para a operação saber o que é estimado e não veio da planilha-fonte.
- Higiene do texto de origem: sobras de planilha no fim do título/bairro (" - SP",
  cidade+UF repetida) são removidas na conversão; nomes legítimos passam intactos.
- Modalidades (`hybrid`): ~60% venda, ~25% locação anual, ~15% as duas.
"""

from __future__ import annotations

import hashlib
import re
import statistics
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final

import structlog

from app.domain.catalog import PropertyData, PropertyType, RateData
from app.domain.modality import LISTING_MODALITIES, Modality

RENT_MIN, RENT_MAX = 280_000, 1_200_000
SALE_MIN, SALE_MAX = 45_000_000, 350_000_000
_APARTMENT: Final = re.compile(r"\b(apartamento|apto|ap|cobertura|flat|studio|kitnet)\b")
_HOUSE: Final = re.compile(r"\b(casa|sobrado|chale|residencia|bangalo)\b")
_LAND: Final = re.compile(r"\b(terreno|lote)\b")
_COMMERCIAL: Final = re.compile(r"\b(sala|loja|galpao|comercial)\b")
_TYPE_PATTERNS: Final = (
    (_APARTMENT, PropertyType.APARTAMENTO),
    (_LAND, PropertyType.TERRENO),
    (_COMMERCIAL, PropertyType.COMERCIAL),
    (_HOUSE, PropertyType.CASA),
)
_CONDO: Final = re.compile(r"\bcondominio\b")

# --- higiene de texto de origem (Bloco C) -----------------------------------------------
_RABO_UF: Final = re.compile("(?:\\s*[-\u2013\u2014]\\s*[A-Z]{2})+\\s*$")
_CIDADE_UF: Final = re.compile(r",(?:[^,]*?)\s*-\s*[A-Z]{2}\s*$")


def limpar_ruidos(texto: str | None) -> str | None:
    """Sobra de planilha sai; nome legítimo fica. Idempotente."""
    if not texto:
        return texto
    limpo = _CIDADE_UF.sub("", texto.strip())
    limpo = _RABO_UF.sub("", limpo).strip()
    return limpo or texto


ESTIMADOS_CAMPOS: Final = (
    "monthly_rent_cents",
    "sale_price_cents",
    "condo_fee_cents",
    "iptu_cents",
)


def campos_estimados(before: PropertyData, after: PropertyData) -> tuple[str, ...]:
    """Campos preenchidos pela heurística (vinham vazios da fonte); rastro para a operação."""
    return tuple(
        c for c in ESTIMADOS_CAMPOS if getattr(before, c) is None and getattr(after, c) is not None
    )


class Mode(StrEnum):
    HYBRID = "hybrid"
    SALE = "sale"
    ANNUAL = "annual"


@dataclass(frozen=True)
class Conversion:
    before: PropertyData
    after: PropertyData

    @property
    def changed(self) -> bool:
        return self.before != self.after

    @property
    def estimados(self) -> tuple[str, ...]:
        """Campos do imóvel que a heurística preencheu (vazios na fonte)."""
        return campos_estimados(self.before, self.after)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _seed(code: str, salt: str) -> int:
    return int.from_bytes(hashlib.sha256(f"{salt}:{code}".encode()).digest()[:8], "big")


def _between(code: str, salt: str, low: int, high: int) -> int:
    """Inteiro determinístico em [low, high] para o imóvel."""
    return low + _seed(code, salt) % (high - low + 1)


def _round(cents: int, step_reais: int) -> int:
    step = step_reais * 100
    return max(step, (cents + step // 2) // step * step)


def infer_type(prop: PropertyData) -> PropertyType:
    """Tipo pelo título e observações; sem pista, casa (o mais comum no litoral)."""
    if prop.property_type is not None:
        return prop.property_type
    text = _fold(f"{prop.title} {prop.public_notes or ''}")
    for pattern, kind in _TYPE_PATTERNS:
        if pattern.search(text):
            return kind
    return PropertyType.CASA


def base_daily_cents(prop: PropertyData, rates: Sequence[RateData], kind: PropertyType) -> int:
    """Mediana das diárias (sem zeros); sem tarifa, R$ 300 + R$ 150 por quarto (apto: menos 20%)."""
    dailies = [r.daily_cents for r in rates if r.property_code == prop.code and r.daily_cents > 0]
    if dailies:
        return int(statistics.median(dailies))
    estimate = (300 + 150 * (prop.bedrooms or 2)) * 100
    return estimate * 4 // 5 if kind is PropertyType.APARTAMENTO else estimate


def modalities_for(code: str, mode: Mode) -> tuple[Modality, ...]:
    if mode is Mode.SALE:
        return (Modality.VENDA,)
    if mode is Mode.ANNUAL:
        return (Modality.LOCACAO_ANUAL,)
    bucket = _seed(code, "modalidade") % 100
    if bucket < 60:  # noqa: PLR2004 - distribuição pedida: 60/25/15
        return (Modality.VENDA,)
    if bucket < 85:  # noqa: PLR2004
        return (Modality.LOCACAO_ANUAL,)
    return (Modality.LOCACAO_ANUAL, Modality.VENDA)


def convert_property(
    prop: PropertyData, rates: Sequence[RateData], mode: Mode = Mode.HYBRID
) -> PropertyData:
    """Imóvel só de temporada ganha modalidade de venda/locação e valores estimados.
    Já oferecido em venda ou locação: volta igual (idempotente)."""
    if any(m in LISTING_MODALITIES for m in prop.modalities):
        return prop
    code = prop.code
    clean = replace(
        prop,
        title=limpar_ruidos(prop.title) or prop.title,
        neighborhood=(limpar_ruidos(prop.neighborhood) or prop.neighborhood)
        if prop.neighborhood
        else None,
    )
    kind = infer_type(clean)
    daily = base_daily_cents(prop, rates, kind)
    rent = prop.monthly_rent_cents or min(
        RENT_MAX, max(RENT_MIN, _round(daily * _between(code, "aluguel", 18, 22), 100))
    )
    sale = prop.sale_price_cents or min(
        SALE_MAX, max(SALE_MIN, _round(rent * _between(code, "venda", 180, 220), 1000))
    )
    in_condo = kind is PropertyType.APARTAMENTO or bool(
        _CONDO.search(_fold(f"{clean.title} {clean.neighborhood or ''} {clean.public_notes or ''}"))
    )
    condo = prop.condo_fee_cents
    if condo is None and in_condo:
        condo = _round(sale * 11 // 10_000, 10)
    iptu = clean.iptu_cents or _round(sale * 4 // 1000 // 12, 10)
    base = replace(
        clean, modalities=modalities_for(code, mode), property_type=kind,
        sale_price_cents=sale, monthly_rent_cents=rent, condo_fee_cents=condo, iptu_cents=iptu,
    )  # fmt: skip
    est = campos_estimados(prop, base)
    if est:
        structlog.get_logger().info("conversao_valores_estimados", code=code, campos=list(est))
    return base


def convert_catalog(
    properties: Sequence[PropertyData], rates: Sequence[RateData], mode: Mode = Mode.HYBRID
) -> list[Conversion]:
    return [Conversion(p, convert_property(p, rates, mode)) for p in properties]
