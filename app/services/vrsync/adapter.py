"""Extração streaming do feed VRSync (Fase N+2).

Lê o XML com `lxml.etree` em modo streaming (`iterparse`), um `<Listing>` por vez,
e libera cada elemento após o processamento — memória previsível mesmo em feeds grandes.
Antes de qualquer parsing:

- recusa DTD/entidade/referência externa nos bytes crus (anti-XXE);
- aplica o teto rígido ao conteúdo já descomprimido (proteção contra gzip bomb);
- trata nomes qualificados por namespace como equivalentes aos nomes locais, porque
  o padrão muda entre provedores (`<Listing>` x `<ns:Listing>`).

Os quirks da fonte são mapeados EXPLICITAMENTE — nunca se "conserta" dado por inferência:
- `ListPrice` é interpretado conforme `Type` (venda = preço cheio;
  locação anual = valor ANUAL → mensal derivado na camada de catálogo);
- IPTU pode vir mensal ou anual; quando anual, divide-se por 12 (half-up);
- banheiro inteiro opcional NÃO conta para sanitários.

Este módulo traduz XML para tipos Python; higienização D101 e hash S5 ficam em
`catalogo.py`. Endereço físico e CEP públicos **nunca** saem daqui.
"""

from __future__ import annotations

import codecs
import io
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Final

from lxml import etree

SOURCE_KIND_XML_FEED: Final = "xml_feed"
LISTING_TAG: Final = "Listing"
ROOT_TAG: Final = "ListingDataFeed"
MAX_LISTINGS: Final = 10_000
_MONTHS = Decimal(12)
_MAX_COMMA_SEPARATORS: Final = 1
_MAX_DOT_SEPARATORS: Final = 2
_CENTS_DIGITS: Final = 2

_DECODERS: Final = ("utf-8", "windows-1252")
_LATIN1: Final = {"iso-8859-1", "latin-1", "windows-1252"}
_DECLARATION = re.compile(rb"encoding=[\"']([^\"']+)[\"']")


class AdapterError(Exception):
    """Erro de leitura do feed; mensagem curta, sem conteúdo privado."""


def decode_feed(content: bytes) -> str:
    """Texto do feed: BOM → declaração de encoding → UTF-8 estrito → windows-1252."""
    if content.startswith(codecs.BOM_UTF8):
        return content[len(codecs.BOM_UTF8) :].decode("utf-8")
    if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return content.decode("utf-16")
    attempts = list(_DECODERS)
    if match := _DECLARATION.match(content[:200]):
        declared = match.group(1).decode("ascii", "replace").lower()
        attempts.insert(0, "windows-1252" if declared in _LATIN1 else declared)
    for encoding in dict.fromkeys(attempts):
        try:
            codecs.lookup(encoding)
            return content.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    raise AdapterError("não foi possível ler os acentos do feed (codificação desconhecida)")


def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1]


def scan_guards(content: bytes, *, max_bytes: int) -> None:
    """Guardas nos bytes crus antes de entregar ao parser (defesa em profundidade)."""
    if len(content) > max_bytes:
        raise AdapterError(f"o feed passa de {max_bytes // (1024 * 1024)} MB (descomprimido)")
    lowered = content.lower()
    if b"<!doctype" in lowered:
        raise AdapterError("o XML traz DTD; recusado por segurança")
    if b"<!entity" in lowered:
        raise AdapterError("o XML traz definições de entidade; recusado por segurança")


