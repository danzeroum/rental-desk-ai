"""Decisão do próximo passo (SPEC, seção 3, passo 7). Puro, sem I/O.

perguntar o que falta | buscar | responder atributo | passar para humano.
A IA só fornece a extração; quem decide é este código.

Modalidades (D052), pelas modalidades ativas da imobiliária (`enabled`):
- uma só: vale ela quando o cliente não disser outra;
- o cliente pede uma que a imobiliária não atende: resposta fixa com as que ela atende;
- várias e o cliente não disse: pergunta só a modalidade (nada de datas ou hóspedes);
- temporada pede entrada, saída e hóspedes; venda e locação anual buscam na hora.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Final

from app.domain.extraction import Extraction, IntentKind, SlotsUpdate
from app.domain.modality import DEFAULT_MODALITIES, LISTING_MODALITIES, Modality
from app.domain.state import (
    ConversationState,
    focus,
    merge_extraction,
    missing_for_search,
    resolve_reference,
    useful_criteria,
    with_focus,
    with_modality,
)

MAX_CLARIFICATION_ATTEMPTS: Final = 2
LISTING_CRITERIA: Final = "listing_criteria"
"""Pergunta aberta (tipo, bairro, quartos, valor) para venda e locação anual."""


class Action(StrEnum):
    START_COMMAND = "start_command"  # /start sem LLM, registrado para rastreabilidade (C05)
    ASK = "ask"
    SEARCH = "search"
    ANSWER_ATTRIBUTE = "answer_attribute"
    ASK_REFERENCE = "ask_reference"
    ACKNOWLEDGE = "acknowledge"  # cumprimento/agradecimento com o pedido já completo
    HANDOFF = "handoff"
    UNSUPPORTED_MODALITY = "unsupported_modality"  # pediu o que a imobiliária não faz
    ANSWER_RULE = "answer_rule"  # regra aprovada da imobiliária (aba Regras), ex.: caução
    OUT_OF_SCOPE = "out_of_scope"  # assunto que não é imóvel: resposta fixa, sem corretor (D055)
    ANSWER_INFO = "answer_info"  # horário, endereço, região: regra ou resposta curta (D056)
    UNKNOWN_REFERENCE = "unknown_reference"  # posição/código fora da conversa (D056)
    OUT_OF_REGION = "out_of_region"  # cidade fora da região atendida: recusa sem corretor (D079)


class HandoffReason(StrEnum):
    NEGOTIATE = "negotiate"
    COMPLAINT = "complaint"
    PAYMENT = "payment"
    CANCEL = "cancel"
    HUMAN = "human"
    CHOOSE = "choose"
    VISIT = "visit"
    PROPOSAL = "proposal"
    GUARANTEE = "guarantee"
    COMMERCIAL = "commercial_inquiry"
    OUT_OF_SCOPE = "out_of_scope"
    OTHER_LANGUAGE = "other_language"
    CLARIFICATION = "clarification_attempts"
    LLM_UNAVAILABLE = "llm_unavailable"


# SPEC, seção 7, item 6.
HANDOFF_INTENTS: Final = {
    IntentKind.NEGOTIATE: HandoffReason.NEGOTIATE,
    IntentKind.COMPLAINT: HandoffReason.COMPLAINT,
    IntentKind.PAYMENT: HandoffReason.PAYMENT,
    IntentKind.CANCEL: HandoffReason.CANCEL,
    IntentKind.HUMAN: HandoffReason.HUMAN,
    IntentKind.CHOOSE: HandoffReason.CHOOSE,
    IntentKind.VISIT: HandoffReason.VISIT,
    IntentKind.PROPOSAL: HandoffReason.PROPOSAL,
    IntentKind.OTHER_LANGUAGE: HandoffReason.OTHER_LANGUAGE,
}


@dataclass(frozen=True)
class Decision:
    action: Action
    state: ConversationState
    reason: HandoffReason | None = None
    missing: tuple[str, ...] = ()
    property_code: str | None = None
    attribute: str | None = None
    past_dates: bool = False
    requested_modality: Modality | None = None
    """UNSUPPORTED_MODALITY: o que o cliente pediu (a resposta lista as que a imobiliária faz)."""
    search_partial: bool = False
    """Busca com filtros parciais (D064, opção C): a modalidade veio implícita, faltou pedir."""


def _with_attempts(state: ConversationState, attempts: int) -> ConversationState:
    return state.model_copy(update={"clarification_attempts": attempts})


def _failed_clarification(state: ConversationState, missing: tuple[str, ...]) -> Decision:
    attempts = state.clarification_attempts + 1
    updated = _with_attempts(state, attempts)
    if attempts >= MAX_CLARIFICATION_ATTEMPTS:
        return Decision(Action.HANDOFF, updated, reason=HandoffReason.CLARIFICATION)
    return Decision(Action.ASK, updated, missing=missing)


def _drop_past_dates(state: ConversationState, today: date) -> tuple[ConversationState, bool]:
    check_in = state.slots.check_in
    if check_in is None or check_in >= today:
        return state, False
    slots = state.slots.model_copy(update={"check_in": None, "check_out": None})
    return state.model_copy(update={"slots": slots}), True


def _decide_attribute(extraction: Extraction, merged: ConversationState) -> Decision:
    code = focus(merged, extraction.refers_to)
    if code is not None:
        return Decision(
            Action.ANSWER_ATTRIBUTE,
            _with_attempts(with_focus(merged, code), 0),
            property_code=code,
            attribute=extraction.attribute_asked,
        )
    failed = _failed_clarification(merged, ())
    if failed.action is Action.HANDOFF:
        return failed
    return Decision(Action.ASK_REFERENCE, failed.state, attribute=extraction.attribute_asked)


def _has_criteria(state: ConversationState) -> bool:
    slots = state.slots
    if slots.modality not in LISTING_MODALITIES:
        return True
    return any((slots.property_type, slots.neighborhood, slots.bedrooms_min,
                slots.budget_max_cents, slots.required, slots.sort_order))  # fmt: skip


def _presumed_season(
    merged: ConversationState, missing: tuple[str, ...], enabled: Sequence[Modality]
) -> Decision | None:
    """Datas ou grupo no pedido são de temporada (D080): presume e segue, perguntando o resto,
    em vez de perguntar a modalidade a quem já disse "para o Carnaval, para 4 pessoas"."""
    slots = merged.slots
    if missing != ("modality",) or Modality.TEMPORADA not in enabled:
        return None
    if not (slots.check_in or slots.check_out or slots.guests):
        return None
    presumed = with_modality(merged, Modality.TEMPORADA, implicit=True)
    still = tuple(missing_for_search(presumed))
    if still:
        return Decision(Action.ASK, _with_attempts(presumed, 0), missing=still)
    return Decision(Action.SEARCH, _with_attempts(presumed, 0))


def _partial_listing(
    merged: ConversationState, missing: tuple[str, ...], enabled: Sequence[Modality]
) -> Decision | None:
    """D064 (opção C): há filtro útil (bairro, tipo, quartos, valor…), então vale consultar o
    catálogo já; a modalidade fica implícita e a resposta oferece refinar. D080: só entre venda
    e locação; com temporada (que precisa de datas) pergunta a modalidade, em vez de presumir
    temporada e passar ao corretor por falta de datas (S12)."""
    listing_only = [m for m in enabled if m in LISTING_MODALITIES]
    if missing != ("modality",) or not useful_criteria(merged):
        return None
    if len(listing_only) != len(enabled):
        return None
    partial = with_modality(merged, listing_only[0], implicit=True)
    return Decision(Action.SEARCH, _with_attempts(partial, 0), search_partial=True)


def _decide_search(
    extraction: Extraction,
    merged: ConversationState,
    previous: ConversationState,
    enabled: Sequence[Modality],
) -> Decision:
    missing = tuple(missing_for_search(merged))
    implicit = _presumed_season(merged, missing, enabled) or _partial_listing(
        merged, missing, enabled
    )
    if implicit is not None:
        return implicit
    if not missing and extraction.intent is IntentKind.SMALLTALK and merged.last_offered:
        return Decision(Action.ACKNOWLEDGE, _with_attempts(merged, 0))
    if not missing and not merged.last_offered and not _has_criteria(merged):
        # "Oi" ou "quero comprar" numa imobiliária de venda: pergunta o que procura em vez de
        # listar qualquer um (D058).
        return Decision(Action.ASK, _with_attempts(merged, 0), missing=(LISTING_CRITERIA,))
    if not missing:
        return Decision(Action.SEARCH, _with_attempts(merged, 0))
    progressed = merged.slots != previous.slots
    if extraction.intent is IntentKind.SMALLTALK or progressed:
        return Decision(Action.ASK, _with_attempts(merged, 0), missing=missing)
    return _failed_clarification(merged, missing)


def _default_modality(state: ConversationState, enabled: Sequence[Modality]) -> ConversationState:
    """Imobiliária de uma modalidade só: vale ela enquanto o cliente não pedir outra."""
    if state.slots.modality is None and len(enabled) == 1:
        return with_modality(state, enabled[0])
    return state


def decide(
    extraction: Extraction | None,
    previous: ConversationState,
    *,
    today: date,
    enabled: Sequence[Modality] = DEFAULT_MODALITIES,
) -> Decision:
    """`extraction=None`: a saída do LLM não passou no esquema (RF03)."""
    previous = _default_modality(previous, enabled)
    if extraction is None:
        return _failed_clarification(previous, tuple(missing_for_search(previous)))
    lateral = _decide_lateral(extraction, previous)
    if lateral is not None:
        return lateral
    merged = merge_extraction(previous, extraction)
    if _reference_not_found(extraction, merged):
        # "Quero visitar a quarta opção" com três na tela: não mexe em nada e diz que não achou.
        return Decision(Action.UNKNOWN_REFERENCE, previous)
    handoff = _decide_handoff(extraction, merged, enabled)
    if handoff is not None:
        return handoff
    requested = merged.slots.modality
    if requested is not None and requested not in enabled:  # fmt: skip  # fmt: skip
        # Volta à modalidade anterior (ou nenhuma): o próximo pedido decide de novo.
        restored = _default_modality(with_modality(merged, previous.slots.modality), enabled)
        return Decision(
            Action.UNSUPPORTED_MODALITY, _with_attempts(restored, 0), requested_modality=requested
        )
    return _decide_request(extraction, _default_modality(merged, enabled), previous, today, enabled)


def _decide_handoff(
    extraction: Extraction, merged: ConversationState, enabled: Sequence[Modality]
) -> Decision | None:
    """Garantia (depende da modalidade) e gatilhos de passagem, com o imóvel em foco."""
    if extraction.intent is IntentKind.GUARANTEE:
        return _decide_guarantee(extraction, merged, enabled)
    reason = HANDOFF_INTENTS.get(extraction.intent)
    if reason is None:
        return None
    code = focus(merged, extraction.refers_to)
    return Decision(Action.HANDOFF, with_focus(merged, code), reason=reason, property_code=code)


PROPERTY_INTENTS: Final = frozenset({
    IntentKind.CHOOSE, IntentKind.VISIT, IntentKind.PROPOSAL, IntentKind.ASK_ATTRIBUTE,
    IntentKind.GUARANTEE,
})  # fmt: skip
"""Intenções sobre um imóvel: a referência citada precisa existir na conversa."""
INFO_TOPIC: Final = "informação"


def _reference_not_found(extraction: Extraction, state: ConversationState) -> bool:
    """Imóvel citado que não está na conversa. Na busca, só código citado sem pedido novo
    ("quero ver o ZZ12 de novo"); posição numa busca nova é a lista que vem."""
    refers_to = extraction.refers_to
    if refers_to is None or resolve_reference(state, refers_to) is not None:
        return False
    if extraction.intent is IntentKind.SEARCH:
        return not refers_to.isdigit() and _revisiting(extraction, state)
    return extraction.intent in PROPERTY_INTENTS


def _revisiting(extraction: Extraction, state: ConversationState) -> bool:
    """Busca que só cita um imóvel, depois de já ter havido oferta: "o ZZ12 de novo". Com pedido
    novo (datas, tipo, bairro), a busca segue e o código citado não decide nada."""
    offered = bool(state.last_offered or state.presented_listings)
    return offered and extraction.slots_update == SlotsUpdate()


def _decide_lateral(extraction: Extraction, previous: ConversationState) -> Decision | None:
    """Perguntas laterais não mexem no pedido, na lista apresentada nem no imóvel em foco (D056):
    - fora do escopo imobiliário: resposta fixa, sem corretor;
    - comercial quente (anunciar, administrar, investir): corretor, com o imóvel em foco se houver;
    - institucional fria (horário, endereço, região): resposta curta, sem corretor."""
    match extraction.intent:
        case IntentKind.OUT_OF_SCOPE:
            return Decision(Action.OUT_OF_SCOPE, previous)
        case IntentKind.COMMERCIAL:
            code = focus(previous, extraction.refers_to)
            return Decision(
                Action.HANDOFF, with_focus(previous, code), reason=HandoffReason.COMMERCIAL,
                property_code=code,
            )  # fmt: skip
        case IntentKind.INFO:
            topic = extraction.attribute_asked or INFO_TOPIC
            return Decision(Action.ANSWER_INFO, previous, attribute=topic)
    return None


GUARANTEE_TOPIC: Final = "caução"
PET_TOPIC: Final = "pet"


def _mentions_pet_policy(attribute: str | None) -> bool:
    """Pergunta de política de pet (sem casa em foco): respondida pela aba Regras, nunca por IA."""
    if not attribute:
        return False
    folded = attribute.lower()
    return any(w in folded for w in ("pet", "animal", "animais", "cachorro", "gato", "bicho"))


def _decide_guarantee(
    extraction: Extraction, merged: ConversationState, enabled: Sequence[Modality]
) -> Decision:
    """Caução, fiador, seguro-fiança: na locação anual é negociação de contrato (corretor); na
    temporada é regra da casa, respondida com a aba Regras, sem passagem (D053)."""
    state = _default_modality(merged, enabled)
    modality = state.slots.modality
    if modality is Modality.LOCACAO_ANUAL or Modality.TEMPORADA not in enabled:
        code = focus(state, extraction.refers_to)
        return Decision(
            Action.HANDOFF, with_focus(state, code), reason=HandoffReason.GUARANTEE,
            property_code=code,
        )  # fmt: skip
    return Decision(Action.ANSWER_RULE, _with_attempts(state, 0), attribute=GUARANTEE_TOPIC)


def _decide_request(
    extraction: Extraction,
    merged: ConversationState,
    previous: ConversationState,
    today: date,
    enabled: Sequence[Modality],
) -> Decision:
    """Modalidade já resolvida (ou a perguntar): datas, atributo ou busca."""
    if merged.slots.modality is Modality.TEMPORADA:
        merged, past = _drop_past_dates(merged, today)
        if past:
            return Decision(
                Action.ASK, merged, missing=tuple(missing_for_search(merged)), past_dates=True
            )
    if extraction.intent is IntentKind.ASK_ATTRIBUTE:
        unknown = focus(merged, extraction.refers_to) is None
        by_price = extraction.slots_update.sort_order is not None
        if (
            unknown
            and merged.slots.modality is Modality.TEMPORADA
            and _mentions_pet_policy(extraction.attribute_asked)
        ):
            # Regra de pet sem casa em foco: responde a aba Regras, sem inventar política (D067).
            return Decision(Action.ANSWER_RULE, _with_attempts(merged, 0), attribute=PET_TOPIC)
        if not unknown or (merged.slots.modality is not None and not by_price):
            return _decide_attribute(extraction, merged)
        # "Vocês têm apartamento com piscina?" sem saber a modalidade, ou "qual o mais barato?"
        # sem citar imóvel: é busca (ordenada por preço), não pergunta sobre um imóvel.
    return _decide_search(extraction, merged, previous, enabled)
