"""Feed XML VRSync / CanalPro (ZAP, VivaReal, OLX e CRMs) → planilha oficial (D118).

Rota única: o feed vira um `WorkbookData`, que vira o `.xlsx` do modelo em memória
(`build_workbook`), que passa pela mesma leitura e validação do envio de planilha
(`analyze_workbook` / `prepare_import`) e entra como **rascunho**. Nada aqui aprova nada.

Regras anti-alucinação:
- preço, condomínio e IPTU só quando o feed traz o número (> 0); dinheiro em `Decimal`;
- diária nunca vira aluguel mensal; temporada fica de fora (o feed não traz capacidade nem
  tabela de tarifas);
- comodidade só quando é da unidade ou é política explícita dela (ver `_UNIT_ATTRIBUTES`);
- nada é marcado como "Não": ausente fica vazio (= não sabemos);
- descrição, contato do anunciante e endereço não entram (podem ter dado pessoal).
"""

from __future__ import annotations

import codecs
import hashlib
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import urlsplit

from defusedxml import (  # type: ignore[import-untyped]
    DTDForbidden,
    EntitiesForbidden,
    ExternalReferenceForbidden,
)
from defusedxml.ElementTree import ParseError, fromstring  # type: ignore[import-untyped]

from app.core.config import IMPORTER_MAX_FEED_BYTES_DEFAULT, IMPORTER_MAX_PROPERTIES_DEFAULT
from app.domain.catalog import PropertyData, PropertyType, parse_property_type
from app.domain.modality import Modality
from app.importer.cells import CODE_PATTERN
from app.importer.model import Issue, Severity, WorkbookData
from app.importer.schema import IMOVEIS

if TYPE_CHECKING:
    # Só o tipo, para o mypy; toda leitura passa por `defusedxml` (`fromstring` acima).
    from xml.etree.ElementTree import Element  # nosec B405

MAX_TITLE: Final = IMOVEIS.column("titulo_curto").max_length
MAX_NEIGHBORHOOD: Final = IMOVEIS.column("bairro_ou_modulo").max_length
MAX_URL: Final = IMOVEIS.column("link_fotos").max_length
MAX_COUNT: Final = 1000
"""Quartos, banheiros e vagas acima disso não são de um imóvel: o número fica vazio."""
SAMPLE_SIZE: Final = 5
_CENT: Final = Decimal("0.01")
_MONTHS: Final = Decimal(12)
_DECLARATION: Final = re.compile(rb"^\s*<\?xml[^>]*?encoding\s*=\s*[\"']([A-Za-z0-9._-]+)[\"']")
_DECLARATION_TEXT: Final = re.compile(r"^\s*<\?xml.*?\?>", re.DOTALL)
_LATIN1: Final = frozenset({"iso-8859-1", "iso8859-1", "latin-1", "latin1", "l1", "iso_8859-1"})
_MONEY_CHARS: Final = re.compile(r"^[\d.,]+$")
_GROUPED: Final = re.compile(r"^\d{1,3}(\.\d{3})+$")
_THOUSANDS_DIGITS: Final = 3


class VRSyncError(ValueError):
    """O feed não pode ser convertido; a mensagem vai ao painel e à linha de comando."""


class Reason(StrEnum):
    SEM_PRECO = "sem_preco"
    CODIGO_DUPLICADO = "codigo_duplicado"
    SEM_LINK_FOTOS = "sem_link_fotos"
    TEMPORADA = "temporada_sem_tarifa_ou_capacidade"
    CAMPOS = "campos_obrigatorios_ausentes"
    CODIGO_INVALIDO = "codigo_invalido"


REASON_LABELS: Final = {
    Reason.SEM_PRECO: "sem preço válido para venda ou locação anual",
    Reason.CODIGO_DUPLICADO: "código repetido no feed (ficou a primeira ocorrência)",
    Reason.SEM_LINK_FOTOS: "sem link do anúncio ou das fotos",
    Reason.TEMPORADA: "temporada ou diária (o feed não traz capacidade nem tarifas)",
    Reason.CAMPOS: "sem código, tipo de negócio ou título",
    Reason.CODIGO_INVALIDO: "código com caracteres que a planilha não aceita",
}
MODALITY_KEYS: Final = ("venda", "locacao_anual", "venda_e_locacao_anual")


