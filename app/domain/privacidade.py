"""Saneamento público do imóvel (D101): a função ÚNICA que toda superfície visível ao
visitante consome.

Regras puras e determinísticas — sem I/O, sem templates. Página da ficha (`sharing`),
cards e respostas do assistente (`render`) e qualquer outra saída pública usam AS MESMAS
funções daqui; nunca duplicar a regex.

O que é privado (nunca sai para o visitante):
- rua/número (`address`) e CEP (`postal_code`);
- logradouro/parcelamento (passeio, alameda, praça, módulo, quadra…);
- códigos internos alfanuméricos mistos (IVV14L, AP00059…).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

from app.domain.catalog import TYPE_LABELS, PropertyData

_PRIVATE_SHAPE_RE: Final = re.compile(
    r"(?i)\b(passeio|alameda|estrada|rodovia|travessa|servid[ãa]o|pra[çc]a|largo|"
    r"boulevard|caminho|quadra|qd\.?|lote|lt\.?|loteamento|m[óo]dulo)\b"
)
_CODE_TOKEN_MIN_LEN: Final = 4
# Frase privada completa (logradouro + descritores colados, ex.: "Alameda das
# Conchas", "Rua Largo do Maracai", "Módulo 06"). Mesmo vocabulário de
# `has_private_shape`, acrescido dos sinônimos genéricos usuais nas bases-fonte.
_PRIVATE_PHRASE_RE: Final = re.compile(
    r"(?i)\b(passeio|alameda|estrada|rodovia|travessa|servid[ãa]o|pra[çc]a|largo|"
    r"boulevard|caminho|quadra|qd\.?|lote|lt\.?|loteamento|m[óo]dulo|rua|avenida|av\.)"
    r"[^,;/|]*"
)


def limpar_frases_privadas(texto: str | None) -> str | None:
    """Saneia contaminação estrutural de um campo geográfico (bairro/endereço).

    Remove frases com forma privada (logradouro, módulo, lote…) junto com os
    descritores colados e normaliza os separadores; é a variante de higienização da
    D101 para dados sujos de planilha. O vocabulário vem da mesma regra de
    `has_private_shape` (+ sinônimos genéricos de logradouro), sem duplicar listas.
    """
    if not texto:
        return texto
    base = _PRIVATE_PHRASE_RE.sub("", texto)
    base = re.sub(r"\s+", " ", base.replace("/", ",").replace("|", ",")).strip()
    guardados: list[str] = []
    for seg in re.split(r"[,;,]+", base):
        trecho = seg.strip().strip("-").strip()
        if trecho:
            guardados.append(trecho)
    return ", ".join(guardados) or None


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def mixed_code_tokens(text: str | None) -> list[str]:
    """Tokens alfanuméricos mistos (códigos internos tipo IVV14L ou AP00059), em minúsculas."""
    return [
        tok.lower()
        for tok in re.findall(r"[A-Za-z0-9]+", text or "")
        if len(tok) >= _CODE_TOKEN_MIN_LEN
        and any(c.isdigit() for c in tok)
        and any(c.isalpha() for c in tok)
    ]


def has_private_shape(text: str | None) -> bool:
    """Formato com cheiro de logradouro/parcelamento ou código interno (IVV14L, AP00059…)."""
    if not text:
        return False
    if _PRIVATE_SHAPE_RE.search(text):
        return True
    return bool(mixed_code_tokens(text))


def private_terms(prop: PropertyData) -> list[str]:
    """Pedaços do endereço privado (D101) que não podem aparecer em texto público."""
    terms = []
    if prop.address and prop.address.strip():
        terms.append(fold(prop.address))
        street = re.split(r"[,\d]", prop.address, maxsplit=1)[0].strip()
        if len(street) >= 6:  # noqa: PLR2004 - "Rua A" sozinho não identifica nada
            terms.append(fold(street))
    if prop.postal_code:
        digits = re.sub(r"\D", "", prop.postal_code)
        terms.extend([prop.postal_code, digits, f"{digits[:5]}-{digits[5:]}"])
    terms.extend(mixed_code_tokens(prop.address))
    return [t for t in terms if t]


def leaks_private(text: str, prop: PropertyData) -> bool:
    """O texto repete rua/número ou CEP do cadastro? (trava D101 dos textos ao cliente)."""
    folded, digits = fold(text), re.sub(r"\D", "", text)
    for term in private_terms(prop):
        if term.isdigit() and term in digits:
            return True
        if not term.isdigit() and fold(term) in folded:
            return True
    return False


def type_label(prop: PropertyData) -> str:
    return TYPE_LABELS[prop.property_type] if prop.property_type else "Imóvel"


def public_title(prop: PropertyData) -> str:
    """O título aprovado; se ele repetir endereço/código privado, vira "Casa · Bairro" (D101)."""
    if not leaks_private(prop.title, prop) and not has_private_shape(prop.title):
        return prop.title
    parts = [type_label(prop)]
    hood = public_bairro(prop)
    if hood:
        parts.append(hood)
    return " · ".join(parts)


def public_bairro(prop: PropertyData) -> str | None:
    """Bairro pronto para exibição pública: some quando tiver forma privada (D101)."""
    hood = (prop.neighborhood or "").strip()
    if not hood or leaks_private(hood, prop) or has_private_shape(hood):
        return None
    return hood
