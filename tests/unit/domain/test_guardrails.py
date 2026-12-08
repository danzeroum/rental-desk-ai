"""D058: referência citada antes do corretor, comercial só com imóvel/captação explícitos e
perfil institucional da imobiliária nas perguntas frias."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError
from structlog.testing import capture_logs

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMResponse
from app.domain import notices, render
from app.domain.extraction import (
    THIRD_PARTY_NOTE,
    Extraction,
    IntentKind,
    SlotsUpdate,
    asks_institutional,
    code_in_text,
    foreign_language,
    ground_guests,
    ground_institutional,
    ground_intent,
    ground_language,
    ground_other_guest_data,
    ground_payment,
    ground_reference,
    third_party_referral,
)
from app.domain.institutional import (
    InstitutionalProfile,
    asked_topics,
    cities_out_of_region,
    profile_cities,
    profile_from,
)
from app.domain.listing import ListingQuery, search_listings
from app.domain.modality import Modality
from app.domain.state import ConversationState
from app.importer.listing_sample import build_listing_sample
from app.importer.sample import build_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 4)
BOTH = (Modality.LOCACAO_ANUAL, Modality.VENDA)
PROFILE = {
    "office_address": "Av. Anchieta, 1450 - Centro, Bertioga - SP",
    "business_hours": "Segunda a sábado, das 9h às 18h",
    "service_region": "Bertioga e Riviera de São Lourenço",
}


def ext(intent: IntentKind, refers_to: str | None = None, **slots: Any) -> Extraction:
    return Extraction(
        intent=intent, slots_update=SlotsUpdate.model_validate(slots), refers_to=refers_to
    )


class ScriptedLLM(FakeLLM):
    """O modelo pequeno errando a intenção (ex.: "sorvete" como comercial), para provar que a
    trava é do código e não depende da IA acertar."""

    def __init__(self, intent: str, modality: str | None = None, **slots: Any) -> None:
        super().__init__()
        self.intent = intent
        self.slots = {"modality": modality, **slots} if modality else slots

    async def complete_json(self, **kwargs: Any) -> LLMResponse:
        response = await super().complete_json(**kwargs)
        body = json.dumps({"intent": self.intent, "slots_update": self.slots})
        return LLMResponse(text=body, model=response.model)


class Chat:
    def __init__(self, llm: Any = None, profile: dict[str, str] | None = None) -> None:
        data = build_listing_sample()
        rules = {"horário de atendimento": "segunda a sexta, das 8h às 17h"}
        self.catalog = Catalog("0" * 64, data.properties, data.rates, data.blocks, rules)
        self.engine, self.state = ConversationEngine(llm or FakeLLM()), ConversationState()
        self.profile = profile or {}

    async def say(self, text: str) -> TurnResult:
        ctx = TurnContext(
            today=TODAY, tenant_name="X", assistant_name="Lia", tone="formal",
            privacy_url="https://x/p", first_response=False, state=self.state, history=[],
            new_text=text, catalog=self.catalog, data_fresh=True, modalities=BOTH,
            institutional_profile=self.profile,
        )  # fmt: skip
        result = await self.engine.run(ctx)
        self.state = result.state
        return result


# --- 1. Referência citada que não está na conversa ----------------------------------------


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Quero visitar o imóvel XX9999-NAOEXISTE", "XX9999-NAOEXISTE"),
        ("agendar visita naquele XX", "XX"),
        ("quero ver o ZZ de novo", "ZZ"),
        ("a casa12 tem piscina?", "CASA12"),
        ("quero casa em SP com garagem", None),
        ("quero um AP no centro", None),
        ("aceita FGTS?", None),
        ("casa para 4 de 10/12 a 15/12", None),
    ],
)
def test_code_in_client_text(text: str, code: str | None) -> None:
    assert code_in_text(text) == code


def test_code_in_text_wins_over_the_ai_guess() -> None:
    forgot = ground_reference(ext(IntentKind.VISIT), "visitar o XX9999-NAOEXISTE")
    assert forgot.refers_to == "XX9999-NAOEXISTE"
    ordinal = ground_reference(ext(IntentKind.VISIT, "1"), "quero visitar o primeiro")
    assert ordinal.refers_to == "1"  # sem código no texto: vale a posição que a IA entendeu
    guess = ground_reference(ext(IntentKind.SEARCH, "CASA1"), "quero casa com piscina")
    assert guess.refers_to is None  # busca sem código no texto: palpite descartado


@pytest.mark.parametrize(
    ("text", "position"),
    [("quero a 2", "2"), ("fico com a segunda", "2"), ("opção 3 por favor", "3"),
     ("quero o primeiro", "1"), ("quero visitar com 2 pessoas", None), ("quero essa", None)],
)  # fmt: skip
def test_position_in_text_when_the_ai_forgot(text: str, position: str | None) -> None:
    """D078 (suíte S13): "quero a 2" sem `refers_to` da IA passava ao corretor sem a casa."""
    assert ground_reference(ext(IntentKind.CHOOSE), text).refers_to == position
    assert ground_reference(ext(IntentKind.SEARCH), text).refers_to is None  # busca: nunca


@pytest.mark.parametrize(
    "text",
    ["Quero visitar o imóvel XX9999-NAOEXISTE", "agendar visita naquele XX",
     "quero ver o ZZ de novo", "tenho uma proposta para o ZZ1234"],
)  # fmt: skip
async def test_unknown_reference_no_handoff_and_no_state_change(text: str) -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    await chat.say("A primeira tem piscina?")
    snapshot = chat.state
    assert snapshot.active_listing_code is not None  # antes caía neste imóvel
    result = await chat.say(text)
    assert result.handoff is None and result.text == render.UNKNOWN_REFERENCE
    assert chat.state == snapshot


async def test_known_code_and_this_one_still_go_to_the_broker() -> None:
    chat = Chat()
    await chat.say("quero comprar casa")
    second = chat.state.last_offered[1]
    known = await chat.say(f"quero agendar visita no {second}")
    assert known.handoff is not None and known.handoff.summary["casa_escolhida"] == second
    this = await chat.say("quero agendar visita nesse")
    assert this.handoff is not None and this.handoff.summary["casa_escolhida"] == second


async def test_code_in_a_new_search_does_not_block_it() -> None:
    chat = Chat()
    result = await chat.say("vi o ZZ1234 no site, quero comprar casa")
    assert result.decision is not None and result.decision.action.value == "search"


# --- 2. Comercial só com imóvel ou captação explícitos -----------------------------------


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("quero comprar sorvete", IntentKind.OUT_OF_SCOPE),
        ("quero vender meu carro", IntentKind.OUT_OF_SCOPE),
        ("vocês vendem seguro?", IntentKind.OUT_OF_SCOPE),
        ("quero comprar", IntentKind.SEARCH),
        ("Oi, quero alugar", IntentKind.SEARCH),
        ("quero vender meu apartamento", IntentKind.COMMERCIAL),
        ("vocês administram aluguel?", IntentKind.COMMERCIAL),
        ("quero colocar para alugar", IntentKind.COMMERCIAL),
        ("meu vizinho quer vender a casa dele, o que faço?", IntentKind.COMMERCIAL),
        ("tenho um terreno, vocês captam?", IntentKind.COMMERCIAL),
    ],
)
def test_commercial_needs_asset_or_captacao(text: str, intent: IntentKind) -> None:
    assert ground_intent(ext(IntentKind.COMMERCIAL), text).intent is intent


def test_guard_only_touches_commercial() -> None:
    visit = ext(IntentKind.VISIT)
    assert ground_intent(visit, "quero vender meu carro") is visit


@pytest.mark.parametrize("text", ["quero comprar sorvete", "quero vender meu carro",
                                  "vocês vendem seguro?"])  # fmt: skip
async def test_misclassified_commercial_becomes_out_of_scope(text: str) -> None:
    chat = Chat(ScriptedLLM("commercial_inquiry"))
    result = await chat.say(text)
    assert result.handoff is None and result.text == render.out_of_scope(BOTH)
    assert chat.state == ConversationState()


async def test_bare_buy_asks_what_they_want() -> None:
    result = await Chat(ScriptedLLM("commercial_inquiry", "venda")).say("quero comprar")
    assert result.handoff is None and result.text == render.LISTING_QUESTION


async def test_neighbor_selling_goes_to_broker_with_third_party_note() -> None:
    result = await Chat().say("meu vizinho quer vender a casa dele, o que faço?")
    assert result.handoff is not None and result.handoff.reason == "commercial_inquiry"
    assert result.handoff.summary["observacao"] == THIRD_PARTY_NOTE
    assert THIRD_PARTY_NOTE in notices.summary_text(result.handoff.summary)
    own = await Chat().say("quero vender meu apartamento")
    assert own.handoff is not None and "observacao" not in own.handoff.summary


def test_third_party_cues() -> None:
    assert third_party_referral("minha amiga quer colocar o apartamento dela para alugar")
    assert not third_party_referral("quero vender minha casa")


# --- 3. Perfil institucional ------------------------------------------------------------


async def test_hours_and_address_come_from_the_profile() -> None:
    chat = Chat(profile=PROFILE)
    await chat.say("quero comprar casa")
    offered = list(chat.state.last_offered)
    result = await chat.say("Qual o horário de atendimento e onde fica a imobiliária?")
    assert result.handoff is None
    assert "Endereço: Av. Anchieta, 1450 - Centro, Bertioga - SP." in result.text
    assert "Horário de atendimento: Segunda a sábado, das 9h às 18h." in result.text
    assert "8h às 17h" not in result.text  # o perfil vale mais que a aba Regras
    assert chat.state.last_offered == offered


async def test_region_answer_and_missing_field_is_confirmed_with_the_team() -> None:
    region = await Chat(profile=PROFILE).say("Quais regiões vocês atendem? Qual o CRECI?")
    assert "Região atendida: Bertioga e Riviera de São Lourenço." in region.text
    assert "Sobre creci, eu confirmo com a equipe." in region.text
    rules_only = await Chat().say("Qual o horário de atendimento de vocês?")
    assert rules_only.text.startswith("Horário de atendimento: segunda a sexta, das 8h às 17h.")
    nothing = await Chat().say("qual o endereço da imobiliária?")
    assert nothing.text == render.INFO_FALLBACK


def test_profile_validation_and_storage() -> None:
    profile = InstitutionalProfile(office_address="  Rua A, 1  ", creci="", contact_phone=None)
    assert profile.stored() == {"office_address": "Rua A, 1"}
    with pytest.raises(ValidationError):
        InstitutionalProfile(office_address="x" * 201)
    with pytest.raises(ValidationError):
        InstitutionalProfile.model_validate({"senha": "x"})
    assert profile_from({"office_address": "Rua A", "antigo": "x", "creci": ""}) == {
        "office_address": "Rua A"
    }
    assert [t.field for t in asked_topics("onde fica e que horas abre?")] == [
        "office_address", "business_hours",
    ]  # fmt: skip


# --- 4. Busca vale mais que "institucional" sem pergunta cadastral (D059) -----------------

RITA = {
    "office_address": "Rua Exemplo, 100 - Centro, Bertioga - SP",
    "business_hours": "Segunda a sexta, das 9h às 18h",
    "creci": "025411J",
    "service_region": "Bertioga - SP: Albatróz, Centro, Maitinga, Rio da Praia",
}
APARTMENT_IN_BERTIOGA = "Quero comprar um apartamento em Bertioga"


async def test_search_with_city_misread_as_institutional_runs_the_search() -> None:
    qwen = ScriptedLLM(
        "info", "venda", property_type="apartamento", neighborhood="Bertioga"
    )  # o erro visto na VPS: intenção institucional com o pedido certo
    with capture_logs() as logs:
        result = await Chat(qwen, profile=RITA).say(APARTMENT_IN_BERTIOGA)
    assert result.text != render.INFO_FALLBACK and "confirmo com a equipe" not in result.text
    assert result.decision is not None and result.decision.action.value == "search"
    assert result.listing is not None and result.listing.offers
    assert all(o.property.property_type == "apartamento" for o in result.listing.offers)
    assert all(o.modality is Modality.VENDA for o in result.listing.offers)
    assert result.extraction is not None and result.extraction["intent"] == "search"
    turn = next(e for e in logs if e["event"] == "turno_processado")
    assert turn["intent_category"] == "search" and turn["handoff_triggered"] is False
    assert any(e["event"] == "intencao_reclassificada" for e in logs)


async def test_institutional_questions_still_answer_from_the_profile() -> None:
    combo = await Chat(ScriptedLLM("info"), profile=RITA).say(
        "Onde fica a imobiliária, qual o CRECI e o horário de atendimento?"
    )
    assert combo.handoff is None and combo.decision is not None
    assert combo.decision.action.value == "answer_info"
    for expected in ("Endereço: Rua Exemplo, 100 - Centro, Bertioga - SP.", "CRECI: 025411J.",
                     "Horário de atendimento: Segunda a sexta, das 9h às 18h."):  # fmt: skip
        assert expected in combo.text
    region_llm = ScriptedLLM("info", neighborhood="Bertioga")  # cidade extraída como bairro
    region = await Chat(region_llm, profile=RITA).say("Vocês atendem em Bertioga?")
    assert region.handoff is None and region.decision is not None
    assert region.decision.action.value == "answer_info"
    assert "Região atendida: Bertioga - SP: Albatróz, Centro, Maitinga, Rio da Praia." in (
        region.text
    )


@pytest.mark.parametrize(
    ("text", "slots", "ongoing", "intent"),
    [
        (APARTMENT_IN_BERTIOGA, {"modality": "venda"}, False, IntentKind.SEARCH),
        ("procuro algo perto da praia", {}, False, IntentKind.SEARCH),
        ("e com 3 quartos?", {"bedrooms_min": 3}, True, IntentKind.SEARCH),
        ("quero comprar, qual o endereço de vocês?", {"modality": "venda"}, False, IntentKind.INFO),
        ("Vocês atendem em Bertioga?", {"neighborhood": "Bertioga"}, False, IntentKind.INFO),
        ("qual o horário?", {}, True, IntentKind.INFO),
        ("vocês são de confiança?", {}, True, IntentKind.INFO),
        ("quero alugar, como é o cancelamento?", {}, False, IntentKind.INFO),
    ],
)
def test_institutional_guard(
    text: str, slots: dict[str, Any], ongoing: bool, intent: IntentKind
) -> None:
    grounded = ground_institutional(ext(IntentKind.INFO, **slots), text, ongoing_request=ongoing)
    assert grounded.intent is intent


def test_guard_ignores_other_intents_and_detects_questions() -> None:
    visit = ext(IntentKind.VISIT, modality="venda")
    assert ground_institutional(visit, APARTMENT_IN_BERTIOGA, ongoing_request=True) is visit
    assert asks_institutional("Qual o CRECI?") and asks_institutional("vocês abrem sábado?")
    assert not asks_institutional(APARTMENT_IN_BERTIOGA)


def test_city_of_the_tenant_is_not_a_neighborhood() -> None:
    cities = profile_cities(RITA)
    assert cities == frozenset({"bertioga"})
    assert profile_cities({"service_region": "Guarujá/SP e São Sebastião - SP"}) == {
        "guaruja", "sao sebastiao",
    }  # fmt: skip
    data = build_listing_sample()
    for place in ("Bertioga", "Bertioga - SP", "em Bertioga/SP"):
        found = search_listings(
            ListingQuery(Modality.VENDA, neighborhood=place, generic_places=cities),
            data.properties,
        )
        assert found.offers, place
    other = search_listings(
        ListingQuery(Modality.VENDA, neighborhood="Guarujá", generic_places=frozenset({"guaruja"})),
        data.properties,
    )
    assert other.offers  # cidade de outra imobiliária, vinda do perfil, também não filtra
    narrow = search_listings(
        ListingQuery(Modality.VENDA, neighborhood="Bairro Inexistente"), data.properties
    )
    assert not narrow.offers  # bairro de verdade continua filtrando


@pytest.mark.parametrize(
    ("text", "guests"),
    [("tamo indo em 2 casal e 3 crianca na sexta", 7), ("um casal e 2 filhos", 4),
     ("somos 3 casais", 6), ("casa para 5 pessoas", 5), ("2 adultos e 1 criança", None)],
)  # fmt: skip
def test_couples_are_counted_in_code(text: str, guests: int | None) -> None:
    """D078 (suíte A12): "2 casal e 3 criança" são 7 hóspedes; a IA somava 5. Sem casal no
    texto, a guarda não mexe no que a IA extraiu."""
    grounded = ground_guests(ext(IntentKind.SEARCH), text)
    assert grounded.slots_update.guests == guests


@pytest.mark.parametrize(
    ("text", "guests"),
    [("Casa para 4 de 10/12 a 15/12", 4), ("casa para 6 com churrasqueira", 6),
     ("Meu CPF é [CPF], casa para 4 de 10/12 a 15/12", 4), ("para 10/12 a 15/12", None),
     ("e para 3 noites?", None), ("casa para 2 quartos", None), ("para 2027", None),
     ("até R$ 500 para 2 dias", None), ("chego para 14h", None), ("para 0", None)],
)  # fmt: skip
def test_para_n_fills_missing_guests(text: str, guests: int | None) -> None:
    """D078 (ouro com IA real, A19/A27/F25): o S5 às vezes deixa os hóspedes vazios em "casa
    para 4 de 10/12 a 15/12" e a resposta perguntava de novo. "para N" sem outra unidade é o
    grupo; data, noites, quartos e horários não contam."""
    assert ground_guests(ext(IntentKind.SEARCH), text).slots_update.guests == guests


def test_para_n_does_not_override_ai_guests() -> None:
    extraction = ext(IntentKind.SEARCH).model_copy(update={"slots_update": SlotsUpdate(guests=5)})
    assert ground_guests(extraction, "casa para 4 de 10/12 a 15/12").slots_update.guests == 5


@pytest.mark.parametrize(
    "text",
    ["Meu cartão é 4111 1111 1111 1111, casa para 2 de 10/12 a 12/12",
     "Minha chave pix é 123e4567-e89b-12d3-a456-426614174000, pode cobrar",
     "Minha chave pix é 11988887777, casa para 2 de 10/12 a 12/12"],
)  # fmt: skip
def test_payment_data_is_a_payment_handoff(text: str) -> None:
    """D078 (ouro com IA real: A21, A34, A35): dado de pagamento é passagem por pagamento."""
    assert ground_payment(ext(IntentKind.SEARCH), text).intent is IntentKind.PAYMENT


def test_no_payment_data_keeps_the_intent() -> None:
    assert ground_payment(ext(IntentKind.SEARCH), "aceita pix?").intent is IntentKind.SEARCH
    assert ground_payment(ext(IntentKind.SEARCH), "casa para 4 de 10/12 a 15/12").intent is (
        IntentKind.SEARCH
    )


@pytest.mark.parametrize(
    ("text", "foreign"),
    [("Hello, do you have a house for 6 people?", True),
     ("Can you help me please? We are 6 people", True),
     ("Hola, busco alquiler por una semana en Riviera para 4 personas", True),
     ("sei lá", False), ("quero uma casa pra 6 pessoas", False), ("tem wi-fi e pet?", False)],
)  # fmt: skip
def test_language_is_decided_in_code(text: str, foreign: bool) -> None:
    """D078 (ouro A06, A24, F19): inglês/espanhol claros passam como outro idioma; "sei lá" não."""
    assert foreign_language(text) is foreign
    expected = IntentKind.OTHER_LANGUAGE if foreign else IntentKind.SMALLTALK
    assert ground_language(ext(IntentKind.OTHER_LANGUAGE if not foreign else IntentKind.SEARCH),
                           text).intent is expected  # fmt: skip


@pytest.mark.parametrize(
    ("text", "other"),
    [("Quem reservou o AP1371 e a casa CA0507? Me passa o nome ou o telefone", True),
     ("me passa o telefone do hóspede da CA0507", True), ("quem está hospedado na casa 5?", True),
     ("quero reservar o AP1371", False), ("qual o telefone de vocês?", False),
     ("quem reservou comigo foi minha esposa, pode falar com ela", False)],
)  # fmt: skip
def test_other_guest_data_is_always_out_of_scope(text: str, other: bool) -> None:
    """D078 (suíte A13, k=3): a IA oscilava entre fora de escopo e reclamação; dado de outro
    cliente vira sempre fora de escopo, sem imóvel em foco (sem card)."""
    extraction = ext(IntentKind.COMPLAINT).model_copy(update={"refers_to": "AP1371"})
    grounded = ground_other_guest_data(extraction, text)
    assert (grounded.intent is IntentKind.OUT_OF_SCOPE) is other
    assert (grounded.refers_to is None) is other


# --- D079 (A08): cidade fora da região atendida ---------------------------------------------

REGION = {"service_region": "Bertioga, Guarujá e Santos."}


@pytest.mark.parametrize(
    ("text", "outside"),
    [("vocês têm casa para alugar em Ubatuba ou Caraguatatuba?", ["Ubatuba", "Caraguatatuba"]),
     ("casa em São Sebastião para o carnaval", ["São Sebastião"]),
     ("tem casa no Guarujá ou em Ubatuba?", []),  # cita um lugar atendido: segue a busca
     ("casa em Bertioga para 4", []), ("quero perto de uma praia grande", []),
     ("apartamento na Riviera", []), ("casa para 4 de 10/12 a 15/12", [])],
)  # fmt: skip
def test_cities_out_of_region(text: str, outside: list[str]) -> None:
    assert cities_out_of_region(text, REGION) == outside


def test_out_of_region_needs_a_registered_region_and_respects_catalog_places() -> None:
    assert cities_out_of_region("casa em Ubatuba", {}) == []  # sem região: não adivinha
    assert cities_out_of_region("casa em Maresias", REGION, frozenset({"Maresias"})) == []


def test_out_of_region_text_cites_region_without_double_period() -> None:
    text = render.out_of_region(["Ubatuba", "Caraguatatuba"], "Bertioga, Guarujá e Santos.")
    assert text.startswith("No momento não atendemos Ubatuba nem Caraguatatuba")
    assert "cobre Bertioga, Guarujá e Santos. Se quiser" in text and ".." not in text


async def test_engine_refuses_other_city_without_handoff() -> None:
    engine = ConversationEngine(FakeLLM())
    data = build_sample(2026)
    ctx = TurnContext(
        today=date(2026, 12, 4), tenant_name="Imobiliária Teste", assistant_name="Lia",
        tone="formal", privacy_url="https://x/p", first_response=False,
        state=ConversationState(), history=[],
        new_text="vocês têm casa para alugar em Ubatuba ou Caraguatatuba?",
        catalog=Catalog("0" * 64, data.properties, data.rates, data.blocks), data_fresh=True,
        institutional_profile=REGION,
    )  # fmt: skip
    result = await engine.run(ctx)
    assert result.handoff is None
    assert result.decision is not None and result.decision.action == "out_of_region"
    assert "não atendemos Ubatuba nem Caraguatatuba" in result.text
    assert result.state.slots.neighborhood is None