# --- Leitura segura do XML ----------------------------------------------------------------


def decode_feed(content: bytes) -> str:
    """Texto do feed, na ordem: BOM → `encoding` da declaração → UTF-8 estrito →
    windows-1252 (o "iso-8859-1" dos feeds brasileiros, com aspas curvas e travessão)."""
    if content.startswith(codecs.BOM_UTF8):
        return _strict(content[len(codecs.BOM_UTF8) :], "utf-8")
    if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return _strict(content, "utf-16")
    attempts = ["utf-8", "windows-1252"]
    if match := _DECLARATION.match(content[:200]):
        declared = match.group(1).decode("ascii").lower()
        attempts.insert(0, "windows-1252" if declared in _LATIN1 else declared)
    for encoding in dict.fromkeys(attempts):
        try:
            codecs.lookup(encoding)
            return content.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    raise VRSyncError("não foi possível ler os acentos do feed (codificação desconhecida)")


def _strict(content: bytes, encoding: str) -> str:
    try:
        return content.decode(encoding)
    except UnicodeDecodeError:
        raise VRSyncError(f"o feed diz ser {encoding.upper()} mas tem bytes inválidos") from None


def parse_feed(content: bytes, *, max_bytes: int = IMPORTER_MAX_FEED_BYTES_DEFAULT) -> Element:
    """Raiz do XML, sem DTD, entidades ou referência externa (XXE, "billion laughs")."""
    if len(content) > max_bytes:
        raise VRSyncError(f"o feed passa de {max_bytes // (1024 * 1024)} MB")
    if not content.strip():
        raise VRSyncError("o arquivo está vazio")
    body = _DECLARATION_TEXT.sub("", decode_feed(content), count=1)
    try:
        root: Element = fromstring(
            body.encode("utf-8"), forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except (DTDForbidden, EntitiesForbidden, ExternalReferenceForbidden):
        raise VRSyncError("o XML traz DTD ou entidades; recusado por segurança") from None
    except ParseError as exc:
        line = exc.position[0] if exc.position else "?"
        raise VRSyncError(f"o XML está malformado (perto da linha {line})") from None
    if _local(root.tag) != "ListingDataFeed":
        raise VRSyncError(f"não é um feed VRSync (a raiz é <{_local(root.tag)[:40]}>)")
    return root


def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _child(element: Element | None, name: str) -> Element | None:
    if element is None:
        return None
    return next((c for c in element if _local(c.tag) == name), None)


def _children(element: Element | None, name: str) -> Iterator[Element]:
    if element is not None:
        yield from (c for c in element if _local(c.tag) == name)


def _text(element: Element | None) -> str | None:
    if element is None or element.text is None:
        return None
    return " ".join(element.text.split()) or None


def _listings(root: Element) -> list[Element]:
    container = _child(root, "Listings")
    if container is None:
        raise VRSyncError("o feed não tem o bloco <Listings>")
    return list(_children(container, "Listing"))


# --- Dinheiro e números ---------------------------------------------------------------------


def parse_amount(text: str | None) -> Decimal | None:
    """Valor em reais como `Decimal`; `None` se ausente, ambíguo, zero ou negativo.

    Com vírgula e ponto, o último é o decimal. Só vírgula: decimal. Só pontos: vários são
    milhar; um ponto com 3 dígitos depois é milhar (`1.500` = 1500); com 1 ou 2, decimal.
    """
    if text is None:
        return None
    cleaned = text.replace("R$", "").replace("\u00a0", "").replace(" ", "").strip()
    if not _MONEY_CHARS.match(cleaned) or not any(c.isdigit() for c in cleaned):
        return None
    normalized = _normalize_separators(cleaned)
    if normalized is None:
        return None
    try:
        amount = Decimal(normalized)
    except InvalidOperation:
        return None
    if amount <= 0 or amount != amount.quantize(_CENT):
        return None
    return amount.quantize(_CENT)


def _normalize_separators(text: str) -> str | None:
    if "," in text and "." in text:
        decimal_sep = "," if text.rfind(",") > text.rfind(".") else "."
        thousands = "." if decimal_sep == "," else ","
        whole, _, cents = text.rpartition(decimal_sep)
        return whole.replace(thousands, "") + "." + cents if thousands not in cents else None
    if "," in text:
        return text.replace(",", ".") if text.count(",") == 1 else None
    if text.count(".") > 1:
        return text.replace(".", "") if _GROUPED.match(text) else None
    if "." in text:
        whole, _, tail = text.partition(".")
        return whole + tail if len(tail) == _THOUSANDS_DIGITS else text
    return text


def to_cents(amount: Decimal | None) -> int | None:
    return None if amount is None else int(amount * 100)


def monthly_from_yearly(amount: Decimal | None) -> Decimal | None:
    if amount is None:
        return None
    return (amount / _MONTHS).quantize(_CENT, rounding=ROUND_HALF_UP)


def _count(text: str | None) -> int | None:
    try:
        value = Decimal(text) if text else None
    except InvalidOperation:
        return None
    if value is None or value < 0 or value != value.to_integral_value() or value > MAX_COUNT:
        return None
    return int(value)


# --- Comodidades ----------------------------------------------------------------------------
#
# Regra: só marcar uma comodidade quando ela for atribuível à unidade anunciada ou à política
# explícita dela; infraestrutura coletiva do condomínio nunca vira política permissiva da
# unidade. A comparação é por frase inteira normalizada (nunca por pedaço de palavra), então
# "Salão de Festas" não casa com "festas" nem "Pet Area" com "pet".


def normalize_feature(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.sub(r"[-_/]", " ", plain).split())


_UNIT_ATTRIBUTES: Final[dict[str, frozenset[str]]] = {
    "has_pool": frozenset({"pool", "swimming pool", "private pool", "piscina",
                           "piscina privativa"}),
    "has_barbecue": frozenset({"bbq", "barbecue", "barbecue grill", "churrasqueira",
                               "churrasqueira privativa"}),
    "furnished": frozenset({"furnished", "fully furnished", "mobiliado", "mobiliada",
                            "totalmente mobiliado"}),
    "has_wifi": frozenset({"wifi", "wi fi", "internet", "internet access", "wireless internet",
                           "acesso a internet"}),
    # A coluna é "ar-condicionado NOS QUARTOS": o "Air Conditioning" genérico fica vazio.
    "ac_in_bedrooms": frozenset({"air conditioning in bedrooms",
                                 "air conditioning in all bedrooms",
                                 "ar condicionado nos quartos",
                                 "ar condicionado em todos os quartos"}),
}  # fmt: skip
"""1. Atributos positivos da unidade."""

_UNIT_POLICIES: Final[dict[str, frozenset[str]]] = {
    "accepts_pets": frozenset({"pets allowed", "pet allowed", "aceita animais", "aceita pet",
                               "aceita pets", "permite animais", "animais permitidos"}),
    "allows_parties": frozenset({"parties allowed", "party allowed", "permite festas",
                                 "aceita festas", "festas permitidas"}),
}  # fmt: skip
"""2. Políticas da unidade: só com permissão declarada."""

COLLECTIVE_INFRASTRUCTURE: Final = frozenset({
    "party room", "salao de festas", "salao de festa", "pet area", "area pet", "espaco pet",
    "pet place", "pet space", "dog park", "pet care", "pet play", "playground",
    "espaco gourmet", "gourmet area", "churrasqueira coletiva", "piscina coletiva",
    "air conditioning", "ar condicionado", "central air conditioning",
})  # fmt: skip
"""3. Bloqueio explícito: infraestrutura do condomínio (ou genérica) nunca marca nada."""


def amenities(features: list[str]) -> dict[str, bool]:
    """`{campo: True}` só para o que o feed afirma da unidade; nunca `False`."""
    found: dict[str, bool] = {}
    for raw in features:
        phrase = normalize_feature(raw)
        if not phrase or phrase in COLLECTIVE_INFRASTRUCTURE:
            continue
        for table in (_UNIT_ATTRIBUTES, _UNIT_POLICIES):
            for name, phrases in table.items():
                if phrase in phrases:
                    found[name] = True
    return found


# --- Tipo, título, link ---------------------------------------------------------------------

_TYPE_WORDS: Final = {
    "apartment": "Apartamento", "penthouse": "Apartamento", "flat": "Apartamento",
    "kitnet": "Apartamento", "studio": "Apartamento", "loft": "Apartamento",
    "home": "Casa", "house": "Casa", "condo": "Casa", "sobrado": "Casa",
    "village house": "Casa", "townhouse": "Casa", "two story house": "Casa",
    "land lot": "Terreno", "lot": "Terreno", "land": "Terreno", "allotment land": "Terreno",
}  # fmt: skip


def property_type(text: str | None) -> PropertyType | None:
    """Tipo da planilha: "Residential / Apartment" → Apartamento; "Commercial / …" → Comercial."""
    if not text:
        return None
    words = [normalize_feature(part) for part in text.split("/")]
    label = _TYPE_WORDS.get(words[-1])
    if label is None and words[0] == "commercial":
        label = "Comercial"
    return parse_property_type(label) if label else None


def _short_title(text: str) -> tuple[str, bool]:
    if len(text) <= MAX_TITLE:
        return text, False
    cut = text[: MAX_TITLE - 1].rsplit(" ", 1)[0].rstrip(" ,;:-\u2013")
    return f"{cut}…", True


def _valid_url(text: str | None) -> str | None:
    if not text or len(text) > MAX_URL:
        return None
    parts = urlsplit(text)
    return text if parts.scheme in {"http", "https"} and parts.netloc else None


def _photos_link(listing: Element) -> str | None:
    if link := _valid_url(_text(_child(listing, "DetailViewUrl"))):
        return link
    for item in _children(_child(listing, "Media"), "Item"):
        if (item.get("medium") or "").lower() == "image" and (link := _valid_url(_text(item))):
            return link
    return None


# --- Relatório ------------------------------------------------------------------------------


@dataclass
class VRSyncReport:
    source_sha256: str
    total_listings_lidos: int = 0
    total_validos: int = 0
    por_modalidade: dict[str, int] = field(default_factory=lambda: dict.fromkeys(MODALITY_KEYS, 0))
    exclusoes: dict[str, list[str]] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)
    xlsx_sha256: str | None = None
    catalog_hash: str | None = None

    @property
    def total_excluidos(self) -> int:
        return sum(len(codes) for codes in self.exclusoes.values())

    @property
    def reconciles(self) -> bool:
        return self.total_listings_lidos == self.total_validos + self.total_excluidos

    def exclude(self, reason: Reason, code: str | None, position: int) -> None:
        self.exclusoes.setdefault(reason.value, []).append(code or f"#{position}")

    def to_json(self) -> dict[str, Any]:
        return {
            "source_sha256": self.source_sha256, "xlsx_sha256": self.xlsx_sha256,
            "catalog_hash": self.catalog_hash,
            "total_listings_lidos": self.total_listings_lidos,
            "total_validos": self.total_validos, "total_excluidos": self.total_excluidos,
            "reconcilia": self.reconciles, "por_modalidade": self.por_modalidade,
            "exclusoes": {
                reason: {"total": len(codes), "amostra": codes[:SAMPLE_SIZE]}
                for reason, codes in sorted(self.exclusoes.items())
            },
            "avisos": self.avisos,
        }  # fmt: skip

    def summary_lines(self) -> list[str]:
        lines = [
            f"Imóveis no feed: {self.total_listings_lidos} · entram: {self.total_validos} · "
            f"de fora: {self.total_excluidos}"
            f" ({'confere' if self.reconciles else 'NÃO confere'})",
            f"Venda: {self.por_modalidade['venda']} · Locação anual: "
            f"{self.por_modalidade['locacao_anual']} · as duas: "
            f"{self.por_modalidade['venda_e_locacao_anual']}",
        ]
        lines += [
            f"De fora · {REASON_LABELS[Reason(reason)]}: {len(codes)} "
            f"(ex.: {', '.join(codes[:SAMPLE_SIZE])})"
            for reason, codes in sorted(self.exclusoes.items())
        ]
        return lines

    def as_warnings(self) -> list[Issue]:
        """Resumo e exclusões como avisos do rascunho: a conferência no painel mostra o que
        entrou, o que ficou de fora e por quê (avisos não impedem aprovar)."""
        return [
            Issue(Severity.WARNING, IMOVEIS.name, f"feed XML: {line}")
            for line in self.summary_lines() + self.avisos
        ]


