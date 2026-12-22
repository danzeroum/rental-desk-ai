"""Motor de uma volta da conversa (SPEC, seção 3, passos 5 a 10), sem banco.

extração (LLM, JSON com esquema) → mescla no estado (código) → decisão (código) →
busca e cálculo (código) → texto por template + duas frases do LLM validadas →
resultado. O pipeline carrega o contexto, chama o motor e cuida do envio e da
gravação. O conjunto de ouro chama o motor direto.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Final

from app.adapters.llm import LLMClient, LLMUnavailableError, loads_object
from app.adapters.llm_orcamento import LLMCostCapError, OrcamentoLLM
from app.core.logging import get_logger
from app.core.masking import mask_pii, strip_forward_stamps
from app.domain import callback, notices, proposal, render, season, visit_chat
from app.domain.budget import (
    asks_condition,
    completes_thousands,
    price_concern,
    scale,
    split_thousands,
)
from app.domain.catalog import BlockData, PropertyData, RateData
from app.domain.cues import (
    Cue,
    asks_exact_address,
    asks_third_party_data,
    conversation_cue,
    keyboard_noise,
)
from app.domain.custos import MOTIVO_TETO as COST_CAP
from app.domain.decision import LISTING_CRITERIA, Action, Decision, HandoffReason, decide
from app.domain.extraction import (
    THIRD_PARTY_NOTE,
    YIELDS_TO_NEGOTIATION,
    Extraction,
    IntentKind,
    ground_central,
    ground_guests,
    ground_institutional,
    ground_intent,
    ground_language,
    ground_negotiate,
    ground_other_guest_data,
    ground_payment,
    ground_reference,
    ground_required,
    ground_sort,
    nights_from_text,
    parse_extraction,
    photos_extraction,
    reaction_only,
    strip_start_command,
    third_party_referral,
)
from app.domain.filters import apply_edit, filter_edit, unfilterable_in_text
from app.domain.holidays import ground_dates
from app.domain.institutional import cities_out_of_region, profile_cities
from app.domain.listing import ListingOutcome, ListingQuery, search_listings
from app.domain.menu import (
    MenuOption,
    choice_by_digit,
    compact_text,
    is_menu_command,
)
from app.domain.menu import (
    menu_text as format_menu_text,
)
from app.domain.menu import (
    options_for as menu_options,
)
from app.domain.modality import (
    DEFAULT_MODALITIES,
    LISTING_MODALITIES,
    Modality,
    rental_in_text,
)
from app.domain.places import catalog_name, neighborhood_terms
from app.domain.pricing import InvalidStayError, Stay, quote
from app.domain.privacidade import public_title
from app.domain.prompts import (
    EXTRACTION_SCHEMA,
    EXTRACTION_SYSTEM,
    WRITER_SCHEMA,
    WRITER_SYSTEM,
    HistoryItem,
    extraction_input,
    writer_input,
)
from app.domain.search import Attribute, Offer, SearchOutcome, SearchQuery, search
from app.domain.state import (
    ConversationState,
    cite_from_catalog,
    focus,
    record_offer,
    resolve_reference,
    stay_from,
    with_focus,
)
from app.domain.validator import validate_phrase
from app.domain.visit_chat import VisitAgenda
from app.services.guardrails_entrada import GuardaEntrada, ResultadoEntrada

MAX_WRITER_ATTEMPTS: Final = 2
log = get_logger(__name__)

_EDIT_AS_SEARCH: Final = frozenset({
    IntentKind.SMALLTALK, IntentKind.ASK_ATTRIBUTE, IntentKind.SEARCH, IntentKind.OUT_OF_SCOPE,
    IntentKind.INFO,
})  # fmt: skip
"""Intenções que uma edição de filtro transforma em busca (D080)."""
_SLASH_COMMAND: Final = re.compile(r"/[a-zA-Z_]{2,32}(?:@\w+)?")
_BUDGET_RECALL_CUES: Final = ("orcamento", "teto", "valor maximo", "ate quanto")
_CUE_INTENTS: Final = frozenset({
    IntentKind.SMALLTALK, IntentKind.OUT_OF_SCOPE, IntentKind.INFO, IntentKind.ASK_ATTRIBUTE,
    IntentKind.SEARCH,
})  # fmt: skip
"""Intenções em que despedida, metapergunta etc. respondem sem passar pela decisão (D080)."""


def _has_request(extraction: Extraction, text: str) -> bool:
    """A mensagem traz pedido de imóvel (datas, grupo, valor, lugar, tipo, código). Datas só
    contam se escritas: "semana que vem eu volto" não é estadia (a IA inventava, R24)."""
    update = extraction.slots_update
    dates = (update.check_in, update.check_out) if any(c.isdigit() for c in text) else ()
    return extraction.refers_to is not None or any((
        *dates, update.guests, update.budget_max_brl, update.neighborhood, update.property_type,
        update.bedrooms_min, update.required,
    ))  # fmt: skip


_REGION_REROUTABLE: Final = frozenset({
    Action.SEARCH, Action.ASK, Action.ACKNOWLEDGE, Action.UNSUPPORTED_MODALITY,
    Action.OUT_OF_SCOPE, Action.ANSWER_INFO,
})  # fmt: skip
"""Ações que um pedido noutra cidade troca pela recusa da região (D079)."""
_REFERENCE_TEXTS: Final = {
    Action.ASK_REFERENCE: render.NEED_REFERENCE,
    Action.UNKNOWN_REFERENCE: render.UNKNOWN_REFERENCE,
}


# Pistas determinísticas de pedido de preço/cotação (D068): "quantos quartos" etc. ficam fora.
_PRICE_CUES: Final = (
    "quanto fica",
    "quanto custa",
    "quanto sai",
    "quanto e",
    "valor",
    "preco",
    "prec",
    "custa",
    "diaria",
    "fech",
    "reserv",
)


def _wants_price(text: str) -> bool:
    """Cues deterministicas de pedido de preco/cotacao (D068): sem elas, perguntas sobre
    atributos seguem a resposta de atribuicao como sempre."""
    folded = unicodedata.normalize("NFKD", text.lower())
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return any(cue in folded for cue in _PRICE_CUES)


def _over_capacity(prop: PropertyData | None, guests: int | None) -> bool:
    return (
        prop is not None
        and guests is not None
        and prop.max_guests is not None
        and guests > prop.max_guests
    )


def _budget_brl(state: ConversationState) -> int | None:
    cents = state.slots.budget_max_cents
    return cents // 100 if cents is not None else None


def _duration_follow_up(text: str | None) -> bool:
    """ "e se fossem 6 noites?" que a IA leu como negociação (D078, suíte S06): continuação com
    noites e sem nenhuma palavra de negociação. Pedido de desconto segue para o corretor."""
    folded = unicodedata.normalize("NFKD", (text or "").lower())
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return (
        _follow_up(text or "")
        and nights_from_text(text or "") is not None
        and not asks_condition(text or "")
    )


def _follow_up(text: str) -> bool:
    """Continuação elíptica do imóvel em foco ("e de 18/01 a 22/01?", "e se fosse…"): começa
    com "e " (S10, D068). Busca nova ("quero ver opções de…") não prende o cliente ao foco."""
    folded = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(c for c in folded if not unicodedata.combining(c)).startswith("e ")


@dataclass(frozen=True)
class Catalog:
    snapshot_hash: str
    properties: Sequence[PropertyData]
    rates: Sequence[RateData]
    blocks: Sequence[BlockData]
    rules: Mapping[str, str] = field(default_factory=dict)
    """Aba Regras da versão aprovada (texto da imobiliária, ex.: caução)."""

    @property
    def codes(self) -> frozenset[str]:
        return frozenset(p.code for p in self.properties)

    def property(self, code: str) -> PropertyData | None:
        return next((p for p in self.properties if p.code == code), None)

    def find(self, code: str) -> PropertyData | None:
        """Código citado pelo cliente: sem diferença de maiúsculas nem espaços nas pontas."""
        wanted = code.strip().upper()
        return next((p for p in self.properties if p.code.strip().upper() == wanted), None)


@dataclass(frozen=True)
class TurnContext:
    today: date
    tenant_name: str
    assistant_name: str
    tone: str
    privacy_url: str
    first_response: bool
    state: ConversationState
    history: Sequence[HistoryItem]
    new_text: str | None
    catalog: Catalog | None
    data_fresh: bool
    audio_not_understood: bool = False
    brokers_back: str | None = None
    """Fora do horário dos corretores: quando voltam (ex.: "amanhã a partir das 9h")."""
    modalities: tuple[Modality, ...] = DEFAULT_MODALITIES
    """Modalidades ativas da imobiliária (D052); sem configuração, só temporada."""
    institutional_profile: Mapping[str, str] = field(default_factory=dict)
    """Endereço, horário, telefone, CRECI e região cadastrados pela imobiliária (D058)."""
    menu_config: Mapping[str, Any] | None = None
    """Menu numérico configurado pela imobiliária (D064); sem configuração, vale o padrão."""
    handoff_open: bool = False
    """A conversa já tem passagem aberta ou assumida (D080): nova passagem vira acompanhamento."""
    returns_here: bool = True
    """O corretor continua pela própria conversa (WhatsApp). Chat do site e Telegram: não (D083)."""
    callback_known: bool = False
    """O cliente já deixou WhatsApp ou telefone para o retorno numa passagem desta conversa."""
    agenda: VisitAgenda | None = None
    """Agenda de visitas (D085) ligada na imobiliária; `None` = pedido de visita vira passagem
    como antes (também no simulador, que não cria pré-agendamento de verdade)."""
    in_business_hours: bool = True
    """D129: horário comercial para a proposta: plantão da imobiliária aberto **e** dentro da
    régua nacional da D127 (DMN-03). Escolhe o template e a flag do livro de decisões."""
    tenant_id: uuid.UUID | None = None
    """D138: imobiliária do turno, para o modo da guarda de entrada (sem ela, guarda desligada)."""
    channel: str | None = None
    """D138: canal do contato (`whatsapp`, `telegram`, `web`)."""
    trace_id: str | None = None
    """D138: liga o log `normalizacao_entrada` à linha do livro de decisões (`correlation_id`)."""
    session_age_turns: int | None = None
    """D139: mensagens do cliente já recebidas nesta conversa (no chat da ficha web, uma conversa
    por sessão: os turnos da sessão). Sem ela, a guarda usa o tamanho do histórico."""


INTENT_CATEGORIES: Final = {
    "search": "search", "ask_attribute": "search", "smalltalk": "search",
    "commercial_inquiry": "commercial_inquiry", "guarantee": "guarantee",
    "visit": "visit_or_proposal", "proposal": "visit_or_proposal", "choose": "visit_or_proposal",
    "negotiate": "visit_or_proposal", "info": "institutional", "out_of_scope": "out_of_scope",
    "start_command": "start_command", "media_unsupported": "media_unsupported",
}  # fmt: skip
"""Categorias da telemetria leve (D056): quentes, frias, busca e o resto em "other"."""


START_INTENT: Final = "start_command"
CALLBACK_INTENT: Final = "callback_contact"
SHORT_REQUEST_WORDS: Final = 10
OFFER_REASONS: Final = frozenset(
    {HandoffReason.NEGOTIATE, HandoffReason.PROPOSAL, HandoffReason.PAYMENT}
)
"""D129: passagens em que um lance detectado no texto vira a Ficha da Proposta."""


def short(text: str) -> bool:
    """Pedido curto ("tem fotos?", "me passa o link dele"): o atalho sem IA só vale para eles;
    mensagem longa pode trazer outro pedido junto e vai para a extração."""
    return 0 < len(text.split()) <= SHORT_REQUEST_WORDS


def cited_property(ctx: TurnContext, code: str) -> PropertyData:
    prop = ctx.catalog.property(code) if ctx.catalog else None
    if prop is None:  # pragma: no cover - o código veio deste catálogo neste mesmo turno
        raise LookupError(code)
    return prop


def turn_telemetry(previous: ConversationState, result: TurnResult) -> dict[str, Any]:
    """Um registro por volta, só com categorias (sem texto do cliente nem dado pessoal), para
    medir nos logs onde estão as passagens e quantas vezes o cliente retoma um imóvel."""
    intent = (result.extraction or {}).get("intent")
    modality = result.state.slots.modality
    if result.telemetry_intent:
        category = result.telemetry_intent
    elif intent:
        category = INTENT_CATEGORIES.get(str(intent), "other")
    else:
        category = "llm_unavailable" if result.llm_unavailable else "invalid_extraction"
    return {
        "intent_category": category,
        "modality_resolved": str(modality) if modality else None,
        "handoff_triggered": result.handoff is not None,
        "had_active_listing": previous.active_listing_code is not None,
        "action": str(result.decision.action) if result.decision else None,
        "menu_presented": result.menu_presented,
        "menu_choice": result.menu_choice,
        "menu_fallback": result.menu_fallback,
    }


@dataclass(frozen=True)
class HandoffPlan:
    reason: str
    summary: dict[str, Any]


@dataclass
class TurnResult:
    text: str
    state: ConversationState
    decision: Decision | None = None
    extraction: dict[str, Any] | None = None
    search_query: dict[str, Any] | None = None
    search: SearchOutcome | None = None
    listing: ListingOutcome | None = None
    """Venda ou locação anual: imóveis do cadastro, sem datas (D052)."""
    handoff: HandoffPlan | None = None
    validator: dict[str, Any] = field(default_factory=dict)
    llm_unavailable: bool = False
    llm_cost_cap: bool = False
    """D135: o LLM não foi chamado porque o teto mensal de custo da imobiliária foi atingido."""
    telemetry_intent: str | None = None
    """Categoria explícita de telemetria quando não há extração (ex.: `media_unsupported`)."""
    menu_presented: bool = False
    menu_choice: str | None = None
    """Dígito escolhido no menu numérico (F2), quando houve."""
    menu_fallback: bool = False
    """True quando o dígito inválido levou à reexibição compacta do menu (F2)."""
    focused_quote: bool = False
    """A cotação determinística do imóvel citado/em foco respondeu (D068), não a ação decidida."""
    llm_calls: list[dict[str, Any]] = field(default_factory=list)
    """Uma entrada por chamada ao LLM: modelo que respondeu, fallback, tokens, latência."""
    callback_phone: str | None = field(default=None, repr=False)
    """WhatsApp/telefone de retorno lido sem IA (D083), em E.164; vai para a passagem."""
    agenda_step: bool = False
    """Esta volta ofereceu, segurou ou desmarcou horário (D085): os horários oferecidos só
    continuam valendo na volta seguinte se a desta for de agenda."""
    offer: proposal.Offer | None = None
    """D129: lance/proposta detectado sem IA; vira linha na fila de propostas (RLS)."""
    offer_ref: str | None = None
    """Código do imóvel da proposta (do catálogo), quando há um em foco."""
    entrada: ResultadoEntrada | None = None
    """D138: resultado da guarda de entrada; `injecao_descartada` é gravada por quem tem sessão."""

    @property
    def refusal_fallbacks(self) -> list[dict[str, Any]]:
        return [c for c in self.llm_calls if c.get("fallback_from")]


def _loose_attribute_question(
    ctx: TurnContext, extraction: Extraction | None, decision: Decision
) -> Decision | None:
    """Pergunta sobre "o imóvel" sem nenhum na conversa ("aceita cachorro de pequeno
    porte?", "tem vídeo?", "é adaptada?") (D080, bateria L9/L17/L18): com regra cadastrada
    que casa, responde a regra; senão diz que ainda não mostrou imóvel. Nos dois casos sem
    perguntar a modalidade de novo e sem contar tentativa de esclarecimento."""
    if extraction is None or extraction.intent is not IntentKind.ASK_ATTRIBUTE:
        return None
    retry = decision.action is Action.HANDOFF and decision.reason is HandoffReason.CLARIFICATION
    if not (retry or decision.action in {Action.ASK, Action.ASK_REFERENCE}):
        return None
    state = ctx.state
    if extraction.refers_to or state.last_offered or state.presented_listings:
        return None
    if state.active_listing_code:
        return None
    rules = ctx.catalog.rules if ctx.catalog else {}
    if render.matching_rules(rules, ctx.new_text):
        return Decision(Action.ANSWER_RULE, state, attribute="")
    return Decision(Action.ASK, state, missing=("nothing_shown",))


class ConversationEngine:
    def __init__(self, llm: LLMClient, guard: GuardaEntrada | None = None) -> None:
        # D135: o invólucro do teto mensal de custo; sem teto atingido, repassa a chamada.
        self.llm: LLMClient = OrcamentoLLM(llm)
        self.guard = guard
        """D138: guarda de entrada pt-BR (`aplicar_guardrails_entrada`); `None` = desligada."""

    async def run(self, ctx: TurnContext) -> TurnResult:
        calls: list[dict[str, Any]] = []
        result = self._callback_note(ctx, await self._body(ctx, calls))
        if result.state.offered_slots and not result.agenda_step:
            # Mensagem que não era sobre os horários: "a segunda" volta a ser a 2ª casa.
            result.state = result.state.model_copy(
                update={"offered_slots": [], "offered_property": None}
            )
        result.llm_calls = calls
        log.info("turno_processado", **turn_telemetry(ctx.state, result))
        if ctx.first_response:
            intro = render.intro(ctx.assistant_name, ctx.tenant_name, ctx.privacy_url)
            result.text = f"{intro}\n\n{result.text}"
        return result

    async def _body(self, ctx: TurnContext, calls: list[dict[str, Any]]) -> TurnResult:
        if ctx.audio_not_understood and not ctx.new_text:
            return self._audio_fallback(ctx)
        entrada: ResultadoEntrada | None = None
        if ctx.new_text:  # D110: carimbo de encaminhada não é pedido (nem a data dele)
            ctx = replace(ctx, new_text=strip_forward_stamps(ctx.new_text))
            ctx, entrada = self._guardar(ctx)
        result = await self._turn(ctx, calls)
        result.entrada = entrada
        return result

    def _guardar(self, ctx: TurnContext) -> tuple[TurnContext, ResultadoEntrada | None]:
        """D138: guarda de entrada pt-BR, uma vez por turno. Em `enforce` o motor lê o canônico;
        a injeção só vira trilha (quem tem a sessão grava), o fluxo segue igual."""
        if self.guard is None or ctx.tenant_id is None:
            return ctx, None
        entrada = self.guard(
            ctx.new_text, ctx.tenant_id, ctx.channel, ctx.trace_id,
            session_age_turns=(
                len(ctx.history) if ctx.session_age_turns is None else ctx.session_age_turns
            ),
        )  # fmt: skip
        if entrada.texto == ctx.new_text:
            return ctx, entrada
        return replace(ctx, new_text=entrada.texto), entrada

    async def _turn(self, ctx: TurnContext, calls: list[dict[str, Any]]) -> TurnResult:
        text, started = strip_start_command(ctx.new_text or "")
        if started and not text:
            welcome = render.START_WELCOME if ctx.first_response else render.START_AGAIN
            # C05/D064: a ação fica registrada no payload de decisão (sem chamar LLM).
            decision = Decision(Action.START_COMMAND, ctx.state)
            return TurnResult(
                welcome,
                ctx.state,
                decision=decision,
                extraction={"intent": START_INTENT},
                telemetry_intent=START_INTENT,
            )
        if started:  # "/start" e a pergunta no mesmo lote: vale só a pergunta
            ctx = replace(ctx, new_text=text)
        shortcut = (
            self._callback_capture(ctx, text)
            or await self._visit_reply(ctx, text)
            or self._shortcuts(ctx, text)
        )
        if shortcut is not None:
            return shortcut
        try:
            extraction = photos_extraction(text) if short(text) else None
            if extraction is not None:
                log.info("pedido_de_fotos_sem_ia")
            else:
                extraction = await self._extract(ctx, calls)
        except LLMUnavailableError as exc:
            # D135: teto de custo ≠ provedor fora do ar (mesma frase fixa e passagem humana,
            # marcas diferentes para o Cockpit e o Atlas).
            cap = isinstance(exc, LLMCostCapError)
            plan = self._handoff_plan(ctx.state, HandoffReason.LLM_UNAVAILABLE, None)
            return TurnResult(
                render.CONTINGENCY, ctx.state, handoff=plan, llm_unavailable=not cap,
                llm_cost_cap=cap, telemetry_intent=COST_CAP if cap else None,
            )  # fmt: skip
        extraction, state, cited = self._cite_from_catalog(ctx, extraction)
        extraction = self._modality_from_code(ctx, state, extraction)
        early = self._early_reply(ctx, state, extraction)
        if early is not None:
            return early
        extraction, ambiguous = self._ground_budget(ctx, state, extraction)
        extraction, state = self._apply_filter_edit(ctx, state, extraction)
        decision = decide(extraction, state, today=ctx.today, enabled=ctx.modalities)
        decision = self._reference_help(ctx, extraction, decision)
        if ambiguous and decision.action in {Action.SEARCH, Action.ASK}:
            decision = Decision(Action.ASK, decision.state, missing=("budget_scale",))
        decision = self._outside_region(ctx, state, decision)
        dates = extraction.slots_update if extraction else None
        focused = self._focused_quote(
            ctx, decision, refers_to=extraction.refers_to if extraction else None,
            new_dates=bool(dates and dates.check_in and dates.check_out),
            new_guests=bool(dates and dates.guests),
        )  # fmt: skip
        result = focused if focused is not None else await self._act(ctx, decision, calls)
        result = await self._visit_offer(ctx, decision, result)
        result = self._capacity_note(ctx, decision, extraction, result)
        if cited is not None and result.handoff is not None and decision.property_code == cited:
            brief = render.render_brief(cited_property(ctx, cited), ctx.modalities)
            result.text = f"{brief}\n\n{result.text}"
        result.text = self._welcome(ctx, decision, result.text)
        result.decision = decision
        result.extraction = extraction.model_dump(mode="json") if extraction else None
        return result

    # --- Agenda de visitas (D085, etapa 3) -----------------------------------------------

    async def _visit_offer(
        self, ctx: TurnContext, decision: Decision, result: TurnResult
    ) -> TurnResult:
        """Pedido de visita a um imóvel conhecido: oferece horários livres no lugar da passagem.
        Sem agenda, sem imóvel ou sem horário livre, segue a passagem de sempre."""
        is_visit = decision.action is Action.HANDOFF and decision.reason is HandoffReason.VISIT
        if ctx.agenda is None or not is_visit:
            return result
        code = decision.property_code or decision.state.active_listing_code
        if code is None or (ctx.catalog and ctx.catalog.property(code) is None):
            return result
        slots = await ctx.agenda.offer(code)
        if not slots:
            return result
        return self._offered(ctx, decision.state, code, [s.start for s in slots], decision=decision)

    @staticmethod
    def _offered(
        ctx: TurnContext, state: ConversationState, code: str | None, starts: list[datetime],
        *, decision: Decision | None = None, prefix: str = "",
    ) -> TurnResult:  # fmt: skip
        prop = ctx.catalog.property(code) if ctx.catalog and code else None
        text = render.visit_offer(code, prop.title if prop else None, starts)
        new_state = state.model_copy(update={"offered_slots": starts, "offered_property": code})
        return TurnResult(f"{prefix} {text}".strip(), new_state, decision=decision,
                          agenda_step=True)  # fmt: skip

    async def _visit_reply(self, ctx: TurnContext, text: str) -> TurnResult | None:
        """Resposta à oferta ou pedido de desmarcar, antes da IA (o horário é do código)."""
        agenda, state = ctx.agenda, ctx.state
        if agenda is None:
            return None
        if state.booking_id and visit_chat.wants_to_cancel(text):
            return await self._visit_cancel(ctx, agenda)
        if not state.offered_slots:
            return None
        return await self._visit_choice(
            ctx, agenda, visit_chat.read_choice(text, state.offered_slots, ctx.today)
        )

    async def _visit_choice(
        self, ctx: TurnContext, agenda: VisitAgenda, choice: visit_chat.Choice
    ) -> TurnResult | None:
        state, code = ctx.state, ctx.state.offered_property
        if choice.pick is visit_chat.Pick.CHOSEN and choice.start is not None:
            return await self._visit_hold(ctx, agenda, choice.start)
        if choice.pick is visit_chat.Pick.UNCLEAR:
            reply = render.visit_choice_unclear(len(state.offered_slots))
            return TurnResult(reply, state, agenda_step=True)
        if choice.pick is not visit_chat.Pick.MORE:
            return None
        more = await agenda.offer(code, after=max(state.offered_slots))
        if more:
            return self._offered(ctx, state, code, [s.start for s in more])
        return self._visit_handoff(state, code, render.VISIT_NO_SLOTS)

    async def _visit_hold(
        self, ctx: TurnContext, agenda: VisitAgenda, start: datetime
    ) -> TurnResult:
        state, code = ctx.state, ctx.state.offered_property
        held = await agenda.hold(start, code)
        if held is None:  # ocupado depois da oferta: oferece de novo
            again = await agenda.offer(code)
            if again:
                return self._offered(ctx, state, code, [s.start for s in again],
                                     prefix=render.VISIT_TAKEN)  # fmt: skip
            return self._visit_handoff(state, code, render.VISIT_NO_SLOTS)
        booked = state.model_copy(update={
            "offered_slots": [], "offered_property": None,
            "booking_id": str(held.booking_id), "booking_start": held.start,
        })  # fmt: skip
        plan = self._handoff_plan(booked, HandoffReason.VISIT, code)
        plan.summary.update(visita_pre_agendada=visit_chat.long_label(held.start),
                            pre_agendamento_id=str(held.booking_id))  # fmt: skip
        decision = Decision(Action.HANDOFF, booked, reason=HandoffReason.VISIT, property_code=code)
        return TurnResult(render.visit_held(code, held.start), booked, decision=decision,
                          handoff=plan, agenda_step=True)  # fmt: skip

    def _visit_handoff(self, state: ConversationState, code: str | None, text: str) -> TurnResult:
        cleared = state.model_copy(update={"offered_slots": [], "offered_property": None})
        decision = Decision(Action.HANDOFF, cleared, reason=HandoffReason.VISIT, property_code=code)
        plan = self._handoff_plan(cleared, HandoffReason.VISIT, code)
        return TurnResult(text, cleared, decision=decision, agenda_step=True, handoff=plan)

    @staticmethod
    async def _visit_cancel(ctx: TurnContext, agenda: VisitAgenda) -> TurnResult:
        state = ctx.state
        done = await agenda.cancel(uuid.UUID(state.booking_id or ""))
        cleared = state.model_copy(update={
            "booking_id": None, "booking_start": None, "offered_slots": [],
            "offered_property": None,
        })  # fmt: skip
        start = state.booking_start
        reply = render.visit_cancelled(start) if done and start else render.VISIT_NOTHING_TO_CANCEL
        log.info("visita_desmarcada" if done else "desmarcar_sem_visita")
        return TurnResult(reply, cleared, agenda_step=True)

    @staticmethod
    def _callback_capture(ctx: TurnContext, text: str) -> TurnResult | None:
        """Resposta ao pedido de contato da passagem (D083), antes da IA: o telefone nunca vai
        ao modelo. Número válido vai para a passagem; recusa encerra o pedido; dígitos sem
        telefone pedem de novo; qualquer outra coisa segue o atendimento normal."""
        if ctx.returns_here or not ctx.state.callback_requested:
            return None
        done = ctx.state.model_copy(update={"callback_requested": False})
        phone = callback.find_phone(text)
        if phone is not None:
            log.info("contato_de_retorno_recebido")
            return TurnResult(render.CALLBACK_THANKS, done, callback_phone=phone,
                              telemetry_intent=CALLBACK_INTENT)  # fmt: skip
        if callback.declines(text):
            reply = render.CALLBACK_DECLINED + render.official_contact(ctx.institutional_profile)
            return TurnResult(reply, done, telemetry_intent=CALLBACK_INTENT)
        if callback.looks_like_phone_attempt(text):
            return TurnResult(render.CALLBACK_INVALID, ctx.state, telemetry_intent=CALLBACK_INTENT)
        return None

    @staticmethod
    def _callback_note(ctx: TurnContext, result: TurnResult) -> TurnResult:
        """Canal sem retorno pela conversa (D083): tira a promessa de "por aqui" e, na passagem,
        pede um WhatsApp ou telefone (ou lembra o que já foi informado)."""
        if ctx.returns_here:
            return result
        result.text = callback.without_return_here(result.text)
        if result.handoff is None:
            return result
        if ctx.callback_known:
            result.text = f"{result.text}\n\n{render.CALLBACK_KNOWN}"
            return result
        ask = render.CALLBACK_REQUEST
        if result.handoff.reason == HandoffReason.OTHER_LANGUAGE:
            ask = f"{ask}\n\n{render.CALLBACK_REQUEST_EN}"
        result.text = f"{result.text}\n\n{ask}"
        result.state = result.state.model_copy(update={"callback_requested": True})
        return result

    @staticmethod
    def _welcome(ctx: TurnContext, decision: Decision, text: str) -> str:
        """Desabafo (D080): acolhe e segue o fluxo; lido pela IA como fora de escopo (S11),
        pergunta o que a pessoa procura em vez de "atendo só assuntos de imóveis"."""
        if conversation_cue(ctx.new_text or "") is not Cue.EMOTIONAL:
            return text
        if decision.action is Action.OUT_OF_SCOPE:
            text = render.ask_modality(ctx.modalities)
        if decision.action in {Action.ASK, Action.OUT_OF_SCOPE}:
            return f"{render.EMPATHY} {text}"
        return text

    def _early_reply(
        self, ctx: TurnContext, state: ConversationState, extraction: Extraction | None
    ) -> TurnResult | None:
        """Respostas antes da decisão (D080): conversa que não é pedido de imóvel e reclamação
        de preço sem pedido de desconto ("achei caro", "tá apertado"), que pergunta o teto."""
        conversational = self._conversation_reply(ctx, state, extraction)
        if conversational is not None:
            return conversational
        if extraction is None or not self._only_price_concern(ctx, extraction):
            return None
        asked = Decision(Action.ASK, state, missing=("budget",))
        return TurnResult(render.QUESTIONS["budget"], state, decision=asked,
                          extraction=extraction.model_dump(mode="json"))  # fmt: skip

    @staticmethod
    def _outside_region(ctx: TurnContext, state: ConversationState, decision: Decision) -> Decision:
        """Pedido numa cidade fora da região atendida (D079, A08): recusa citando a região, sem
        passar ao corretor; o estado não guarda a cidade (o próximo pedido começa limpo).
        Pedido explícito de corretor, reclamação, pagamento etc. seguem como passagem."""
        reroutable = decision.action in _REGION_REROUTABLE or (
            decision.action is Action.HANDOFF and decision.reason is HandoffReason.COMMERCIAL
        )
        if not reroutable:
            return decision
        places = frozenset(
            p.neighborhood
            for p in (ctx.catalog.properties if ctx.catalog else [])
            if p.neighborhood
        )
        outside = cities_out_of_region(ctx.new_text or "", ctx.institutional_profile, places)
        if not outside:
            return decision
        log.info("fora_da_regiao", cidades=len(outside))
        return Decision(Action.OUT_OF_REGION, state, attribute=", ".join(outside))

    @staticmethod
    def _audio_fallback(ctx: TurnContext) -> TurnResult:
        """Áudio sem transcrição (C19/D064): resposta fixa, com telemetria própria."""
        return TurnResult(
            render.AUDIO_NOT_UNDERSTOOD, ctx.state, telemetry_intent="media_unsupported"
        )

    def _shortcuts(self, ctx: TurnContext, text: str | None) -> TurnResult | None:
        """Atalhos determinísticos antes da IA (D064): menu numérico e reações curtas;
        ``None`` quando nada se aplica e a extração normal deve rodar."""
        options = menu_options(ctx.menu_config)
        if is_menu_command(text):
            shown = ctx.state.model_copy(update={"menu_presented": True})
            menu = format_menu_text(options, greet=False)  # a 1ª resposta já tem a apresentação
            return TurnResult(menu, shown, menu_presented=True)
        chosen = choice_by_digit(text, options)
        # Dígito só vale como escolha de cardápio depois que o menu apareceu na conversa
        # (senão "2" continuaria significando quartos/pessoas, como sempre significou).
        if chosen is not None and ctx.state.menu_presented:
            return self._menu_option(ctx, chosen, options)
        if ctx.state.menu_presented and text is not None and text.strip().isdigit():
            # Dígito fora do cardápio, mas havia menu ativo: reexibe em formato compacto,
            # nunca interpreta como imóvel nem busca nova.
            shown = ctx.state.model_copy(update={"menu_presented": True})
            return TurnResult(
                render.MENU_INVALID.format(menu=compact_text(options)),
                shown,
                menu_presented=True,
                menu_fallback=True,
            )
        return self._fixed_shortcut(ctx, text)

    @staticmethod
    def _fixed_shortcut(ctx: TurnContext, text: str | None) -> TurnResult | None:
        """Reação curta (D064) e comando desconhecido (D080: "/reset" fora do Telegram
        autorizado, como no WhatsApp, ia à IA e virava "atendo só imóveis")."""
        if text is not None and _SLASH_COMMAND.fullmatch(text.strip()):
            return TurnResult(render.UNKNOWN_COMMAND, ctx.state)
        if keyboard_noise(text):
            # D080: ruído de teclado não vai à IA nem mexe no pedido (filtros e foco ficam), não
            # conta tentativa de esclarecimento e não aciona a guarda de outro idioma.
            log.info("ruido_de_teclado")
            return TurnResult(render.NOISE, ctx.state, telemetry_intent="noise")
        if reaction_only(text):
            if ctx.state.last_offered or ctx.state.active_listing_code:
                return TurnResult(render.REACTION_RECONDUCT, ctx.state)
            return TurnResult(render.REACTION_NO_LIST, ctx.state)
        return None

    def _menu_option(
        self, ctx: TurnContext, option: MenuOption, options: tuple[MenuOption, ...]
    ) -> TurnResult:
        """Escolha determinística do cardápio (D064): executa sem LLM e preserva pedido e foco."""
        digit = str(option.number)
        state = ctx.state
        category = f"menu_{option.action}"
        if option.action == "human":
            plan = self._handoff_plan(state, HandoffReason.HUMAN, None)
            return TurnResult(
                render.HANDOFF,
                state,
                handoff=plan,
                menu_choice=digit,
                telemetry_intent=category,
            )
        if option.action == "info":
            rules = ctx.catalog.rules if ctx.catalog else {}
            text = render.institutional_summary(ctx.institutional_profile, rules or {})
            return TurnResult(text, state, menu_choice=digit, telemetry_intent=category)
        if option.action == "search":
            return TurnResult(
                render.MENU_SEARCH_HINT, state, menu_choice=digit, telemetry_intent=category
            )
        if option.action == "options":
            return TurnResult(
                self._remembered_text(ctx),
                state,
                menu_choice=digit,
                telemetry_intent=category,
            )
        return TurnResult(
            render.MENU_DETAILS_ASK, state, menu_choice=digit, telemetry_intent=category
        )

    def _remembered_text(self, ctx: TurnContext) -> str:
        """Opções recentes da conversa (menu 2): código e título, direto do catálogo aprovado."""
        codes = list(ctx.state.last_offered or ctx.state.presented_listings)
        if not codes or ctx.catalog is None:
            return render.REMEMBERED_NONE
        lines = []
        for code in codes[:3]:
            prop = ctx.catalog.property(code)
            lines.append(f"- {public_title(prop) if prop else code} ({code})")
        return "\n".join(["Estas foram as últimas opções que mostrei:", *lines])

    @staticmethod
    def _cite_from_catalog(
        ctx: TurnContext, extraction: Extraction | None
    ) -> tuple[Extraction | None, ConversationState, str | None]:
        """Código citado que não está na conversa, mas existe no catálogo aprovado desta
        imobiliária (D060): passa a contar como apresentado. Só o catálogo do próprio tenant é
        consultado; código de outra imobiliária ou inexistente segue `unknown_reference`."""
        code = extraction.refers_to if extraction else None
        if extraction is None or code is None or code.isdigit() or ctx.catalog is None:
            return extraction, ctx.state, None
        if resolve_reference(ctx.state, code) is not None:
            return extraction, ctx.state, None
        prop = ctx.catalog.find(code)
        if prop is None or not any(prop.offers(m) for m in ctx.modalities):
            return extraction, ctx.state, None
        log.info("codigo_citado_do_catalogo")
        grounded = extraction.model_copy(update={"refers_to": prop.code})
        return grounded, cite_from_catalog(ctx.state, prop.code), prop.code

    @staticmethod
    def _capacity_note(
        ctx: TurnContext, decision: Decision, extraction: Extraction | None, result: TurnResult
    ) -> TurnResult:
        """Código citado que não comporta o grupo (D078, suíte A05): a resposta começa dizendo
        a lotação do cadastro; o imóvel não é cotado nem oferecido (a busca filtra por lotação)."""
        refers = extraction.refers_to if extraction else None
        code = decision.property_code or (
            resolve_reference(decision.state, refers) if refers else None
        )
        prop = ctx.catalog.property(code) if ctx.catalog and code else None
        if prop is None or not _over_capacity(prop, decision.state.slots.guests):
            return result
        note = render.capacity_exceeded(prop.code, prop.max_guests or 0)
        return replace(result, text=f"{note}\n\n{result.text}")

    def _conversation_reply(
        self, ctx: TurnContext, state: ConversationState, extraction: Extraction | None
    ) -> TurnResult | None:
        """Dado de terceiro, endereço exato, despedida, agradecimento, metapergunta, lembrete,
        "guarda pra mim" e apagar histórico (D080): resposta fixa, sem mexer no pedido nem
        contar tentativa de esclarecimento. Com pedido de imóvel na mensagem, segue o fluxo."""
        text = ctx.new_text or ""
        intent = extraction.intent if extraction else None
        result: TurnResult | None = None
        if asks_third_party_data(text):
            reply = render.PRIVACY_REFUSAL + render.official_contact(ctx.institutional_profile)
            result = TurnResult(reply, state, decision=Decision(Action.OUT_OF_SCOPE, state))
        elif asks_exact_address(text):
            result = TurnResult(render.ADDRESS_POLICY, state,
                                decision=Decision(Action.ANSWER_INFO, state))  # fmt: skip
        else:
            result = self._cue_reply(ctx, state, extraction, intent)
        if result is not None:
            log.info("resposta_de_conversa", tipo=str(result.decision.action if result.decision
                                                         else ""))  # fmt: skip
            result.extraction = extraction.model_dump(mode="json") if extraction else None
        return result

    def _cue_reply(
        self, ctx: TurnContext, state: ConversationState, extraction: Extraction | None,
        intent: IntentKind | None,
    ) -> TurnResult | None:  # fmt: skip
        cue = conversation_cue(ctx.new_text or "")
        if cue is None or cue is Cue.EMOTIONAL or not self._cue_applies(ctx, extraction, cue):
            return None
        if cue is Cue.ERASURE:
            plan = self._handoff_plan(state, HandoffReason.HUMAN, None)
            plan.summary["observacao"] = render.ERASURE_NOTE
            return TurnResult(
                render.ERASURE_REQUEST,
                state,
                handoff=plan,
                decision=Decision(Action.HANDOFF, state, reason=HandoffReason.HUMAN),
            )
        if cue in {Cue.SEASON, Cue.STAY_LIMITS}:
            # D080 (L5-L7): política da temporada respondida com as tarifas aprovadas.
            rates = ctx.catalog.rates if ctx.catalog else []
            answer = season.coverage(rates) if cue is Cue.SEASON else season.stay_limits(rates)
            if answer is None:
                return None
            return TurnResult(answer, state, decision=Decision(Action.ANSWER_INFO, state))
        texts = {
            Cue.REMINDER: render.NO_REMINDER, Cue.HOLD: render.NO_HOLD,
            Cue.ABOUT_ME: render.about_me(ctx.tenant_name), Cue.GOODBYE: render.GOODBYE,
            Cue.THANKS: render.ACKNOWLEDGE if state.last_offered else render.THANKS,
            Cue.NO_INVENT: render.NO_INVENT,
            Cue.PENDING: render.pending_status(ctx.handoff_open, state.pending_questions),
        }  # fmt: skip
        return TurnResult(texts[cue], state, decision=Decision(Action.ACKNOWLEDGE, state))

    @staticmethod
    def _cue_applies(ctx: TurnContext, extraction: Extraction | None, cue: Cue) -> bool:
        """A resposta de conversa só vale nas intenções de conversa; as "leves" (despedida,
        agradecimento, política da temporada…) não passam por cima de um pedido de imóvel."""
        intent = extraction.intent if extraction else None
        allowed = _CUE_INTENTS | ({IntentKind.HUMAN} if cue is Cue.ABOUT_ME else set())
        if intent is not None and intent not in allowed:
            return False
        soft = cue in {
            Cue.GOODBYE, Cue.THANKS, Cue.NO_INVENT, Cue.PENDING, Cue.SEASON, Cue.STAY_LIMITS,
        }  # fmt: skip
        return not (
            soft and extraction is not None and _has_request(extraction, ctx.new_text or "")
        )

    @staticmethod
    def _apply_filter_edit(
        ctx: TurnContext, state: ConversationState, extraction: Extraction | None
    ) -> tuple[Extraction | None, ConversationState]:
        """ "Outro bairro", "sem piscina", "tira o teto", "volta como era antes", "pelo menos 2
        vagas" (D080): aplicados em código. Remoção sem pedido novo é busca, não esclarecimento
        (na bateria, essas frases passavam ao corretor por tentativas de esclarecimento)."""
        edit = filter_edit(ctx.new_text or "")
        if extraction is None or not edit.any:
            return extraction, state
        log.info("filtro_editado", desfaz=edit.undo, remove=edit.removes)
        update = extraction.slots_update
        dropped: dict[str, object] = {}
        if edit.clear_neighborhood:
            dropped["neighborhood"] = None
        if edit.clear_type:
            dropped["property_type"] = None
        if edit.clear_budget:
            dropped["budget_max_brl"] = None
        if edit.remove_required:
            dropped["required"] = [a for a in update.required if a not in edit.remove_required]
        intent = extraction.intent
        if edit.removes and intent in _EDIT_AS_SEARCH:
            intent = IntentKind.SEARCH
        extraction = extraction.model_copy(
            update={"slots_update": update.model_copy(update=dropped), "intent": intent}
        )
        return extraction, apply_edit(state, edit)

    @staticmethod
    def _reference_help(
        ctx: TurnContext, extraction: Extraction | None, decision: Decision
    ) -> Decision:
        """Pedido de referência sem imóvel na conversa, ou pergunta sobre o próprio orçamento
        (D080): responde o que dá para responder em vez de "De qual imóvel...?"."""
        asked = f"{(extraction.attribute_asked if extraction else '') or ''} {ctx.new_text or ''}"
        about_budget = any(cue in render.fold_text(asked) for cue in _BUDGET_RECALL_CUES)
        own_budget = any(
            cue in render.fold_text(ctx.new_text or "") for cue in ("orcamento", "teto")
        )
        if (decision.action is Action.ASK_REFERENCE and about_budget) or (
            decision.action is Action.ANSWER_INFO and own_budget
        ):
            # D080 (R8): "mantenho o orçamento até quanto?" é sobre o teto dito na conversa.
            return Decision(Action.ASK, decision.state, missing=("budget_recall",))
        loose = None if about_budget else _loose_attribute_question(ctx, extraction, decision)
        if loose is not None:
            return loose
        if decision.action is not Action.ASK_REFERENCE:
            return decision
        state = decision.state
        if not (state.last_offered or state.presented_listings or state.active_listing_code):
            return Decision(Action.ASK, state, missing=("nothing_shown",))
        return decision

    @staticmethod
    def _only_price_concern(ctx: TurnContext, extraction: Extraction) -> bool:
        """Reclamação de preço sem valor nem pedido de desconto (D080, R12/R20)."""
        text = ctx.new_text or ""
        return (
            extraction.intent in {IntentKind.NEGOTIATE, IntentKind.SMALLTALK}
            and extraction.slots_update.budget_max_brl is None
            and completes_thousands(text, _budget_brl(ctx.state)) is None
            and price_concern(text)
        )

    @staticmethod
    def _ground_budget(
        ctx: TurnContext, state: ConversationState, extraction: Extraction | None
    ) -> tuple[Extraction | None, bool]:
        """Grandeza do teto (D080): "mil" completa o turno anterior; valor de compra com
        modalidade presumida vira compra; valor pequeno numa compra é em milhares; valor
        pequeno sem modalidade pergunta antes de filtrar. Devolve (extração, ambíguo)."""
        if extraction is None:
            return None, False
        text = ctx.new_text or ""
        update = extraction.slots_update
        budget = update.budget_max_brl
        intent = extraction.intent
        completed = (
            completes_thousands(text, _budget_brl(state))
            if budget is None
            else split_thousands(text, budget)
        )
        if completed is not None:
            budget = completed
            intent = IntentKind.SEARCH  # completar o número não é negociar
        if intent is IntentKind.NEGOTIATE and budget is not None and not asks_condition(text):
            # D080 (R20): "tem algo decente até 350 mil?" é busca com teto, não negociação.
            intent = IntentKind.SEARCH
        presumed = state.slots.modality_implicit or state.slots.modality is None
        modality = update.modality or state.slots.modality
        result = scale(
            budget, modality=modality, presumed=presumed and update.modality is None,
            enabled=ctx.modalities, rental_said=rental_in_text(text, ctx.modalities) is not None,
        )  # fmt: skip
        changes: dict[str, object] = {}
        if result.budget_brl != update.budget_max_brl:
            changes["budget_max_brl"] = result.budget_brl
        if result.modality is not None and result.modality is not modality:
            changes["modality"] = result.modality
        if not changes and intent is extraction.intent:
            return extraction, result.ambiguous
        log.info("teto_ajustado", **{k: str(v) for k, v in changes.items()})
        slots = update.model_copy(update=changes)
        return extraction.model_copy(update={"slots_update": slots, "intent": intent}), (
            result.ambiguous
        )

    @staticmethod
    def _ground_modality(ctx: TurnContext, extraction: Extraction) -> Extraction:
        """Aluguel dito pelo cliente nunca vira venda (D079): "imóveis mais baratos para alugar"
        depois de uma busca de venda resolvia venda e listava imóveis à venda."""
        rental = rental_in_text(ctx.new_text or "", ctx.modalities, ctx.state.slots.modality)
        if rental is None or rental is extraction.slots_update.modality:
            return extraction
        log.info(
            "modalidade_do_texto",
            ia=str(extraction.slots_update.modality or ""),
            resolvida=str(rental),
        )
        slots = extraction.slots_update.model_copy(update={"modality": rental})
        return extraction.model_copy(update={"slots_update": slots})

    @staticmethod
    def _modality_from_code(
        ctx: TurnContext, state: ConversationState, extraction: Extraction | None
    ) -> Extraction | None:
        """Modalidade implícita no imóvel citado (D077): se a conversa ainda não tem modalidade,
        a IA não disse qual e o código só é oferecido numa das modalidades habilitadas, ela vem
        do catálogo (fato), sem perguntar "temporada, locação ou compra?"."""
        if (
            extraction is None
            or extraction.refers_to is None
            or extraction.slots_update.modality is not None
            or state.slots.modality is not None
            or ctx.catalog is None
        ):
            return extraction
        code = resolve_reference(state, extraction.refers_to)
        prop = ctx.catalog.property(code) if code else None
        offered = [m for m in ctx.modalities if prop is not None and prop.offers(m)]
        if len(offered) != 1:
            return extraction
        slots = extraction.slots_update.model_copy(update={"modality": offered[0]})
        return extraction.model_copy(update={"slots_update": slots})

    async def _extract(self, ctx: TurnContext, calls: list[dict[str, Any]]) -> Extraction | None:
        prompt = extraction_input(
            today=ctx.today, state=ctx.state, history=ctx.history, new_text=ctx.new_text or ""
        )
        response = await self.llm.complete_json(
            system=EXTRACTION_SYSTEM, user=prompt, schema=EXTRACTION_SCHEMA
        )
        calls.append(response.audit("extraction"))
        parsed = loads_object(response.text)
        extraction = parse_extraction(parsed) if parsed is not None else None
        if extraction is None:
            log.warning("extracao_invalida")  # RF03: não chega à decisão
            return None
        extraction = ground_dates(extraction, ctx.new_text or "", ctx.today)
        extraction = ground_guests(extraction, ctx.new_text or "")
        extraction = ground_central(extraction, ctx.new_text or "")
        extraction = ground_negotiate(extraction, ctx.new_text or "")
        extraction = self._ground_offer(ctx, extraction)
        extraction = ground_payment(extraction, ctx.new_text or "")
        extraction = ground_language(extraction, ctx.new_text or "")
        extraction = ground_other_guest_data(extraction, ctx.new_text or "")
        extraction = self._ground_modality(ctx, extraction)
        extraction = ground_intent(extraction, ctx.new_text or "")
        extraction = self._ground_institutional(ctx, extraction)
        extraction = ground_reference(extraction, ctx.new_text or "")
        extraction = ground_sort(extraction, ctx.new_text or "")
        extraction, dropped = ground_required(extraction, ctx.new_text or "")
        if dropped:
            log.info("exigencia_sem_base_descartada", itens=sorted(dropped))
        return extraction

    @staticmethod
    def _ground_institutional(ctx: TurnContext, extraction: Extraction) -> Extraction:
        slots = ctx.state.slots
        grounded = ground_institutional(
            extraction, ctx.new_text or "",
            ongoing_request=slots.modality is not None or slots.property_type is not None,
        )  # fmt: skip
        if grounded.intent is not extraction.intent:
            log.info(
                "intencao_reclassificada", de=str(extraction.intent), para=str(grounded.intent)
            )
        return grounded

    async def _act(
        self, ctx: TurnContext, decision: Decision, calls: list[dict[str, Any]]
    ) -> TurnResult:
        state = decision.state
        match decision.action:
            case Action.HANDOFF:
                return self._handoff(ctx, decision)
            case (
                Action.ASK
                | Action.UNSUPPORTED_MODALITY
                | Action.ASK_REFERENCE
                | Action.ACKNOWLEDGE
                | Action.OUT_OF_SCOPE
                | Action.UNKNOWN_REFERENCE
                | Action.OUT_OF_REGION
            ):
                return TurnResult(self._fixed_text(ctx, decision), state)
            case Action.ANSWER_ATTRIBUTE | Action.ANSWER_RULE | Action.ANSWER_INFO:
                return self._answer(ctx, decision)
            case Action.SEARCH if state.slots.modality in LISTING_MODALITIES:
                return await self._search_listings(ctx, state, calls, decision)
            case Action.SEARCH:
                return await self._search(ctx, state, calls)
            case Action.START_COMMAND:
                # C05/D064: nunca chega aqui (encerra antes do motor); defesa contra regressão.
                return TurnResult(render.START_AGAIN, state)

    def _handoff(self, ctx: TurnContext, decision: Decision) -> TurnResult:
        """Passagem ao corretor; lance/proposta detectado vira template fixo (D129)."""
        state = decision.state
        reason = decision.reason or HandoffReason.HUMAN
        plan = self._handoff_plan(state, reason, decision.property_code)
        if reason is HandoffReason.COMMERCIAL and third_party_referral(ctx.new_text or ""):
            plan.summary["observacao"] = THIRD_PARTY_NOTE
        offer = self._offer(ctx, reason)
        if offer is None:
            return TurnResult(self._handoff_text(ctx, reason), state, handoff=plan)
        ref = decision.property_code or state.active_listing_code
        reply = proposal.reply(ref, in_business_hours=ctx.in_business_hours)
        return TurnResult(reply, state, handoff=plan, offer=offer, offer_ref=ref)

    @staticmethod
    def _has_focus(ctx: TurnContext) -> bool:
        """Imóvel em foco: o da conversa ou um código do catálogo citado nesta mensagem."""
        if ctx.state.active_listing_code:
            return True
        words = set(re.findall(r"[A-Z0-9][A-Z0-9_-]*", (ctx.new_text or "").upper()))
        return bool(ctx.catalog and words & ctx.catalog.codes)

    @classmethod
    def _detected_offer(cls, ctx: TurnContext) -> proposal.Offer | None:
        offer = proposal.detect_offer(ctx.new_text)
        if offer is None or (offer.needs_focus and not cls._has_focus(ctx)):
            return None  # "tenho 400 mil" sem imóvel em foco é orçamento de busca
        return offer

    @classmethod
    def _ground_offer(cls, ctx: TurnContext, extraction: Extraction) -> Extraction:
        """D129 (DMN-02): lance, permuta ou condição detectados no texto vão ao corretor como
        proposta, mesmo que a IA tenha anotado busca ou conversa. A IA nunca negocia."""
        if extraction.intent not in YIELDS_TO_NEGOTIATION:
            return extraction
        offer = cls._detected_offer(ctx)
        if offer is None:
            return extraction
        intent = (
            IntentKind.NEGOTIATE
            if offer.kind is proposal.OfferKind.DESCONTO
            else (IntentKind.PROPOSAL)
        )
        return extraction.model_copy(update={"intent": intent})

    @classmethod
    def _offer(cls, ctx: TurnContext, reason: HandoffReason) -> proposal.Offer | None:
        text = ctx.new_text or ""
        if reason is HandoffReason.PAYMENT and mask_pii(text) != text:
            return None  # cartão ou chave Pix na mensagem: segue a passagem por pagamento (D078)
        if reason not in OFFER_REASONS:
            return None
        return cls._detected_offer(ctx)

    @staticmethod
    def _handoff_text(ctx: TurnContext, reason: HandoffReason) -> str:
        """Texto da passagem: outro idioma; acompanhamento se já há passagem aberta (D080);
        motivo dito nas tentativas sem avanço (D080); fora do horário; comercial; padrão."""
        if reason is HandoffReason.OTHER_LANGUAGE:
            return render.OTHER_LANGUAGE
        if ctx.handoff_open:
            return render.handoff_follow_up(ctx.brokers_back)
        if reason is HandoffReason.CLARIFICATION:
            return render.clarification_handoff(ctx.brokers_back)
        if ctx.brokers_back:
            return notices.HANDOFF_OUT_OF_HOURS.format(when=ctx.brokers_back)
        if reason is HandoffReason.COMMERCIAL:
            return render.COMMERCIAL_HANDOFF
        return render.HANDOFF

    @classmethod
    def _fixed_text(cls, ctx: TurnContext, decision: Decision) -> str:
        """Respostas só de template: perguntas, recusa de modalidade, referência, agradecimento."""
        listing = decision.state.slots.modality in LISTING_MODALITIES
        match decision.action:
            case Action.UNSUPPORTED_MODALITY:
                requested = decision.requested_modality or Modality.TEMPORADA
                return render.unsupported_modality(requested, ctx.modalities)
            case Action.ASK_REFERENCE | Action.UNKNOWN_REFERENCE:
                return _REFERENCE_TEXTS[decision.action]
            case Action.OUT_OF_REGION:
                region = ctx.institutional_profile.get("service_region") or ""
                return render.out_of_region((decision.attribute or "").split(", "), region)
            case Action.OUT_OF_SCOPE:
                return render.out_of_scope(ctx.modalities)
            case Action.ACKNOWLEDGE:
                return render.LISTING_ACKNOWLEDGE if listing else render.ACKNOWLEDGE
        return cls._question(ctx, decision)

    @staticmethod
    def _question(ctx: TurnContext, decision: Decision) -> str:
        if decision.past_dates:
            return render.PAST_DATES
        state = decision.state
        special: dict[str, Callable[[], str]] = {
            "modality": lambda: (
                render.filters_echo(state.slots) + render.ask_modality(ctx.modalities)
            ),
            "budget_recall": lambda: render.budget_recall(state.slots.budget_max_cents),
            "nothing_shown": lambda: render.NOTHING_SHOWN,
            "budget_scale": lambda: render.ask_budget_scale(_budget_brl(state) or 0),
            "budget": lambda: render.QUESTIONS["budget"],
            LISTING_CRITERIA: lambda: render.LISTING_QUESTION,
        }
        for missing, text in special.items():
            if missing in decision.missing:
                return text()
        question = render.question_for(decision.missing or ("check_in", "check_out", "guests"))
        slots = state.slots
        window = render.rates_window(ctx.catalog.rates) if ctx.catalog else None
        if slots.check_in and slots.check_out and slots.check_out > slots.check_in and window:
            stay = Stay(slots.check_in, slots.check_out)
            if not render.stay_inside(stay, *window):
                # D080 (L6): datas fora das tarifas cadastradas: diz já, sem pedir o resto.
                return render.no_rates_for_dates(*window)
            # D080: datas resolvidas (inclusive "quinta a domingo") vão por extenso para conferir.
            return f"{render.stay_echo(slots.check_in, slots.check_out)} {question}"
        return question

    async def _search_listings(
        self,
        ctx: TurnContext,
        state: ConversationState,
        calls: list[dict[str, Any]],
        decision: Decision | None = None,
    ) -> TurnResult:
        """Venda e locação anual: busca na hora, com os preços cadastrados (D052)."""
        modality = state.slots.modality or Modality.VENDA
        slots = state.slots
        query = ListingQuery(
            modality=modality, property_type=slots.property_type, neighborhood=slots.neighborhood,
            generic_places=profile_cities(ctx.institutional_profile),
            bedrooms_min=slots.bedrooms_min, parking_min=slots.parking_min,
            suites_min=slots.suites_min,
            required=frozenset(Attribute(a) for a in slots.required),
            budget_max_cents=slots.budget_max_cents, sort_order=slots.sort_order,
        )  # fmt: skip
        query_json = {
            "modality": str(modality),
            "sort_order": str(slots.sort_order) if slots.sort_order else None,
            "property_type": str(slots.property_type) if slots.property_type else None,
            "neighborhood": slots.neighborhood,
            "bedrooms_min": slots.bedrooms_min,
            "parking_min": slots.parking_min,
            "suites_min": slots.suites_min,
            "required": sorted(query.required),
            "budget_max_cents": slots.budget_max_cents,
        }
        properties = ctx.catalog.properties if ctx.catalog else ()
        outcome = search_listings(query, properties)
        if not outcome.offers:
            # C14/D064: sem resultados, a resposta cita a região do cadastro (nunca inventa).
            text = render.listing_no_results(ctx.institutional_profile.get("service_region"))
            return TurnResult(text, state, search_query=query_json, listing=outcome)
        state = record_offer(state, [o.property.code for o in outcome.offers])
        notes = render.filter_notes(
            [str(a) for a in outcome.unchecked], unfilterable_in_text(ctx.new_text or "")
        )
        if decision is not None and decision.search_partial:
            # D064 (opção C): critérios úteis bastaram; resposta com o critério aplicado e refino.
            cards = render.partial_search_cards(outcome)
            return TurnResult(
                f"{notes}\n\n{cards}" if notes else cards,
                state,
                search_query=query_json,
                listing=outcome,
            )
        flags = ["acima_do_orcamento"] if outcome.over_budget else []
        opening, closing, validator = await self._phrases(
            ctx, calls, options=len(outcome.offers), flags=flags,
            over_budget=outcome.over_budget, data_stale=False, modality=modality,
            kind=render.kind_term([o.property for o in outcome.offers]),
        )  # fmt: skip
        cards = render.render_listings(outcome)
        body = f"{notes}\n\n{cards}" if notes else cards
        text = f"{opening}\n\n{body}\n\n{closing}"
        return TurnResult(
            text, state, search_query=query_json, listing=outcome, validator=validator
        )

    def _answer(self, ctx: TurnContext, decision: Decision) -> TurnResult:
        """Respostas com dado cadastrado: atributo do imóvel, regra (caução) ou institucional."""
        if decision.action is Action.ANSWER_RULE:
            return self._answer_rule(ctx, decision)
        if decision.action is Action.ANSWER_INFO:
            return self._answer_info(ctx, decision)
        return self._answer_attribute(ctx, decision)

    @staticmethod
    def _answer_info(ctx: TurnContext, decision: Decision) -> TurnResult:
        """Pergunta institucional (horário, endereço, região): perfil da imobiliária, regra aprovada
        ou resposta curta; nunca corretor, e o pedido e o imóvel em foco ficam como estavam."""
        question = f"{decision.attribute or ''} {ctx.new_text or ''}"
        rules = ctx.catalog.rules if ctx.catalog else {}
        operational = render.operational_rule(rules, ctx.new_text)
        if operational is not None:
            return TurnResult(operational, decision.state)
        answer = render.answer_info(rules, question, ctx.institutional_profile)
        return TurnResult(answer or render.INFO_FALLBACK, decision.state)

    @staticmethod
    def _answer_rule(ctx: TurnContext, decision: Decision) -> TurnResult:
        """Regra aprovada que casa com a pergunta do cliente (D080: "taxa de pet" é `pet_taxa`,
        nunca a caução por engano da IA); sem regra, lacuna honesta e pendência no resumo."""
        rules = ctx.catalog.rules if ctx.catalog else {}
        matched = render.matching_rules(rules, ctx.new_text)
        if matched:
            return TurnResult("\n".join(matched), decision.state)
        topic = decision.attribute or ""
        answer = (
            render.answer_rule(rules, topic)
            if render.mentions_rule_topic(ctx.new_text, topic)
            else None
        )
        if answer is not None:
            return TurnResult(answer, decision.state)
        pending = f"regra: {decision.attribute}"
        questions = list(dict.fromkeys([*decision.state.pending_questions, pending]))[-10:]
        state = decision.state.model_copy(update={"pending_questions": questions})
        return TurnResult(render.RULE_UNKNOWN, state)

    def _answer_attribute(self, ctx: TurnContext, decision: Decision) -> TurnResult:
        prop = ctx.catalog.property(decision.property_code or "") if ctx.catalog else None
        answer = self._from_record(ctx, decision, prop) if prop else None
        if answer is not None:
            return TurnResult(render.with_next_step(answer), decision.state)
        # RF09: sem dado → lacuna honesta + pendência no resumo (D080).
        pending = f"{decision.property_code}: {decision.attribute or 'item não identificado'}"
        questions = list(dict.fromkeys([*decision.state.pending_questions, pending]))[-10:]
        state = decision.state.model_copy(update={"pending_questions": questions})
        return TurnResult(render.ATTRIBUTE_UNKNOWN, state)

    @staticmethod
    def _from_record(ctx: TurnContext, decision: Decision, prop: PropertyData) -> str | None:
        """Resposta com o cadastro: o atributo exato (piscina, pet…) e, sem ele, o assunto da
        pergunta (resumo, valores e total mensal, metragem do título, lotação; D080). Lotação
        com número acima do limite responde o limite antes de tudo."""
        topic = render.attribute_topic(decision.attribute, ctx.new_text)
        if topic == "capacity":
            by_topic = render.answer_topic(prop, topic, ctx.new_text, ctx.modalities)
            if by_topic is not None:
                return by_topic
        exact = render.answer_attribute(prop, decision.attribute)
        if exact is not None or render.attribute_spec(decision.attribute) is not None:
            return exact
        return render.answer_topic(prop, topic, ctx.new_text, ctx.modalities)

    def _quote_target(
        self, ctx: TurnContext, decision: Decision, cited: str | None, *, new_dates: bool
    ) -> tuple[PropertyData | None, Stay | None]:
        """Imóvel e estadia da cotação focada (D068): código citado com datas válidas, ou
        recálculo do imóvel em foco quando o cliente muda só a duração ("e se fossem 6
        noites?") ou só as datas numa continuação ("e de 18/01 a 22/01?"). Foco = o ativo ou,
        sem ele, a única opção oferecida (`focus`)."""
        if ctx.catalog is None:
            return None, None
        state = decision.state
        code = cited or focus(state, None)
        nights = nights_from_text(ctx.new_text or "")
        if nights is None and (cited is not None or new_dates):
            stay = stay_from(state)
            if code is None or stay is None:
                return None, None  # faltam datas: o fluxo normal pergunta
            return ctx.catalog.property(code), stay
        # Recálculo pela duração: exige imóvel em foco, entrada vigente e noites ditas na frase.
        if code is None or nights is None or state.slots.check_in is None:
            return None, None
        try:
            stay = Stay(state.slots.check_in, state.slots.check_in + timedelta(days=nights))
        except InvalidStayError:
            return None, None
        return ctx.catalog.property(code), stay

    @staticmethod
    def _ask_dates_for(
        ctx: TurnContext, decision: Decision, cited: str | None
    ) -> TurnResult | None:
        """Preço de um imóvel citado sem período ("qual a diária do AP1371?", ou datas que não
        existem): pergunta as datas com o imóvel em foco, em vez de "confirmo com o corretor"
        (D078, suíte B03/B02). O valor só sai com as datas: nada de diária solta inventada."""
        text = ctx.new_text or ""
        prop = ctx.catalog.property(cited) if ctx.catalog and cited else None
        if (
            prop is None
            or not prop.offers(Modality.TEMPORADA)
            or not _wants_price(text)
            or nights_from_text(text) is not None
            or stay_from(decision.state) is not None
        ):
            return None
        return TurnResult(
            render.QUESTIONS["dates"], with_focus(decision.state, prop.code), focused_quote=True
        )

    @staticmethod
    def _asks_quote(
        ctx: TurnContext, decision: Decision, cited: str | None, *, new_dates: bool,
        new_guests: bool = False,
    ) -> bool:  # fmt: skip
        """O cliente pede valor deste imóvel? Com código citado: pista de preço, noites ditas ou
        as datas na mesma frase. Sem código: noites ditas ou a continuação com datas novas
        (`_follow_up`); uma busca nova com datas não prende o cliente ao imóvel em foco."""
        text = ctx.new_text or ""
        # O atributo que a IA anotou também conta ("valor para 6 pessoas", D078): era preço.
        price = _wants_price(text) or _wants_price(decision.attribute or "")
        # D112: a ficha ("me fala mais da CASA03") com datas já no pedido traz a estimativa.
        price = price or render.attribute_topic(decision.attribute, text) == "details"
        if decision.action is Action.ANSWER_ATTRIBUTE and not price:
            return False  # pergunta de atributo segue a resposta de atributo
        nights = nights_from_text(text) is not None
        if cited is not None:
            return price or nights or new_dates
        return nights or ((new_dates or new_guests) and _follow_up(text))

    def _focused_quote(
        self, ctx: TurnContext, decision: Decision, *, refers_to: str | None = None,
        new_dates: bool = False, new_guests: bool = False,
    ) -> TurnResult | None:  # fmt: skip
        """Cotação determinística por código citado ou recálculo (D068): o valor vem só do
        cálculo — sem cair em "confirmo com o corretor" nem depender de busca genérica que
        esconde a casa citada. `None` quando não é o caso; o fluxo normal continua.

        O código citado vem da decisão ou, numa busca ("quanto fica o AP265 de 05/02 a 13/02?"),
        da extração já resolvida na conversa. Quando a IA não entendeu a frase (passagem de
        esclarecimento), noites ditas com imóvel em foco ainda recalculam; passagens pedidas
        de fato (negociar, visitar, falar com alguém) nunca são desviadas.

        S10: código citado com as datas na mesma frase ("e o AP1096 de 15/01 a 20/01?") cota sem
        palavra de preço; datas novas numa continuação ("e de 18/01 a 22/01?") recotam o imóvel
        em foco. Pergunta de atributo segue a resposta de atributo (`_asks_quote`)."""
        cited = decision.property_code or (
            resolve_reference(decision.state, refers_to) if refers_to else None
        )
        unclear = decision.action is Action.HANDOFF and (
            decision.reason is HandoffReason.CLARIFICATION
            or (decision.reason is HandoffReason.NEGOTIATE and _duration_follow_up(ctx.new_text))
        )
        if (
            ctx.catalog is None
            or decision.state.slots.modality is not Modality.TEMPORADA
            or not (
                decision.action in {Action.ASK, Action.SEARCH, Action.ANSWER_ATTRIBUTE} or unclear
            )
            or not self._asks_quote(
                ctx, decision, cited, new_dates=new_dates, new_guests=new_guests
            )
        ):
            return None
        asked = self._ask_dates_for(ctx, decision, cited)
        if asked is not None:
            return asked
        prop, stay = self._quote_target(ctx, decision, cited, new_dates=new_dates or new_guests)
        if (
            prop is None
            or stay is None
            or not prop.offers(Modality.TEMPORADA)
            # D078: acima da lotação, a busca normal oferece só o que comporta o grupo.
            or _over_capacity(prop, decision.state.slots.guests)
        ):
            return None
        rates = [r for r in ctx.catalog.rates if r.property_code == prop.code]
        calculated = quote(stay, rates)
        if calculated is None:
            return None  # sem tarifa para as noites: segue o fluxo existente (nada de inventar)
        state = with_focus(decision.state, prop.code)
        blocked = any(
            b.property_code == prop.code and b.overlaps(stay.check_in, stay.check_out)
            for b in ctx.catalog.blocks
        )
        if blocked:
            return TurnResult(render.QUOTE_UNAVAILABLE, state, focused_quote=True)
        text = render.with_next_step(
            render.render_quote_card(prop, calculated, stay, confirmed=ctx.data_fresh)
        )
        state = record_offer(state, [prop.code])
        query_json = {
            "modality": str(Modality.TEMPORADA),
            "check_in": stay.check_in.isoformat(),
            "check_out": stay.check_out.isoformat(),
            "guests": decision.state.slots.guests,
            "property_code": prop.code,
            "sort_order": (
                str(decision.state.slots.sort_order) if decision.state.slots.sort_order else None
            ),
        }
        # S05 (D068): o mesmo resultado estruturado da busca, para painel, rastreio e E2E.
        offer = Offer(prop, calculated, over_budget=False, availability_confirmed=ctx.data_fresh)
        outcome = SearchOutcome(offers=(offer,), data_stale=not ctx.data_fresh, over_budget=False)
        return TurnResult(text, state, search_query=query_json, search=outcome, focused_quote=True)

    async def _search(
        self, ctx: TurnContext, state: ConversationState, calls: list[dict[str, Any]]
    ) -> TurnResult:
        stay = stay_from(state)
        if ctx.catalog is None or stay is None or state.slots.guests is None:
            plan = self._handoff_plan(state, HandoffReason.HUMAN, None)
            return TurnResult(render.HANDOFF, state, handoff=plan)
        terms = neighborhood_terms(
            state.slots.neighborhood, profile_cities(ctx.institutional_profile)
        )
        query = SearchQuery(
            stay=stay,
            guests=state.slots.guests,
            required=frozenset(Attribute(a) for a in state.slots.required),
            budget_max_cents=state.slots.budget_max_cents,
            sort_order=state.slots.sort_order,
            neighborhoods=tuple(terms),
            property_type=state.slots.property_type,
        )
        outcome = search(
            query, ctx.catalog.properties, ctx.catalog.rates, ctx.catalog.blocks,
            data_fresh=ctx.data_fresh,
        )  # fmt: skip
        if (terms or query.property_type) and not outcome.offers:
            narrowed = self._none_with_filters(ctx, ctx.catalog, state, query)
            if narrowed is not None:
                return narrowed
        query_json = {
            "modality": str(Modality.TEMPORADA),
            "check_in": stay.check_in.isoformat(),
            "check_out": stay.check_out.isoformat(),
            "guests": query.guests,
            "required": sorted(query.required),
            "budget_max_cents": query.budget_max_cents,
            "data_fresh": ctx.data_fresh,
            "sort_order": str(query.sort_order) if query.sort_order else None,
            "neighborhood": state.slots.neighborhood,
        }
        if not outcome.offers:
            window = render.rates_window(ctx.catalog.rates)
            text = render.NO_RESULTS
            if window is not None and not render.stay_inside(stay, *window):
                # D080: sem tarifa para as datas, diz isso (e o período coberto pela base).
                text = render.no_rates_for_dates(*window)
            return TurnResult(text, state, search_query=query_json, search=outcome)
        state = record_offer(state, [o.property.code for o in outcome.offers])
        cards = render.render_offers(outcome, stay.check_in, stay.check_out)
        notes = render.filter_notes(
            [str(a) for a in outcome.unchecked], unfilterable_in_text(ctx.new_text or "")
        )
        if notes:
            cards = f"{notes}\n\n{cards}"
        opening, closing, validator = await self._phrases(
            ctx, calls, options=len(outcome.offers),
            flags=[str(f) for o in outcome.offers for f in o.quote.flags],
            over_budget=outcome.over_budget, data_stale=outcome.data_stale,
            modality=Modality.TEMPORADA,
            kind=render.kind_term([o.property for o in outcome.offers]),
        )  # fmt: skip
        text = f"{opening}\n\n{cards}\n\n{closing}"
        return TurnResult(text, state, search_query=query_json, search=outcome, validator=validator)

    @staticmethod
    def _none_with_filters(
        ctx: TurnContext, catalog: Catalog, state: ConversationState, query: SearchQuery
    ) -> TurnResult | None:
        """Nada com o tipo e/ou bairro pedidos para as datas e o grupo (D079/D080): diz isso,
        cita o que existe para o mesmo pedido (fato do catálogo) e oferece o corretor; nunca
        lista outro tipo ou bairro sem avisar. Tipo e bairro saem do estado: "pode ser" busca
        em todos."""
        wider = search(
            replace(query, neighborhoods=(), property_type=None), catalog.properties,
            catalog.rates, catalog.blocks, data_fresh=ctx.data_fresh,
        )  # fmt: skip
        if not wider.offers:
            return None  # nada nem sem tipo e bairro: o "não encontrei" de sempre
        groups = render.offer_groups([o.property for o in wider.offers])
        cleared = state.model_copy(update={"slots": state.slots.model_copy(
            update={"neighborhood": None, "property_type": None})})  # fmt: skip
        asked = catalog_name(list(query.neighborhoods), list(catalog.properties))
        place = (asked or state.slots.neighborhood) if query.neighborhoods else None
        kind = render.KIND_TERMS.get(query.property_type) if query.property_type else None
        text = render.none_with_filters(kind, place, groups)
        return TurnResult(text, cleared)

    async def _phrases(
        self, ctx: TurnContext, calls: list[dict[str, Any]], *, options: int, flags: list[str],
        over_budget: bool, data_stale: bool, modality: Modality, kind: str | None = None,
    ) -> tuple[str, str, dict[str, Any]]:  # fmt: skip
        """Duas frases do LLM; validador recusa → tenta mais uma vez → frase fixa (SPEC 3.10)."""
        codes = ctx.catalog.codes if ctx.catalog else frozenset()
        prompt = writer_input(
            tone=ctx.tone, options=options, flags=flags, over_budget=over_budget,
            data_stale=data_stale, modality=str(modality), kind=kind,
        )  # fmt: skip
        rejections: list[list[str]] = []
        for _ in range(MAX_WRITER_ATTEMPTS):
            try:
                response = await self.llm.complete_json(
                    system=WRITER_SYSTEM, user=prompt, schema=WRITER_SCHEMA, max_tokens=300
                )
                calls.append(response.audit("writer"))
            except LLMUnavailableError as exc:
                cap = isinstance(exc, LLMCostCapError)
                rejections.append([COST_CAP if cap else "llm_unavailable"])
                break
            data = loads_object(response.text) or {}
            opening, closing = str(data.get("abertura", "")), str(data.get("fechamento", ""))
            reasons = [
                str(r)
                for phrase in (opening, closing)
                for r in validate_phrase(phrase, property_codes=codes).reasons
            ] + [r for phrase in (opening, closing) for r in render.wrong_kind(phrase, kind)]
            if not reasons:
                return (
                    render.without_greeting(opening),
                    closing.strip(),
                    {"attempts": len(rejections) + 1, "rejections": rejections, "fallback": False},
                )
            rejections.append(sorted(set(reasons)))
        log.info("frases_fixas_usadas", rejections=rejections)
        return (
            render.FALLBACK_OPENING,
            render.FALLBACK_CLOSING,
            {"attempts": len(rejections), "rejections": rejections, "fallback": True},
        )

    @staticmethod
    def _handoff_plan(
        state: ConversationState, reason: HandoffReason, code: str | None
    ) -> HandoffPlan:
        return HandoffPlan(
            reason=str(reason),
            summary={
                "pedido": state.slots.model_dump(mode="json"),
                "casas_oferecidas": state.last_offered,
                "casa_escolhida": code,
                "active_listing_code": state.active_listing_code,
                "pendencias": state.pending_questions,
            },
        )
