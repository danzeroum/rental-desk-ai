"""Estado da conversa (`conversation.state_json`, SPEC seção 6) e mescla da extração.

A mescla é feita pelo código, nunca pela IA (SPEC, seção 3, passo 6). Funções
puras: recebem um estado e devolvem outro, sem alterar o original.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain.catalog import PropertyType, SortOrder
from app.domain.extraction import Extraction
from app.domain.modality import LISTING_MODALITIES, Modality
from app.domain.pricing import InvalidStayError, Stay
from app.domain.search import Attribute

SEARCH_SLOTS: Final = ("check_in", "check_out", "guests")
"""Temporada. Venda e locação anual não pedem nada antes de buscar (D052)."""
MAX_PENDING_QUESTIONS: Final = 10
MAX_PRESENTED: Final = 6


class Slots(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    check_in: date | None = None
    check_out: date | None = None
    guests: int | None = Field(default=None, ge=1)
    budget_max_cents: int | None = Field(default=None, ge=0)
    neighborhood: str | None = None
    required: list[Attribute] = Field(default_factory=list)
    pets: bool | None = None
    modality: Modality | None = None
    """Resolvida pelo código (decisão): pedida pelo cliente ou a única da imobiliária."""
    modality_implicit: bool = False
    """Modalidade presumida pela busca parcial (D064), não dita: confirmá-la ou trocá-la não
    descarta os filtros (D079)."""
    property_type: PropertyType | None = None
    bedrooms_min: int | None = Field(default=None, ge=1)
    sort_order: SortOrder | None = None
    """"Mais barato/mais caro": a busca ordena só pelo preço (D055)."""
    parking_min: int | None = Field(default=None, ge=1)
    """ "Pelo menos 2 vagas" (D080): filtro pelo número de vagas do cadastro."""
    suites_min: int | None = Field(default=None, ge=1)
    """ "Que tenha suíte" (D080): filtro pelo número de suítes do cadastro."""


class ConversationState(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    slots: Slots = Field(default_factory=Slots)
    last_offered: list[str] = Field(default_factory=list, max_length=3)
    """Lista ativa: a busca vigente, nas posições 1..N ("o primeiro", "a segunda opção")."""
    presented_listings: list[str] = Field(default_factory=list, max_length=MAX_PRESENTED)
    """Janela de até 6 códigos das últimas 2 buscas (busca vigente primeiro), para retomar um
    imóvel citado pelo código depois de perguntas no meio da conversa (D056)."""
    active_listing_code: str | None = None
    """Imóvel em foco: o último citado (por posição ou código); "esse aí" aponta para ele."""
    pending_questions: list[str] = Field(default_factory=list, max_length=MAX_PENDING_QUESTIONS)
    clarification_attempts: int = Field(default=0, ge=0)
    language: str = "pt"
    slots_before_edit: Slots | None = None
    """Filtros antes da última edição pedida ("tira o bairro"): "volta como era antes" desfaz
    uma edição (D080)."""
    offered_slots: list[datetime] = Field(default_factory=list, max_length=5)
    """Agenda (D085): horários oferecidos na última resposta, na ordem numerada."""
    offered_property: str | None = None
    booking_id: str | None = None
    """Pré-agendamento ou visita desta conversa (para desmarcar)."""
    booking_start: datetime | None = None
    callback_requested: bool = False
    """Passagem num canal sem retorno pela conversa (chat do site, Telegram) pediu um WhatsApp ou
    telefone e ainda não veio (D083): o próximo número digitado vai para a passagem."""
    menu_presented: bool = False
    """True quando o cardápio numérico já foi mostrado na conversa (D064): aí dígitos são
    lidos como escolha de opção; fora disso, seguem a extração normal."""

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = self.model_dump(mode="json")
        return data


def load_state(raw: dict[str, Any] | None) -> ConversationState:
    """Estado salvo → objeto; ausente ou corrompido vira o estado inicial."""
    if not raw:
        return ConversationState()
    try:
        return ConversationState.model_validate(raw)
    except ValidationError:
        return ConversationState()


def _merge_required(current: list[Attribute], new: list[Attribute]) -> list[Attribute]:
    return list(dict.fromkeys([*current, *new]))


def merge_extraction(state: ConversationState, extraction: Extraction) -> ConversationState:
    """Aplica os campos informados; mantém os demais (perguntas de acompanhamento)."""
    update = extraction.slots_update
    slots = state.slots
    check_in = update.check_in or slots.check_in
    check_out = update.check_out or slots.check_out
    if check_in and check_out and check_out <= check_in:
        # Par impossível (entrada nova depois da saída antiga, ou saída nova antes da entrada):
        # a saída deixa de valer e volta a ser perguntada.
        check_out = None
    modality = update.modality or slots.modality
    implicit = slots.modality_implicit and update.modality is None
    if slots.modality and modality != slots.modality and not slots.modality_implicit:
        # D079: troca de modalidade é pedido novo ("até 800 mil" de venda não vale para
        # aluguel): os filtros da busca anterior saem; ficam só os ditos nesta mensagem.
        slots = slots.model_copy(update={
            "budget_max_cents": None, "neighborhood": None, "required": [], "pets": None,
            "property_type": None, "bedrooms_min": None, "sort_order": None,
        })  # fmt: skip
    required = _merge_required(slots.required, list(update.required))
    budget = (
        update.budget_max_brl * 100 if update.budget_max_brl is not None else slots.budget_max_cents
    )
    new_slots = slots.model_copy(
        update={
            "check_in": check_in,
            "check_out": check_out,
            "guests": update.guests or slots.guests,
            "budget_max_cents": budget,
            "neighborhood": update.neighborhood or slots.neighborhood,
            "required": required,
            "pets": True if Attribute.PET in required else slots.pets,
            "modality": modality,
            "modality_implicit": implicit,
            "property_type": update.property_type or slots.property_type,
            "bedrooms_min": update.bedrooms_min or slots.bedrooms_min,
            "sort_order": update.sort_order or slots.sort_order,
        }
    )
    return state.model_copy(update={"slots": new_slots})


def missing_for_search(state: ConversationState) -> list[str]:
    """Campos que faltam para buscar, na ordem em que serão perguntados.

    Sem modalidade resolvida, falta só ela (não se pede data a quem quer comprar).
    """
    modality = state.slots.modality
    if modality is None:
        return ["modality"]
    if modality in LISTING_MODALITIES:
        return []
    return [name for name in SEARCH_SLOTS if getattr(state.slots, name) is None]


# Filtros aproveitáveis além da modalidade (D064, opção C): basta um deles para valer uma
# busca parcial. Descrevem o imóvel procurado; atributos soltos e ordenação ficam no fluxo
# normal (perguntam a modalidade antes).
USEFUL_CRITERIA: Final = (
    "property_type", "neighborhood", "bedrooms_min", "budget_max_cents",
)  # fmt: skip


def useful_criteria(state: ConversationState) -> bool:
    """True se há pelo menos um filtro útil identificado além da modalidade."""
    return any(getattr(state.slots, name) for name in USEFUL_CRITERIA)


def with_modality(
    state: ConversationState, modality: Modality | None, *, implicit: bool = False
) -> ConversationState:
    slots = state.slots.model_copy(update={"modality": modality, "modality_implicit": implicit})
    return state.model_copy(update={"slots": slots})


def stay_from(state: ConversationState) -> Stay | None:
    if state.slots.check_in is None or state.slots.check_out is None:
        return None
    try:
        return Stay(state.slots.check_in, state.slots.check_out)
    except InvalidStayError:
        return None


def record_offer(state: ConversationState, codes: list[str]) -> ConversationState:
    """Nova busca: posições 1..N passam a ser os novos resultados; a janela guarda até 6 códigos
    (os novos primeiro). O imóvel em foco fica só se ainda estiver na janela."""
    offered = list(codes[:3])
    window = list(dict.fromkeys([*offered, *state.presented_listings]))[:MAX_PRESENTED]
    active = state.active_listing_code if state.active_listing_code in window else None
    return state.model_copy(
        update={
            "last_offered": offered,
            "presented_listings": window,
            "active_listing_code": active,
        }
    )


def cite_from_catalog(state: ConversationState, code: str) -> ConversationState:
    """Código do catálogo aprovado citado sem ter saído de uma busca ("visita no RITA1087",
    D060): entra na janela de recentes para a decisão resolver como qualquer código já
    apresentado. A lista vigente (posições 1..N) não muda."""
    window = list(dict.fromkeys([code, *state.presented_listings]))[:MAX_PRESENTED]
    known = [*state.last_offered, *window]
    active = state.active_listing_code if state.active_listing_code in known else None
    return state.model_copy(update={"presented_listings": window, "active_listing_code": active})


def resolve_reference(state: ConversationState, refers_to: str | None) -> str | None:
    """Posição ("2") → só na lista ativa (busca vigente). Código → na lista ativa ou na janela
    dos 6 recentes. Fora disso: `None` (quem chama responde sem mexer no estado)."""
    if refers_to is None:
        return None
    if refers_to.isdigit():
        index = int(refers_to) - 1
        return state.last_offered[index] if 0 <= index < len(state.last_offered) else None
    known = [*state.last_offered, *state.presented_listings]
    return refers_to if refers_to in known else None


def focus(state: ConversationState, refers_to: str | None) -> str | None:
    """Imóvel de que o cliente fala: o citado; sem citação, o que está em foco ("esse aí"); sem
    foco, a única opção oferecida."""
    if refers_to is not None:
        return resolve_reference(state, refers_to)
    if state.active_listing_code is not None:
        return state.active_listing_code
    return state.last_offered[0] if len(state.last_offered) == 1 else None


def with_focus(state: ConversationState, code: str | None) -> ConversationState:
    """Atualiza o imóvel em foco (nada muda sem código resolvido)."""
    if code is None or code == state.active_listing_code:
        return state
    return state.model_copy(update={"active_listing_code": code})