# --- Conversão ------------------------------------------------------------------------------


@dataclass
class VRSyncConversion:
    data: WorkbookData
    report: VRSyncReport


class _ExcludedError(Exception):
    def __init__(self, reason: Reason) -> None:
        self.reason = reason


_TRANSACTIONS: Final = {
    "for sale": "sale", "venda": "sale", "for rent": "rent", "locacao": "rent",
    "aluguel": "rent", "sale/rent": "both", "sale rent": "both", "venda/locacao": "both",
    "for vacation": "vacation", "vacation": "vacation", "temporada": "vacation",
}  # fmt: skip
_MONTHLY: Final = frozenset({"", "monthly", "mensal"})
_YEARLY: Final = frozenset({"yearly", "annual", "anual"})
_DAILY: Final = frozenset({"daily", "diaria", "diario"})


def _transaction(listing: Element) -> str:
    text = _text(_child(listing, "TransactionType"))
    kind = _TRANSACTIONS.get(normalize_feature(text).replace(" / ", "/")) if text else None
    if kind is None and text:
        kind = _TRANSACTIONS.get(" ".join(text.lower().split()))
    if kind is None:
        raise _ExcludedError(Reason.CAMPOS)
    return kind


def _price(element: Element | None) -> Decimal | None:
    if element is None:
        return None
    currency = (element.get("currency") or "BRL").upper()
    return parse_amount(_text(element)) if currency == "BRL" else None