def parse_feed_stream(
    content: bytes, *, max_bytes: int
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Parseia streaming e devolve (itens, estatísticas lidos/ok/sem_ref)."""
    scan_guards(content, max_bytes=max_bytes)
    text = decode_feed(content)
    # A codificação declarada já foi consumida pelo decodificador normalizador e o texto segue
    # em UTF-8; remover a declaração evita que o lxml confie numa codificação que não descreve os
    # bytes.
    text = re.sub(r"(?is)^\s*<\?xml.*?\?>", "", text, count=1)
    data = text.encode("utf-8")
    itens: list[dict[str, Any]] = []
    stats = {"lidos": 0, "ok": 0, "sem_ref": 0}
    raiz_vista = False
    for evento, el in etree.iterparse(
        io.BytesIO(data),
        events=("start", "end"),
        huge_tree=False,
        no_network=True,
        resolve_entities=False,
    ):
        nome = _local(el.tag)
        if evento == "start":
            if not raiz_vista:
                raiz_vista = True
                if nome != ROOT_TAG:
                    raise AdapterError(f"não é um feed VRSync (a raiz é <{nome[:40]}>)")
            continue
        if nome != LISTING_TAG:
            continue
        stats["lidos"] += 1
        if stats["lidos"] > MAX_LISTINGS:
            raise AdapterError(f"o feed passa de {MAX_LISTINGS} anúncios")
        item = _item_from_element(el)
        el.clear()
        if item is None:
            stats["sem_ref"] += 1
            continue
        itens.append(item)
        stats["ok"] += 1
    return itens, stats


def _child_text(element: etree.Element | None, name: str) -> str | None:
    if element is None:
        return None
    for child in element:
        if _local(child.tag) == name and child.text:
            return " ".join(child.text.split())
    return None


def _text_or_none(text: str | None) -> str | None:
    return text.strip() if text and text.strip() else None


def _decimal(text: str | None) -> Decimal | None:
    """Valor monetário textual → Decimal; `None` se ausente, ambíguo, zero ou negativo."""
    if text is None:
        return None
    cleaned = re.sub(r"(?i)^\s*(?:r\$|us\$|€)\s*", "", text.strip()).replace(" ", "")
    if not re.fullmatch(r"[-0-9,.]+", cleaned):
        return None
    neg = cleaned.startswith("-")
    cleaned = cleaned.lstrip("-")
    if cleaned.count(",") > _MAX_COMMA_SEPARATORS or cleaned.count(".") > _MAX_DOT_SEPARATORS:
        return None
    if "," in cleaned and "." in cleaned:
        decimal_sep = "," if cleaned.rfind(",") > cleaned.rfind(".") else "."
        thousands = "." if decimal_sep == "," else ","
        whole, _, cents = cleaned.rpartition(decimal_sep)
        if len(cents) != _CENTS_DIGITS:
            return None
        normalized = whole.replace(thousands, "") + "." + cents
    elif "," in cleaned:
        normalized = cleaned.replace(",", ".")
    else:
        normalized = cleaned
    try:
        amount = Decimal(normalized)
    except InvalidOperation:
        return None
    valid = amount > 0 and not neg
    return amount if valid else None


def _int(text: str | None, *, minimum: int = 0, maximum: int = 999) -> int | None:
    if text is None:
        return None
    try:
        value = int(text.strip())
    except ValueError:
        return None
    if not (minimum <= value <= maximum):
        return None
    return value


def _clean_photo_url(text: str | None) -> str | None:
    if not text:
        return None
    url = text.strip()
    if not url.lower().startswith(("http://", "https://")):
        return None
    return url


def _iptu_mensal(element: etree.Element) -> Decimal | None:
    """IPTU do anúncio resolvido para MENSAL (mensal direto, senão anual ÷ 12 half-up)."""
    direto = _decimal(_child_text(element, "MonthlyIPTU"))
    if direto is not None:
        return direto.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    anual = _decimal(_child_text(element, "AnnualIPTU")) or _decimal(
        _child_text(element, "IPTUYearly")
    )
    if anual is None:
        return None
    return (anual / _MONTHS).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fallback_titulo(element: etree.Element, modalidade: str) -> str:
    rotulo = {
        "venda": "Imóvel para venda",
        "locacao_anual": "Imóvel para locação anual",
        "temporada": "Imóvel para temporada",
    }[modalidade]
    bairro = _text_or_none(_child_text(element, "Neighborhood"))
    return f"{rotulo} · {bairro}" if bairro else rotulo


def _item_from_element(element: etree.Element) -> dict[str, Any] | None:
    """Mapeia UM `<Listing>` para o dicionário interno (ou `None` se inutilizável)."""
    codigo = (_child_text(element, "ListingID") or "").strip()
    codigo = re.sub(r"\s+", "-", codigo).upper() if codigo else ""
    if not codigo or not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,19}", codigo):
        return None
    tipo_raw = (_child_text(element, "Type") or "").strip().lower()
    modalidade = {
        "sale": "venda",
        "rental": "locacao_anual",
        "seasonal rental": "temporada",
    }.get(tipo_raw)
    if modalidade is None:
        return None
    price = _decimal(_child_text(element, "ListPrice"))
    photo_url = _clean_photo_url(_child_text(element, "PhotoURL"))
    if photo_url is None:
        return None
    titulo = _child_text(element, "Title") or _fallback_titulo(element, modalidade)
    return {
        "ref": codigo,
        "code": codigo,
        "title": titulo,
        "neighborhood": _text_or_none(_child_text(element, "Neighborhood")),
        "zone": _text_or_none(_child_text(element, "Zone")),
        "address": None,
        "postal_code": None,
        "modalities": [modalidade],
        "property_type": _text_or_none(_child_text(element, "PropertyType")),
        "bedrooms": _int(_child_text(element, "Bedrooms")),
        "suites": _int(_child_text(element, "Suites")),
        "bathrooms": _int(_child_text(element, "Bathrooms")),
        "parking_spots": _int(_child_text(element, "ParkingSpaces")),
        "capacity": _int(_child_text(element, "MaxAccommodations")),
        "price_sale": price if modalidade == "venda" else None,
        "price_rent_yearly": price if modalidade == "locacao_anual" else None,
        "condo_fee": _decimal(_child_text(element, "CondoFee")),
        "iptu_monthly": _iptu_mensal(element),
        "photos_url": photo_url,
    }
