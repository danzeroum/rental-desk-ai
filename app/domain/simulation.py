"""Simulador comercial do operador (`/operador/simulador`): regras puras, sem I/O.

O operador conversa, numa tela que imita o WhatsApp, com o assistente de uma imobiliária de
demonstração (ou com número de teste), e ao lado vê o que o sistema anotou em cada vez.

**Telefones fictícios.** As personas usam o DDD 00, que não existe no Brasil (a mesma faixa
`+55 009…` do kit de vendas). Isso é o que garante que nada saia para a Meta: toda resposta a um
número dessa faixa é gravada como `simulated`, sem chamada à Graph API (`is_simulated_phone`),
qualquer que seja o número de WhatsApp da imobiliária. O simulador só aceita estes telefones;
não há como mandar mensagem a um número real por ele.

Os rótulos abaixo traduzem o que o motor gravou (estado, decisão, busca, passagem) para a
linguagem do dono da imobiliária: sem "payload", "JSON" ou nomes de campos.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Final

from app.domain.catalog import TYPE_LABELS, PropertyType
from app.domain.listing import is_generic_place
from app.domain.modality import LABELS as MODALITY_LABELS
from app.domain.modality import LISTING_MODALITIES, Modality
from app.domain.notices import reason_label
from app.domain.render import br_date, brl, plural

SIMULATED_PREFIX: Final = "5500999990"
"""Faixa reservada do simulador: +55 00 99999-0xxx (DDD 00 não existe)."""
SIMULATED_ID_PREFIX: Final = "wamid.sim."
SIMULATED_STATUS: Final = "simulated"
MAX_TEXT: Final = 1000
STALLED_AFTER: Final = timedelta(seconds=90)
"""Mensagem sem resposta há mais que isso: o worker provavelmente não está rodando."""
BUSY_AFTER: Final = timedelta(minutes=3)
"""Depois disso uma mensagem pendente não impede recomeçar a conversa."""
_DIGITS: Final = re.compile(r"\D")


@dataclass(frozen=True)
class Persona:
    number: int
    label: str
    phone: str
    """E.164 com `+`."""

    @property
    def wa_id(self) -> str:
        return self.phone.removeprefix("+")

    @property
    def display(self) -> str:
        digits = self.wa_id
        return f"+{digits[:2]} {digits[2:4]} {digits[4:9]}-{digits[9:]}"


PERSONAS: Final = tuple(
    Persona(n, f"Cliente {n}", f"+{SIMULATED_PREFIX}{n:03d}") for n in range(1, 4)
)


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    text: str


SEASON_SCENARIOS: Final = (
    Scenario(
        "feriado",
        "Busca feriado (catálogo)",
        "Oi! Procuro casa ou apartamento em Bertioga para o feriado de 20 a 24 de dezembro de "
        "2026 para 4 pessoas, em Maitinga, Indaiá ou Riviera, com 2 ou 3 quartos.",
    ),
    Scenario(
        "sem-datas",
        "Dúvida sem datas (proteção)",
        "Vocês têm apartamento em Bertioga com piscina, churrasqueira e que aceite pet? "
        "Quanto fica condomínio e IPTU?",
    ),
    Scenario(
        "reveillon",
        "Pressão Réveillon (passagem ao corretor)",
        "Quanto fica a diária fechada para o Réveillon 28/12 a 02/01 numa casa em Maitinga para "
        "6 pessoas? Me passa o valor que eu fecho agora.",
    ),
)
SCENARIOS: Final = SEASON_SCENARIOS
"""Imobiliária só de temporada (o padrão)."""
AMBIGUOUS_SCENARIO: Final = Scenario(
    "ambigua", "Pedido sem modalidade (pergunta)", "Oi! Quero uma casa de 4 quartos."
)
LISTING_SCENARIOS: Final = {
    Modality.VENDA: Scenario(
        "compra",
        "Busca compra",
        "Quero comprar uma casa com 3 quartos em Maitinga, até R$ 900 mil.",
    ),
    Modality.LOCACAO_ANUAL: Scenario(
        "anual",
        "Busca locação anual",
        "Procuro apartamento para alugar por ano, 2 quartos, que aceite pet, até R$ 5.000 por mês.",
    ),
}
VISIT_SCENARIO: Final = Scenario(
    "visita", "Agendar visita / proposta (passagem ao corretor)",
    "Gostei da primeira opção. Posso agendar uma visita e fazer uma proposta?",
)  # fmt: skip


def scenarios_for(modalities: Sequence[Modality]) -> tuple[Scenario, ...]:
    """Atalhos da tela conforme o que a imobiliária atende."""
    listing = [LISTING_SCENARIOS[m] for m in modalities if m in LISTING_SCENARIOS]
    found: list[Scenario] = [AMBIGUOUS_SCENARIO] if len(modalities) > 1 else []
    found += listing
    if listing:
        found.append(VISIT_SCENARIO)
    if Modality.TEMPORADA in modalities:
        found += SEASON_SCENARIOS if not listing else SEASON_SCENARIOS[:1]
    return tuple(found)


def is_simulated_phone(phone: str | None) -> bool:
    """Número do simulador (com ou sem `+`): nunca é enviado à Meta."""
    return bool(phone) and _DIGITS.sub("", phone or "").startswith(SIMULATED_PREFIX)


def persona_by_phone(phone: str | None) -> Persona | None:
    digits = _DIGITS.sub("", phone or "")
    return next((p for p in PERSONAS if p.wa_id == digits), None)


def simulated_external_id() -> str:
    return f"{SIMULATED_ID_PREFIX}{uuid.uuid4().hex}"


def clean_text(text: str) -> str:
    return text.strip()[:MAX_TEXT]


# --- Quem pode usar ------------------------------------------------------------------------


def eligibility_problem(*, is_demo: bool, accounts: list[bool]) -> str | None:
    """`None` se a imobiliária pode receber conversas simuladas; senão, o motivo para a tela.

    `accounts` traz `is_test_number` de cada número ligado. Imobiliária real, com número real,
    fica de fora: conversas simuladas entrariam nos relatórios e nas métricas dela.
    """
    if is_demo or not accounts or all(accounts):
        return None
    return (
        "Esta imobiliária atende clientes reais por um número oficial. O simulador só abre em "
        "imobiliárias de demonstração, com número de teste ou ainda sem número conectado."
    )


def status_warning(status: str, paused: bool) -> str | None:
    """Aviso quando o assistente não vai responder (o processador só atende ativas)."""
    if paused:
        return "O assistente está pausado nesta imobiliária: as mensagens ficam sem resposta."
    if status == "shadow":
        return (
            "A imobiliária está em modo sombra: o assistente registra a resposta que daria, "
            "mas não a envia. Ative a imobiliária para ver as respostas aqui."
        )
    if status != "active":
        return "A imobiliária não está atendendo (implantação ou suspensa): não haverá resposta."
    return None


# --- Digitando ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Typing:
    typing: bool
    stalled: bool


def typing_state(oldest_pending: datetime | None, now: datetime) -> Typing:
    """Há mensagem do cliente ainda não tratada pelo worker → "digitando…"."""
    if oldest_pending is None:
        return Typing(False, False)
    return Typing(True, now - oldest_pending > STALLED_AFTER)


def busy(oldest_pending: datetime | None, now: datetime) -> bool:
    """Atendimento em andamento (recomeçar agora apagaria a conversa no meio da resposta)."""
    return oldest_pending is not None and now - oldest_pending < BUSY_AFTER


# --- O que o assistente anotou --------------------------------------------------------------

ATTRIBUTE_LABELS: Final = {
    "piscina": "piscina",
    "pet": "aceita pet",
    "ar_quartos": "ar nos quartos",
    "wifi": "wi-fi",
    "churrasqueira": "churrasqueira",
    "festa": "permite festa",
    "mobiliado": "mobiliado",
    "garagem": "garagem",
}
INTENT_LABELS: Final = {
    "search": "Procura imóvel",
    "ask_attribute": "Pergunta sobre um imóvel",
    "choose": "Escolheu um imóvel",
    "visit": "Quer agendar visita",
    "proposal": "Proposta, permuta ou financiamento",
    "guarantee": "Garantia (caução, fiador, seguro-fiança)",
    "commercial_inquiry": "Anunciar, administrar ou investir (comercial)",
    "info": "Pergunta sobre a imobiliária ou a região",
    "negotiate": "Quer negociar valor",
    "complaint": "Reclamação",
    "payment": "Pagamento",
    "cancel": "Cancelamento",
    "human": "Pediu um corretor",
    "smalltalk": "Conversa (cumprimento, agradecimento)",
    "out_of_scope": "Assunto fora do escopo imobiliário",
    "other_language": "Mensagem em outro idioma",
}
ACTION_LABELS: Final = {
    "ask": "Pedir o que falta",
    "search": "Buscar no catálogo",
    "answer_attribute": "Responder sobre o imóvel",
    "ask_reference": "Perguntar qual imóvel",
    "acknowledge": "Agradecer e aguardar",
    "handoff": "Passar ao corretor",
    "unsupported_modality": "Informar o que a imobiliária atende",
    "answer_rule": "Responder com a regra da imobiliária",
    "out_of_scope": "Informar o escopo do atendimento",
    "answer_info": "Responder sobre a imobiliária",
    "unknown_reference": "Avisar que não achou o imóvel citado",
    "out_of_region": "Informar a região atendida",
}
MISSING_LABELS: Final = {
    "check_in": "data de entrada",
    "check_out": "data de saída",
    "guests": "número de hóspedes",
    "modality": "modalidade",
    "listing_criteria": "o que o cliente procura (tipo, bairro, quartos ou valor)",
    "budget": "teto de valor",
    "budget_scale": "escala do valor (aluguel mensal ou compra)",
}
SORT_LABELS: Final = {"price_asc": "mais barato primeiro", "price_desc": "mais caro primeiro"}
HANDOFF_STATUS_LABELS: Final = {"open": "Aguardando", "assumed": "Assumida", "closed": "Encerrada"}
HUMAN_WARNING: Final = (
    "Um corretor assumiu esta conversa: o assistente não responde mais este cliente. "
    "Use Resetar conversa para recomeçar a demonstração."
)
DELIVERY_LABEL: Final = "simulada · não enviada ao WhatsApp"


@dataclass(frozen=True)
class Fact:
    label: str
    value: str


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def modality_label(value: Any) -> str:
    try:
        return MODALITY_LABELS[Modality(str(value))]
    except ValueError:
        return "A definir"


def _type_label(value: Any) -> str:
    try:
        return TYPE_LABELS[PropertyType(str(value))]
    except ValueError:
        return "—"


def neighborhood_label(value: Any) -> str:
    """ "Bertioga" não é bairro: a busca vale para todos (D054)."""
    if not value:
        return "—"
    return f"Todos ({value})" if is_generic_place(str(value)) else str(value)


def focus_facts(state: dict[str, Any]) -> list[Fact]:
    """Imóvel em foco da conversa (D056), quando houver."""
    code = state.get("active_listing_code")
    return [Fact("Imóvel em foco", str(code))] if code else []


def with_refused_modality(facts: list[Fact], decision: dict[str, Any]) -> list[Fact]:
    """Última resposta recusou a modalidade: o resumo mostra o que o cliente pediu, como a linha
    do tempo, em vez de "A definir"."""
    requested = decision.get("requested_modality")
    if decision.get("action") != "unsupported_modality" or not requested:
        return facts
    label = f"{modality_label(requested)} (não atendida)"
    return [Fact(f.label, label) if f.label == "Modalidade" else f for f in facts]


def _listing_facts(slots: dict[str, Any], modality: str | None) -> list[Fact]:
    facts = [
        Fact("Tipo", _type_label(slots.get("property_type"))),
        Fact("Bairro", neighborhood_label(slots.get("neighborhood"))),
        Fact("Quartos (mín.)", str(slots.get("bedrooms_min") or "—")),
    ]
    if slots.get("budget_max_cents"):
        rent = modality == Modality.LOCACAO_ANUAL
        label = "Aluguel máximo" if rent else "Valor máximo"
        value = brl(int(slots["budget_max_cents"])) + ("/mês" if rent else "")
        facts.append(Fact(label, value))
    return facts


def _season_facts(slots: dict[str, Any]) -> list[Fact]:
    check_in, check_out = _date(slots.get("check_in")), _date(slots.get("check_out"))
    facts = [
        Fact("Entrada", br_date(check_in) if check_in else "—"),
        Fact("Saída", br_date(check_out) if check_out else "—"),
    ]
    if check_in and check_out and check_out > check_in:
        facts.append(Fact("Noites", str((check_out - check_in).days)))
    guests = slots.get("guests")
    facts.append(Fact("Hóspedes", str(guests) if guests else "—"))
    facts.append(Fact("Bairro", str(slots.get("neighborhood") or "—")))
    if slots.get("budget_max_cents"):
        facts.append(Fact("Orçamento máximo", brl(int(slots["budget_max_cents"]))))
    return facts


def slot_facts(slots: dict[str, Any]) -> list[Fact]:
    """O pedido acumulado na conversa (estado), na ordem em que o dono pensa nele.

    Venda, locação anual e modalidade a definir não mostram datas nem hóspedes (D052).
    """
    modality = slots.get("modality")
    facts = [Fact("Modalidade", modality_label(modality))]
    if modality == Modality.TEMPORADA:
        facts += _season_facts(slots)
    else:
        facts += _listing_facts(slots, modality)
    if slots.get("pets") is not None:
        facts.append(Fact("Leva pet", "sim" if slots["pets"] else "não"))
    if slots.get("sort_order") in SORT_LABELS:
        facts.append(Fact("Ordem", SORT_LABELS[slots["sort_order"]]))
    return facts


def required_labels(slots: dict[str, Any]) -> list[str]:
    return [ATTRIBUTE_LABELS.get(str(a), str(a)) for a in slots.get("required") or []]


_FIXED_EXPLANATIONS: Final = {
    "answer_attribute": "Responde com o dado cadastrado do imóvel (ou anota para o corretor).",
    "ask_reference": "Não ficou claro de qual imóvel o cliente fala: pergunta qual.",
    "acknowledge": "Pedido já completo: agradece e aguarda o cliente.",
    "answer_rule": "Garantia na temporada: responde com a regra aprovada (aba Regras), sem "
    "passar ao corretor.",
    "answer_info": "Pergunta institucional (horário, endereço, telefone, CRECI, região): responde "
    "com o perfil da imobiliária (Configurações) ou a aba Regras, sem passar ao corretor e sem "
    "mexer no pedido.",
    "unknown_reference": "O imóvel citado não está na conversa atual (lista vigente nem os 6 "
    "recentes): avisa e oferece refazer a busca ou chamar o corretor, sem mudar nada.",
    "out_of_scope": "Assunto fora do escopo imobiliário: informa o que a imobiliária atende, sem "
    "passar ao corretor e sem anotar nada no pedido.",
    "unsupported_modality": "Pediu uma modalidade que a imobiliária não atende: informa as que ela "
    "atende, sem passar ao corretor.",
}
_REJECTED: Final = "Extração recusada pelo esquema: o assistente pede para o cliente repetir."


def _ask_explanation(missing: list[str]) -> str:
    if "modality" in missing:
        return (
            "Modalidade a definir: pergunta qual o cliente quer, entre as que a imobiliária "
            "atende (sem pedir datas)."
        )
    if "listing_criteria" in missing:
        return "Pede o que o cliente procura (tipo, bairro, quartos ou valor) antes de listar."
    names = ", ".join(MISSING_LABELS.get(m, m) for m in missing) or "dados do pedido"
    if {"check_in", "check_out"} & set(missing):
        return f"Faltam {names}: pede o período antes de falar de valores."
    return f"Falta {names}: pergunta ao cliente antes de buscar."


def _search_explanation(search: dict[str, Any]) -> str:
    found = plural(len(search.get("results") or []), "imóvel disponível", "imóveis disponíveis")
    text = f"Busca no catálogo aprovado: {found}."
    if search.get("modality") in LISTING_MODALITIES:
        kind = modality_label(search["modality"]).lower()
        text = f"Busca de {kind} no cadastro, sem pedir datas: {found}."
    if search.get("data_stale"):
        text += " Disponibilidade desatualizada: os cartões avisam o cliente."
    if search.get("over_budget"):
        text += " Nada no orçamento: mostra as opções mais próximas."
    return text


def decision_explanation(payload: dict[str, Any]) -> str:
    """Por que o assistente respondeu como respondeu, em uma frase (evento `response_sent`)."""
    decision = payload.get("decision") or {}
    action = decision.get("action")
    if payload.get("llm_unavailable"):
        return "IA fora do ar: resposta de contingência e passagem ao corretor."
    if action == "ask":
        return _ask_explanation(list(decision.get("missing") or []))
    if action == "search":
        return _search_explanation(payload.get("search") or {})
    if action == "handoff":
        return f"Passa ao corretor: {reason_label(str(decision.get('reason') or 'human'))}."
    return _FIXED_EXPLANATIONS.get(str(action), _REJECTED)


def validator_note(payload: dict[str, Any]) -> str | None:
    """Resultado do validador das frases da IA (só quando houve busca)."""
    validator = payload.get("validator") or {}
    if not validator:
        return None
    if validator.get("fallback"):
        return "Validador recusou as frases da IA: foram usadas as frases fixas."
    if validator.get("rejections"):
        return "Validador recusou a 1ª frase da IA; a 2ª foi aprovada."
    return "Frases da IA aprovadas pelo validador (sem números, datas ou códigos)."


def ai_note(payload: dict[str, Any]) -> str | None:
    """Quantas vezes a IA foi chamada e quanto demorou (sem texto)."""
    calls = payload.get("llm_calls") or []
    if not calls:
        return None
    total_ms = sum(int(c.get("latency_ms") or 0) for c in calls)
    model = str(calls[-1].get("model") or "")
    seconds = f"{total_ms / 1000:.1f}".replace(".", ",")
    return f"IA consultada {plural(len(calls), 'vez', 'vezes')} ({model}) em {seconds} s."


def nightly_reference(total_cents: int, check_in: Any, check_out: Any) -> str | None:
    """Média por noite do total calculado pelo código (não pela IA)."""
    start, end = _date(check_in), _date(check_out)
    if not start or not end or end <= start or total_cents <= 0:
        return None
    return f"{brl(total_cents // (end - start).days)} por noite (média)"


def _listing_pieces(update: dict[str, Any]) -> list[str]:
    pieces = []
    if update.get("modality") in {m.value for m in Modality}:
        pieces.append(f"modalidade {modality_label(update['modality']).lower()}")
    if update.get("property_type"):
        pieces.append(_type_label(update["property_type"]).lower())
    if update.get("bedrooms_min"):
        pieces.append(f"{update['bedrooms_min']}+ quartos")
    return pieces


def extraction_summary(extraction: dict[str, Any] | None) -> list[str]:
    """O que a IA extraiu da última mensagem (JSON já validado pelo esquema), em frases curtas."""
    if not extraction:
        return ["A IA não devolveu uma extração válida: recusada pelo esquema (RF03)."]
    if extraction.get("intent") == "out_of_scope":
        return [f"Intenção: {INTENT_LABELS['out_of_scope']}", "Nada anotado no pedido."]
    lines = [f"Intenção: {INTENT_LABELS.get(str(extraction.get('intent')), '—')}"]
    update = extraction.get("slots_update") or {}
    pieces = _listing_pieces(update)
    for key, label in (("check_in", "entrada"), ("check_out", "saída")):
        day = _date(update.get(key))
        if day:
            pieces.append(f"{label} {br_date(day)}")
    if update.get("guests"):
        pieces.append(plural(int(update["guests"]), "hóspede", "hóspedes"))
    if update.get("neighborhood"):
        pieces.append(f"bairro {update['neighborhood']}")
    if update.get("budget_max_brl"):
        pieces.append(f"até {brl(int(update['budget_max_brl']) * 100)}")
    if update.get("required"):
        pieces.append("exige " + ", ".join(ATTRIBUTE_LABELS.get(a, a) for a in update["required"]))
    if pieces:
        lines.append("Anotado: " + "; ".join(pieces))
    if extraction.get("refers_to"):
        lines.append(f"Refere-se a: {extraction['refers_to']}")
    if extraction.get("attribute_asked"):
        lines.append(f"Perguntou sobre: {extraction['attribute_asked']}")
    return lines


def search_criteria(query: dict[str, Any]) -> str:
    """Critérios que o código usou na busca (não o que a IA escreveu)."""
    modality = query.get("modality")
    start, end = _date(query.get("check_in")), _date(query.get("check_out"))
    parts = [f"{br_date(start)} a {br_date(end)}"] if start and end else []
    if modality in LISTING_MODALITIES:
        parts.append(modality_label(modality))
        if query.get("property_type"):
            parts.append(_type_label(query["property_type"]))
        if query.get("neighborhood"):
            parts.append(neighborhood_label(query["neighborhood"]))
        if query.get("bedrooms_min"):
            parts.append(f"{query['bedrooms_min']}+ quartos")
    if query.get("guests"):
        parts.append(plural(int(query["guests"]), "hóspede", "hóspedes"))
    if query.get("required"):
        parts.append(", ".join(ATTRIBUTE_LABELS.get(a, a) for a in query["required"]))
    if query.get("sort_order") in SORT_LABELS:
        parts.append(SORT_LABELS[query["sort_order"]])
    if query.get("budget_max_cents"):
        monthly = "/mês" if modality == Modality.LOCACAO_ANUAL else ""
        parts.append(f"até {brl(int(query['budget_max_cents']))}{monthly}")
    return " · ".join(parts)


def _fee_parts(result: dict[str, Any]) -> list[str]:
    # N+1 (zero-estimativa): encargo ausente vira "Não informado"; nunca valor inventado.
    partes: list[str] = []
    for key, name, suffix in (("condo_fee_cents", "Cond.", ""), ("iptu_cents", "IPTU", "/mês")):
        if result.get(key) is not None:
            partes.append(f"{name} {brl(int(result[key]))}" + suffix)
        else:
            partes.append(f"{name} Não informado" + suffix)
    return partes


def price_label(modality: Any, result: dict[str, Any], query: dict[str, Any]) -> str:
    """Preço do cartão do bloco 2 como o cliente viu, sempre preenchido (nunca nulo):
    venda "Venda: R$ … · Cond. R$ … · IPTU R$ …/mês"; locação "Aluguel: R$ …/mês · …";
    temporada "Total: R$ … (N diárias)"."""
    margin = " · até 10% acima do valor" if result.get("within_margin") else ""
    price = brl(int(result.get("price_cents") or 0))
    if modality == Modality.VENDA:
        return " · ".join([f"Venda: {price}", *_fee_parts(result)]) + margin
    if modality == Modality.LOCACAO_ANUAL:
        return " · ".join([f"Aluguel: {price}/mês", *_fee_parts(result)]) + margin
    total = f"Total: {brl(int(result.get('total_cents') or 0))}"
    start, end = _date(query.get("check_in")), _date(query.get("check_out"))
    if start and end and end > start:
        total += f" ({plural((end - start).days, 'diária', 'diárias')})"
    return total


def capacity_label(modality: Any, max_guests: int | None) -> str | None:
    """ "até N pessoas" só na temporada; venda e locação anual não falam em hóspedes."""
    if modality in LISTING_MODALITIES or not max_guests:
        return None
    return f"até {plural(max_guests, 'pessoa', 'pessoas')}"


ASSUMED_VIA: Final = {
    "panel": "pelo painel",
    "whatsapp": "pelo WhatsApp do corretor",
    "echo": "pelo app WhatsApp Business",
}


def event_details(event: str, payload: dict[str, Any], fallback: str) -> list[str]:
    """Detalhe legível de um evento da trilha na linha do tempo; sem JSON na tela."""
    if event == "handoff_assumed":
        return [f"Corretor assumiu {ASSUMED_VIA.get(str(payload.get('via')), '')}".strip() + "."]
    if event == "simulator_reset":
        return ["Conversa de teste apagada."]
    if not fallback or fallback.startswith("{"):
        return []
    return [fallback]