def _period(element: Element | None) -> str:
    return normalize_feature(element.get("period") or "") if element is not None else ""


def _modalities(listing: Element, details: Element | None) -> tuple[
    tuple[Modality, ...], Decimal | None, Decimal | None
]:  # fmt: skip
    kind = _transaction(listing)
    rental = _child(details, "RentalPrice")
    sale = _price(_child(details, "ListPrice")) if kind in {"sale", "both"} else None
    period = _period(rental)
    rent = _price(rental) if kind in {"rent", "both"} and period in _MONTHLY else None
    found = tuple(m for m, v in ((Modality.LOCACAO_ANUAL, rent), (Modality.VENDA, sale)) if v)
    if not found:
        daily = kind == "vacation" or (kind in {"rent", "both"} and period in _DAILY)
        raise _ExcludedError(Reason.TEMPORADA if daily else Reason.SEM_PRECO)
    return found, sale, rent


def _monthly_cost(element: Element | None, *, yearly_default: bool = False) -> Decimal | None:
    period = _period(element)
    amount = _price(element)
    if period in _YEARLY or (yearly_default and not period):
        return monthly_from_yearly(amount)
    return amount if period in _MONTHLY else None


def _iptu(details: Element | None) -> Decimal | None:
    explicit = _child(details, "Iptu")
    if explicit is not None:
        return _monthly_cost(explicit)
    return _monthly_cost(_child(details, "YearlyTax"), yearly_default=True)


