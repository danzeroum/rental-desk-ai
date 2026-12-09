"""Edição dos filtros dita pelo cliente (D080). Puro, sem I/O.

"Pode ser outro bairro", "retira o filtro de bairro", "deixa sem piscina", "tira o teto", "volta
como era antes": o código aplica a edição no estado em vez de esperar a IA acertar (na bateria,
essas frases caíam no ralo de esclarecimento e passavam ao corretor). "Pelo menos 2 vagas" e "que
tenha suíte" viram filtros do cadastro (vagas, suítes), não "tem garagem".
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Final

from app.domain.search import Attribute
from app.domain.state import ConversationState

_NUMBERS: Final = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4}
_N: Final = r"(\d|um|uma|dois|duas|tres|quatro)"
_ANY_NEIGHBORHOOD: Final = re.compile(
    r"\b(?:outros?|qualquer|todos os|demais) bairros?\b"
    r"|\b(?:retir\w*|tir[ae]\w*|remov\w*|sem) (?:o )?(?:filtro (?:de|do) )?bairro\b"
    r"|\bpode ser (?:em )?outro (?:lugar|bairro)\b"
)
_ANY_TYPE: Final = re.compile(
    r"\b(?:qualquer|outro) tipo\b|\b(?:tanto faz|pode ser) (?:casa ou apartamento|apartamento ou"
    r" casa)\b|\b(?:retir\w*|tir[ae]\w*|remov\w*) (?:o )?(?:filtro (?:de|do) )?tipo\b"
)
_NO_BUDGET: Final = re.compile(
    r"\b(?:sem|tir[ae]\w*|retir\w*|remov\w*|menos) (?:o |a )?(?:teto|limite de (?:valor|preco)|"
    r"orcamento|faixa de (?:valor|preco))\b"
)
_UNDO: Final = re.compile(r"\bvolt\w* (?:tudo )?(?:como (?:era|estava)|ao que era)|\bdesfaz")
_DROP_REQUIRED: Final = re.compile(
    r"\b(?:sem|tir[ae]\w*|retir\w*|remov\w*|deixa sem|nao precisa(?: de| ter)?) (?:a |o )?"
    r"(piscina|churrasqueira|wi-?fi|internet|ar[- ]condicionado|garagem|pet|mobilia)"
)
_REQUIRED_WORDS: Final = {
    "piscina": Attribute.PISCINA, "churrasqueira": Attribute.CHURRASQUEIRA,
    "wifi": Attribute.WIFI, "wi-fi": Attribute.WIFI, "internet": Attribute.WIFI,
    "ar-condicionado": Attribute.AR_QUARTOS, "ar condicionado": Attribute.AR_QUARTOS,
    "garagem": Attribute.GARAGEM, "pet": Attribute.PET, "mobilia": Attribute.MOBILIADO,
}  # fmt: skip
_PARKING: Final = re.compile(rf"\b(?:pelo menos|no minimo|minimo de|ao menos|mais de) {_N} vagas?")
_SUITES: Final = re.compile(
    rf"\b{_N} suites\b|\b(?:com|que tenha|tenha|ter|tem) (?:uma |1 )?suite\b"
)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _NUMBERS[word]


@dataclass(frozen=True)
class FilterEdit:
    clear_neighborhood: bool = False
    clear_type: bool = False
    clear_budget: bool = False
    remove_required: frozenset[Attribute] = field(default_factory=frozenset)
    undo: bool = False
    parking_min: int | None = None
    suites_min: int | None = None

    @property
    def removes(self) -> bool:
        """Edição que tira filtro (e não acrescenta informação nova à busca)."""
        return (self.clear_neighborhood or self.clear_type or self.clear_budget
                or bool(self.remove_required) or self.undo)  # fmt: skip

    @property
    def any(self) -> bool:
        return self.removes or self.parking_min is not None or self.suites_min is not None


def filter_edit(text: str) -> FilterEdit:
    folded = _fold(text)
    removed = frozenset(_REQUIRED_WORDS[m] for m in _DROP_REQUIRED.findall(folded)
                        if m in _REQUIRED_WORDS)  # fmt: skip
    parking = _PARKING.search(folded)
    suites = _SUITES.search(folded)
    return FilterEdit(
        clear_neighborhood=_ANY_NEIGHBORHOOD.search(folded) is not None,
        clear_type=_ANY_TYPE.search(folded) is not None,
        clear_budget=_NO_BUDGET.search(folded) is not None,
        remove_required=removed,
        undo=_UNDO.search(folded) is not None,
        parking_min=_number(parking.group(1)) if parking else None,
        suites_min=(_number(suites.group(1)) if suites and suites.group(1) else 1)
        if suites
        else None,
    )


def apply_edit(state: ConversationState, edit: FilterEdit) -> ConversationState:
    """Aplica a edição: desfazer volta aos filtros de antes da última edição; as remoções da
    mesma frase ("volta como era antes, menos o teto") valem por cima. Guarda os filtros de
    antes para o próximo "volta como era"."""
    if not edit.any:
        return state
    before = state.slots
    slots = state.slots_before_edit if edit.undo and state.slots_before_edit else before
    changes: dict[str, object] = {}
    if edit.clear_neighborhood:
        changes["neighborhood"] = None
    if edit.clear_type:
        changes["property_type"] = None
    if edit.clear_budget:
        changes["budget_max_cents"] = None
    if edit.remove_required:
        changes["required"] = [a for a in slots.required if a not in edit.remove_required]
        if "pet" in {str(a) for a in edit.remove_required}:
            changes["pets"] = None
    if edit.parking_min is not None:
        changes["parking_min"] = edit.parking_min
    if edit.suites_min is not None:
        changes["suites_min"] = edit.suites_min
    edited = slots.model_copy(update=changes)
    remember = before if edit.removes else state.slots_before_edit
    return state.model_copy(update={"slots": edited, "slots_before_edit": remember,
                                    "clarification_attempts": 0})  # fmt: skip


_UNFILTERABLE: Final = (
    (("escola", "colegio", "creche"), "perto de escola"),
    (("mercado", "supermercado", "padaria"), "perto de mercado"),
    (("terreo",), "térreo"),
    (("elevador",), "elevador"),
    (("vista mar", "vista para o mar", "vista pro mar", "frente mar", "pe na areia"),
     "vista para o mar"),
    (("cadeira de rodas", "acessivel", "acessibilidade", "rampa", "adaptad"), "acessibilidade"),
    (("andar baixo", "andar alto", "primeiro andar"), "andar"),
    (("silencioso", "sossego", "tranquilo", "barulho"), "sossego da vizinhança"),
)  # fmt: skip


def unfilterable_in_text(text: str) -> list[str]:
    """Pedidos que o cadastro não permite filtrar (D080): a resposta diz que não filtrou por
    isso, em vez de mostrar a mesma lista como se tivesse filtrado (R8)."""
    folded = _fold(text)
    return [label for cues, label in _UNFILTERABLE if any(c in folded for c in cues)]
