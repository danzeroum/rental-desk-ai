"""Esquema da saída do LLM na extração (SPEC, seção 6, "Esquema da extração").

Validação estrita (RF03): qualquer JSON fora do esquema é recusado e nunca chega
à decisão. Valores impossíveis (data inexistente, hóspedes ≤ 0) também são
recusados aqui, campo a campo, sem derrubar o resto da extração.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from enum import StrEnum
from typing import Annotated, Any, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.domain.catalog import PropertyType, SortOrder
from app.domain.modality import UNDEFINED, Modality
from app.domain.search import Attribute

SCHEMA_VERSION: Final = 1
MAX_GUESTS: Final = 100
MAX_BUDGET_BRL: Final = 100_000_000
"""Venda: até R$ 100 milhões; temporada e locação seguem bem abaixo."""
MAX_BEDROOMS: Final = 50
MODALITY_VALUES: Final = (*(m.value for m in Modality), UNDEFINED)
_ORDINAL: Final = re.compile(r"^[1-3]$")
_CODE: Final = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,19}$")


class IntentKind(StrEnum):
    SEARCH = "search"
    ASK_ATTRIBUTE = "ask_attribute"
    CHOOSE = "choose"
    VISIT = "visit"  # quer agendar visita ao imóvel
    PROPOSAL = "proposal"  # proposta, permuta, financiamento
    GUARANTEE = "guarantee"  # caução, fiador, seguro-fiança: depende da modalidade (D053)
    COMMERCIAL = "commercial_inquiry"  # anunciar, administrar, investir (quente: corretor, D056)
    INFO = "info"  # horário, endereço, região (frio: resposta curta, D056)
    NEGOTIATE = "negotiate"
    COMPLAINT = "complaint"
    PAYMENT = "payment"
    CANCEL = "cancel"
    HUMAN = "human"
    SMALLTALK = "smalltalk"
    OUT_OF_SCOPE = "out_of_scope"
    OTHER_LANGUAGE = "other_language"


class SlotsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    check_in: date | None = None
    check_out: date | None = None
    guests: Annotated[int, Field(ge=1, le=MAX_GUESTS)] | None = None
    budget_max_brl: Annotated[int, Field(ge=1, le=MAX_BUDGET_BRL)] | None = None
    neighborhood: Annotated[str, Field(max_length=120)] | None = None
    required: list[Attribute] = Field(default_factory=list, max_length=len(Attribute))
    modality: Modality | None = None
    """`indefinido` (ou ausente) vira `None`: quem resolve é a decisão, pelo tenant."""
    property_type: PropertyType | None = None
    bedrooms_min: Annotated[int, Field(ge=1, le=MAX_BEDROOMS)] | None = None
    sort_order: SortOrder | None = None
    """Mais barato (`price_asc`) ou mais caro (`price_desc`) primeiro (D055)."""

    @field_validator("modality", mode="before")
    @classmethod
    def _known_modality(cls, value: Any) -> Any:
        """ "indefinido" ou valor fora da lista vira "não informado", sem anular o resto."""
        return value if value in {m.value for m in Modality} else None

    @field_validator("sort_order", mode="before")
    @classmethod
    def _known_sort(cls, value: Any) -> Any:
        return value if value in {s.value for s in SortOrder} else None

    @field_validator("property_type", mode="before")
    @classmethod
    def _known_type(cls, value: Any) -> Any:
        return value if value in {t.value for t in PropertyType} else None

    @field_validator(
        "check_in", "check_out", "guests", "budget_max_brl", "bedrooms_min", mode="wrap"
    )
    @classmethod
    def _drop_impossible(cls, value: Any, handler: Any) -> Any:
        """Um campo impossível vira "não informado" (e depois pergunta), sem anular o resto."""
        try:
            return handler(value)
        except ValidationError:
            return None

    @field_validator("required", mode="before")
    @classmethod
    def _known_attributes_only(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return value
        known = {a.value for a in Attribute}
        return [item for item in value if isinstance(item, str) and item in known]


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    intent: IntentKind
    slots_update: SlotsUpdate = Field(default_factory=SlotsUpdate)
    refers_to: Annotated[str, Field(max_length=20)] | None = None
    """Código da casa (ex.: CASA12) ou ordinal "1"-"3" entre as últimas oferecidas."""
    attribute_asked: Annotated[str, Field(max_length=60)] | None = None

    @field_validator("refers_to")
    @classmethod
    def _code_or_ordinal(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip().upper()
        return text if _ORDINAL.match(text) or _CODE.match(text) else None


def parse_extraction(raw: str | bytes | dict[str, Any]) -> Extraction | None:
    """Valida a saída do LLM; `None` se não for um JSON dentro do esquema (RF03)."""
    try:
        if isinstance(raw, dict):
            return Extraction.model_validate(raw)
        return Extraction.model_validate_json(raw)
    except ValidationError:
        return None


# --- Exigências só com base no texto do cliente (D054) -------------------------------------

ATTRIBUTE_CUES: Final[dict[Attribute, tuple[str, ...]]] = {
    Attribute.PISCINA: ("piscina",),
    Attribute.PET: ("pet", "cachorr", "cao", "caes", "cadela", "gato", "animal", "animais",
                    "bicho"),
    Attribute.AR_QUARTOS: ("ar condicionado", "ar-condicionado", "ar nos quartos", "climatizad",
                           "split"),
    Attribute.WIFI: ("wifi", "wi-fi", "internet"),
    Attribute.CHURRASQUEIRA: ("churrasq",),
    Attribute.FESTA: ("festa", "evento", "aniversario", "comemora"),
    Attribute.MOBILIADO: ("mobiliad", "mobilia", "moveis"),
    Attribute.GARAGEM: ("garagem", "vaga", "estacionamento"),
}  # fmt: skip
"""Palavras que precisam aparecer no texto para a exigência valer."""


def _fold_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def ground_required(extraction: Extraction, text: str) -> tuple[Extraction, list[Attribute]]:
    """Tira de `required` o que o cliente não citou nesta mensagem (o modelo pequeno às vezes
    copia itens do esquema). Devolve a extração e o que foi descartado."""
    folded = _fold_text(text)
    wanted = extraction.slots_update.required
    kept = [a for a in wanted if any(cue in folded for cue in ATTRIBUTE_CUES[a])]
    dropped = [a for a in wanted if a not in kept]
    if not dropped:
        return extraction, []
    update = extraction.slots_update.model_copy(update={"required": kept})
    return extraction.model_copy(update={"slots_update": update}), dropped


# --- "Mais barato" / "mais caro" só com base no texto do cliente (D055) ----------------------

_CHEAP_CUES: Final = (
    "mais barat",
    "menor valor",
    "menor preco",
    "mais em conta",
    "mais economic",
    "menor aluguel",
    "valor mais baixo",
    "preco mais baixo",
)
_EXPENSIVE_CUES: Final = (
    "mais car",
    "maior valor",
    "maior preco",
    "mais luxuos",
    "valor mais alto",
    "preco mais alto",
)
_PRICE_WORDS: Final = ("barat", "car", "valor", "preco", "conta", "economic", "luxo")


def sort_from_text(text: str) -> SortOrder | None:
    folded = _fold_text(text)
    if any(cue in folded for cue in _CHEAP_CUES):
        return SortOrder.PRICE_ASC
    if any(cue in folded for cue in _EXPENSIVE_CUES):
        return SortOrder.PRICE_DESC
    return None


def ground_sort(extraction: Extraction, text: str) -> Extraction:
    """A ordem por preço vem das palavras do cliente ("mais barato", "menor valor"); a da IA só
    vale se a mensagem fala de preço (o modelo pequeno inventa campos)."""
    cue = sort_from_text(text)
    suggested = extraction.slots_update.sort_order
    if cue is None and suggested is not None and any(w in _fold_text(text) for w in _PRICE_WORDS):
        cue = suggested
    if cue == suggested:
        return extraction
    update = extraction.slots_update.model_copy(update={"sort_order": cue})
    return extraction.model_copy(update={"slots_update": update})