def _code(listing: Element) -> str:
    raw = _text(_child(listing, "ListingID"))
    if raw is None:
        raise _ExcludedError(Reason.CAMPOS)
    code = raw.upper()
    if not CODE_PATTERN.match(code):
        raise _ExcludedError(Reason.CODIGO_INVALIDO)
    return code


def _title(listing: Element, kind: PropertyType | None, neighborhood: str | None) -> str:
    text = _text(_child(listing, "Title"))
    if text:
        return text
    if kind is not None and neighborhood:
        return f"{_TYPE_LABEL[kind]} - {neighborhood}"
    raise _ExcludedError(Reason.CAMPOS)


_TYPE_LABEL: Final = {
    PropertyType.CASA: "Casa", PropertyType.APARTAMENTO: "Apartamento",
    PropertyType.TERRENO: "Terreno", PropertyType.COMERCIAL: "Comercial",
}  # fmt: skip


def _neighborhood(listing: Element, code: str, report: VRSyncReport) -> str | None:
    text = _text(_child(_child(listing, "Location"), "Neighborhood"))
    if text and len(text) > MAX_NEIGHBORHOOD:
        report.avisos.append(f"{code}: bairro com mais de {MAX_NEIGHBORHOOD} letras ficou vazio")
        return None
    return text


def _features(details: Element | None) -> list[str]:
    return [t for f in _children(_child(details, "Features"), "Feature") if (t := _text(f))]


def _convert(listing: Element, report: VRSyncReport) -> PropertyData:
    code = _code(listing)
    details = _child(listing, "Details")
    modalities, sale, rent = _modalities(listing, details)
    kind = property_type(_text(_child(details, "PropertyType")))
    neighborhood = _neighborhood(listing, code, report)
    title, shortened = _short_title(_title(listing, kind, neighborhood))
    if shortened:
        report.avisos.append(f"{code}: título encurtado para {MAX_TITLE} letras")
    photos = _photos_link(listing)
    if photos is None:
        raise _ExcludedError(Reason.SEM_LINK_FOTOS)
    flags = amenities(_features(details))
    return PropertyData(
        code=code, title=title, neighborhood=neighborhood, photos_url=photos, max_guests=None,
        bedrooms=_count(_text(_child(details, "Bedrooms"))),
        suites=_count(_text(_child(details, "Suites"))),
        bathrooms=_count(_text(_child(details, "Bathrooms"))),
        parking_spots=_count(_text(_child(details, "Garage"))),
        has_pool=flags.get("has_pool"), accepts_pets=flags.get("accepts_pets"),
        allows_parties=flags.get("allows_parties"), ac_in_bedrooms=flags.get("ac_in_bedrooms"),
        has_wifi=flags.get("has_wifi"), has_barbecue=flags.get("has_barbecue"),
        beach_distance_m=None, public_notes=None, modalities=modalities, property_type=kind,
        sale_price_cents=to_cents(sale), monthly_rent_cents=to_cents(rent),
        condo_fee_cents=to_cents(_monthly_cost(_child(details, "PropertyAdministrationFee"))),
        iptu_cents=to_cents(_iptu(details)), furnished=flags.get("furnished"),
    )  # fmt: skip


def _modality_key(prop: PropertyData) -> str:
    sale, rent = prop.offers(Modality.VENDA), prop.offers(Modality.LOCACAO_ANUAL)
    return "venda_e_locacao_anual" if sale and rent else "venda" if sale else "locacao_anual"


def convert_feed(
    content: bytes,
    *,
    max_properties: int = IMPORTER_MAX_PROPERTIES_DEFAULT,
    max_bytes: int = IMPORTER_MAX_FEED_BYTES_DEFAULT,
) -> VRSyncConversion:
    """Feed → dados da planilha + relatório. Acima de `max_properties` imóveis válidos falha
    (nunca corta a lista em silêncio)."""
    report = VRSyncReport(source_sha256=hashlib.sha256(content).hexdigest())
    listings = _listings(parse_feed(content, max_bytes=max_bytes))
    if not listings:
        raise VRSyncError("o feed não tem nenhum imóvel (<Listing>)")
    accepted: dict[str, PropertyData] = {}
    for position, listing in enumerate(listings, start=1):
        report.total_listings_lidos += 1
        raw_code = _text(_child(listing, "ListingID"))
        try:
            prop = _convert(listing, report)
        except _ExcludedError as excluded:
            report.exclude(excluded.reason, raw_code, position)
            continue
        if prop.code in accepted:
            report.exclude(Reason.CODIGO_DUPLICADO, prop.code, position)
            continue
        accepted[prop.code] = prop
        report.por_modalidade[_modality_key(prop)] += 1
    report.total_validos = len(accepted)
    if len(accepted) > max_properties:
        raise VRSyncError(
            f"o feed tem {len(accepted)} imóveis válidos e o limite é {max_properties} "
            "(IMPORTER_MAX_PROPERTIES). Nada foi importado: peça ao operador para subir o limite."
        )
    data = WorkbookData(properties=list(accepted.values()))
    report.catalog_hash = data.catalog_hash()
    return VRSyncConversion(data, report)
