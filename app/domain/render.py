"""Textos montados pelo código (Jinja): cards, perguntas, respostas e avisos (RF08).

Valores, datas, códigos e o aviso legal só existem aqui; o LLM nunca os escreve.
Puro: os templates vivem neste módulo, sem leitura de arquivo.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Final

from jinja2 import Environment, StrictUndefined, select_autoescape

from app.domain.catalog import TYPE_LABELS, PropertyData, PropertyType, RateData
from app.domain.institutional import institutional_lines
from app.domain.listing import ListingOffer, ListingOutcome, monthly_total_cents
from app.domain.modality import CLIENT_WORDS, LABELS, Modality, join_options
from app.domain.pricing import Flag, Quote, Stay
from app.domain.privacidade import public_bairro, public_title
from app.domain.search import Offer, SearchOutcome
from app.domain.state import Slots
from app.domain.visit_chat import long_label, slot_label

LEGAL_NOTICE: Final = "Valores estimados e disponibilidade sujeitos à confirmação do corretor."

_env = Environment(
    # Templates em texto puro de WhatsApp: escape de HTML só para arquivos .html/.xml.
    autoescape=select_autoescape(enabled_extensions=("html", "xml"), default_for_string=False),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


def brl(cents: int) -> str:
    """12345678 → "R$ 123.456,78"."""
    reais, centavos = divmod(cents, 100)
    return f"R$ {reais:,}".replace(",", ".") + f",{centavos:02d}"


def br_date(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def plural(count: int, singular: str, plural_form: str) -> str:
    return f"{count} {singular if count == 1 else plural_form}"


_env.filters.update(brl=brl, br_date=br_date)

_CARD = _env.from_string(
    """*{{ titulo }}* ({{ p.code }})
Até {{ p.max_guests }} pessoas{% if bairro %} · {{ bairro }}{% endif %}

{% if pkg and full_package %}
Esta casa só aluga o pacote {{ pkg.name }} completo: {{ pkg.start_date | br_date }} a {{ pkg.end_date | br_date }}, {{ pkg.total_cents | brl }}.
Estimativa com o pacote completo: {{ q.total_cents | brl }}
{% elif pkg %}
Estimativa: {{ q.total_cents | brl }} ({{ nights }}, {{ check_in | br_date }} a {{ check_out | br_date }}), com o pacote {{ pkg.name }}
{% else %}
Estimativa: {{ q.total_cents | brl }} ({{ nights }}, {{ check_in | br_date }} a {{ check_out | br_date }})
{% endif %}
{% if min_nights %}
Mínimo de {{ min_nights }} noites neste período.
{% endif %}
{% if over_budget %}
Acima do orçamento informado.
{% endif %}
{% if not confirmed %}
Disponibilidade a confirmar com o corretor.
{% endif %}
{% if p.photos_url %}
Fotos: {{ p.photos_url }}
{% endif %}"""
)


def render_card(offer: Offer, check_in: date, check_out: date) -> str:
    q = offer.quote
    return _CARD.render(
        p=offer.property,
        titulo=public_title(offer.property),
        bairro=public_bairro(offer.property) or "",
        q=q,
        pkg=q.package,
        full_package=Flag.REQUIRES_FULL_PACKAGE in q.flags,
        min_nights=q.min_nights_required if Flag.BELOW_MIN_NIGHTS in q.flags else None,
        nights=plural(q.nights, "noite", "noites"),
        check_in=check_in,
        check_out=check_out,
        over_budget=offer.over_budget,
        confirmed=offer.availability_confirmed,
    ).strip()


def render_offers(outcome: SearchOutcome, check_in: date, check_out: date) -> str:
    """Cards numerados (o hóspede pode dizer "a segunda") + aviso legal, sempre."""
    blocks = [
        f"{index}) {render_card(offer, check_in, check_out)}"
        for index, offer in enumerate(outcome.offers, start=1)
    ]
    header = []
    if outcome.over_budget:
        header.append("Não encontrei casas dentro do orçamento; estas são as mais próximas:")
    # D079: com o calendário do dia não atualizado, cada card já diz "Disponibilidade a
    # confirmar com o corretor."; o aviso geral sobre a imobiliária saiu (soava como falha).
    return "\n\n".join([*header, *blocks, LEGAL_NOTICE])


_QUOTE_CARD = _env.from_string(
    """*{{ titulo }}* ({{ p.code }})
{{ details }}

{% if pkg %}
Pacote *{{ pkg.name }}*: {{ pkg.start_date | br_date }} a {{ pkg.end_date | br_date }}, {{ pkg.total_cents | brl }}
{% endif %}
Estimativa: {{ q.total_cents | brl }} ({{ nights }}, {{ check_in | br_date }} a {{ check_out | br_date }})
{% if min_nights %}
Mínimo de {{ min_nights }} noites neste período.
{% endif %}
{% if cleaning %}
Taxa de limpeza: {{ cleaning | brl }}.
{% endif %}
{% if not confirmed %}
Disponibilidade a confirmar com o corretor.
{% endif %}
{% if p.photos_url %}
Fotos: {{ p.photos_url }}
{% endif %}"""
)


def render_quote_card(
    prop: PropertyData, quote_: Quote, stay: Stay, *, confirmed: bool = True
) -> str:
    """Card determinístico da cotação por código citado (D068): valores só do cálculo, nome e valor
    do pacote quando houver, taxa de limpeza quando existir e aviso legal sempre. Com as datas
    vencidas (RF13), avisa que a disponibilidade é a confirmar, como o card da busca."""
    details = _listing_details(prop)
    if prop.max_guests is not None:
        capacity = f"Até {prop.max_guests} pessoas"
        details = f"{details} · {capacity}" if details else capacity
    text = _QUOTE_CARD.render(
        p=prop,
        titulo=public_title(prop),
        bairro=public_bairro(prop) or "",
        q=quote_,
        pkg=quote_.package,
        min_nights=quote_.min_nights_required,
        nights=plural(quote_.nights, "noite", "noites"),
        check_in=stay.check_in,
        check_out=stay.check_out,
        cleaning=quote_.cleaning_fee_cents if quote_.cleaning_fee_cents else None,
        details=details,
        confirmed=confirmed,
    ).strip()
    return f"{text}\n\n{LEGAL_NOTICE}"


# --- Venda e locação anual (D052) ----------------------------------------------------

_LISTING_CARD = _env.from_string(
    """*{{ titulo }}* ({{ p.code }})
{{ details }}
{% if venda %}
Valor de venda: {{ o.price_cents | brl }}
{% else %}
Aluguel: {{ o.price_cents | brl }} por mês
{% endif %}
{% if fees %}
{{ fees }}
{% endif %}
{% if total %}
Total mensal estimado: {{ total | brl }}
{% endif %}
{% if o.over_budget %}
Acima do valor informado.
{% elif o.within_margin %}
Até 10% acima do valor informado.
{% endif %}
{% if p.photos_url %}
Fotos: {{ p.photos_url }}
{% endif %}"""
)


def _listing_details(prop: PropertyData) -> str:
    parts = [TYPE_LABELS[prop.property_type]] if prop.property_type else []
    if prop.bedrooms:
        parts.append(plural(prop.bedrooms, "quarto", "quartos"))
    if prop.parking_spots:
        parts.append(plural(prop.parking_spots, "vaga", "vagas"))
    hood = public_bairro(prop)
    if hood:
        parts.append(hood)
    return " · ".join(parts)


def _fees(prop: PropertyData) -> str:
    # Política zero-estimativa: encargo ausente é exibido como "Não informado"; nunca é inventado.
    parts = []
    for label, cents in (("Condomínio", prop.condo_fee_cents), ("IPTU", prop.iptu_cents)):
        if cents is not None:
            parts.append(f"{label}: {brl(cents)} por mês")
        else:
            parts.append(f"{label}: Não informado")
    return " · ".join(parts)


def render_listing_card(offer: ListingOffer) -> str:
    prop = offer.property
    return _LISTING_CARD.render(
        p=prop, titulo=public_title(prop), bairro=public_bairro(prop) or "", o=offer, venda=offer.modality is Modality.VENDA, details=_listing_details(prop),
        fees=_fees(prop), total=monthly_total_cents(offer),
    ).strip()  # fmt: skip


_BRIEF = _env.from_string(
    """*{{ titulo }}* ({{ p.code }})
{% if details %}
{{ details }}
{% endif %}
{% for line in prices %}
{{ line }}
{% endfor %}
{% if p.photos_url %}
Fotos: {{ p.photos_url }}
{% endif %}"""
)
SEASON_PRICE_LINE: Final = "Temporada: o valor depende das datas; o corretor confirma."


def _brief_prices(prop: PropertyData, enabled: Sequence[Modality]) -> list[str]:
    lines = []
    for modality in enabled:
        if not prop.offers(modality):
            continue
        price = prop.price_for(modality)
        if modality is Modality.VENDA and price is not None:
            lines.append(f"Valor de venda: {brl(price)}")
        elif modality is Modality.LOCACAO_ANUAL and price is not None:
            lines.append(f"Aluguel: {brl(price)} por mês")
        elif modality is Modality.TEMPORADA:
            lines.append(SEASON_PRICE_LINE)
    if any(prop.offers(m) for m in enabled if m is not Modality.TEMPORADA) and _fees(prop):
        lines.append(_fees(prop))  # D080: condomínio e IPTU do cadastro no resumo
    total = _monthly_total(prop) if Modality.LOCACAO_ANUAL in enabled else None
    if total is not None:
        lines.append(f"Total mensal estimado: {brl(total)}")
    return lines


def _monthly_total(prop: PropertyData) -> int | None:
    """Aluguel + condomínio + IPTU, só com as três parcelas no cadastro (D052/D080)."""
    parts = (prop.monthly_rent_cents, prop.condo_fee_cents, prop.iptu_cents)
    if not prop.offers(Modality.LOCACAO_ANUAL) or any(p is None for p in parts):
        return None
    return sum(p for p in parts if p is not None)


def render_brief(prop: PropertyData, enabled: Sequence[Modality]) -> str:
    """Imóvel citado pelo código, sem busca antes (D060): título, tipo/bairro e o preço de cada
    modalidade atendida, todos do cadastro aprovado, + aviso legal."""
    card = _BRIEF.render(
        p=prop,
        titulo=public_title(prop),
        details=_listing_details(prop),
        prices=_brief_prices(prop, enabled),
    ).strip()
    return f"{card}\n\n{LEGAL_NOTICE}"


def render_listings(outcome: ListingOutcome) -> str:
    """Cards numerados de venda ou locação anual + aviso legal, sempre."""
    blocks = [
        f"{index}) {render_listing_card(offer)}"
        for index, offer in enumerate(outcome.offers, start=1)
    ]
    header = []
    if outcome.over_budget:
        header.append(
            "Não encontrei imóveis dentro do valor informado; estes são os mais próximos:"
        )
    return "\n\n".join([*header, *blocks, LEGAL_NOTICE])


def ask_modality(enabled: Sequence[Modality]) -> str:
    options = join_options([CLIENT_WORDS[m] for m in enabled])
    return f"Para eu te ajudar melhor: você procura imóvel para {options}?"


def unsupported_modality(requested: Modality, enabled: Sequence[Modality]) -> str:
    """Pediu modalidade que a imobiliária não faz ou em que não tem imóvel cadastrado (D079):
    diz que não há opções na base, o que ela atende e oferece o corretor, sem trocar de
    modalidade nem abrir passagem sozinho."""
    wanted = {Modality.TEMPORADA: "aluguel por temporada", Modality.LOCACAO_ANUAL: "locação anual",
              Modality.VENDA: "compra"}[requested]  # fmt: skip
    works = join_options([LABELS[m].lower() for m in enabled], "e")
    return (
        f"No momento não temos opções de {wanted} na nossa base: atendemos {works}. "
        "Se quiser, me conte o que procura dentro disso, ou peça para falar com um corretor."
    )


_SCOPE_WORDS: Final = {
    Modality.TEMPORADA: "aluguel por temporada", Modality.LOCACAO_ANUAL: "locação anual",
    Modality.VENDA: "compra de imóveis",
}  # fmt: skip


def out_of_scope(enabled: Sequence[Modality]) -> str:
    """Assunto que não é imóvel: diz o que atendemos, sem passar ao corretor (D055)."""
    works = join_options([_SCOPE_WORDS[m] for m in enabled], "e")
    return (
        f"Por aqui eu atendo só assuntos de imóveis: {works}. "
        "Se quiser, me conte o que procura que eu te ajudo."
    )


LISTING_QUESTION: Final = (
    "Que imóvel você procura? Me diga o tipo (casa ou apartamento), o bairro, o número de "
    "quartos ou a faixa de valor."
)
LISTING_NO_RESULTS: Final = (
    "Não encontrei imóveis na nossa base para esse pedido. Se quiser, mude o bairro, o número "
    "de quartos, o tipo ou o valor, ou peça para falar com um corretor."
)


def out_of_region(cities: Sequence[str], service_region: str) -> str:
    """Cidade fora da região atendida (D079, A08): recusa educada citando a região cadastrada,
    sem abrir passagem e com a conversa aberta para um pedido dentro dela."""
    return (
        f"No momento não atendemos {join_options(list(cities), 'nem')}: nosso atendimento cobre "
        f"{service_region.strip().rstrip('.')}. Se quiser, me conte o que procura na nossa região "
        "que eu te mostro as opções."
    )


def filter_notes(unchecked: Sequence[str], unfilterable: Sequence[str]) -> str:
    """Avisos de filtro sem dado no cadastro (D080): o que não filtrou, dito com clareza."""
    notes = []
    if unchecked:
        labels = join_options([ATTRIBUTE_LABELS.get(a, a) for a in unchecked], "e")
        notes.append(
            f"Não consta na ficha destes imóveis se {labels}; não filtrei por isso. Se for "
            "importante, peço para um corretor confirmar."
        )
    if unfilterable:
        notes.append(
            f"O cadastro não tem como filtrar por {join_options(list(unfilterable), 'e')}; os "
            "imóveis abaixo não foram filtrados por isso. Um corretor pode confirmar."
        )
    return "\n".join(notes)


ATTRIBUTE_LABELS: Final = {
    "pet": "aceita animais de estimação", "piscina": "tem piscina", "festa": "permite festas",
    "ar_quartos": "tem ar-condicionado nos quartos", "wifi": "tem wi-fi",
    "churrasqueira": "tem churrasqueira", "mobiliado": "é mobiliado", "garagem": "tem garagem",
}  # fmt: skip


def offer_groups(properties: Sequence[PropertyData]) -> list[str]:
    """ "apartamentos em Riviera de São Lourenço e casas em Centro": tipo e bairros das opções do
    catálogo, agrupados por tipo (sem tipo cadastrado: "opções")."""
    by_kind: dict[str, list[str]] = {}
    for prop in properties:
        hood = public_bairro(prop)
        if not hood:
            continue
        kind = (KIND_TERMS.get(prop.property_type) if prop.property_type else None) or "opções"
        places = by_kind.setdefault(kind, [])
        if hood not in places:
            places.append(hood)
    return [f"{kind} em {join_options(places, 'e')}" for kind, places in by_kind.items()]


def none_with_filters(kind: str | None, neighborhood: str | None, others: Sequence[str]) -> str:
    """Temporada sem opção com o tipo e/ou bairro pedidos (D080): avisa, cita o que existe para
    as mesmas datas e grupo (do catálogo) e oferece o corretor; nunca troca calado."""
    what = kind or "opções"
    where = f" em {neighborhood.strip().rstrip('.')}" if neighborhood else ""
    if others:
        tail = (
            f"Para essas datas e esse grupo tenho {join_options(list(others), 'e')}: se quiser, "
            "eu te mostro. Ou, se preferir, peço para um corretor procurar com você."
        )
    else:
        tail = "Se quiser, mude as datas ou peça para falar com um corretor."
    return f"Não encontrei {what} disponíveis{where} para esse pedido. {tail}"


def none_in_neighborhood(neighborhood: str, others: Sequence[str]) -> str:
    """Temporada sem opção no bairro pedido (D079): avisa, cita os bairros com opção para o
    mesmo pedido (do catálogo) e oferece o corretor, sem listar outro bairro por conta própria."""
    where = neighborhood.strip().rstrip(".") or "esse bairro"
    if others:
        tail = (
            f"Para essas datas e esse grupo tenho opções em {join_options(list(others), 'e')}: "
            "se quiser, eu te mostro. Ou, se preferir, peço para um corretor procurar com você."
        )
    else:
        tail = "Se quiser, mude as datas ou peça para falar com um corretor."
    return f"Não encontrei opções disponíveis em {where} para esse pedido. {tail}"


def listing_no_results(service_region: str | None) -> str:
    """Sem resultados na busca de venda/locação anual (C14/D064): além do texto padrão, cita a
    região atendida cadastrada, sem inventar imóveis nem prometer fora do escopo."""
    if not service_region:
        return LISTING_NO_RESULTS
    return (
        f"{LISTING_NO_RESULTS} Meus atendimentos cobrem {service_region.strip().rstrip('.')}. "
        "Se quiser, me diga outro bairro ou outra faixa dentro dessa área."
    )


PARTIAL_SEARCH_REFINE: Final = "Me diz se prefere compra, locação anual ou temporada, e a faixa de valor, que eu afino a busca."


def partial_search_cards(outcome: ListingOutcome) -> str:
    """Busca com filtro parcial (D064): cabeçalho explicando o critério aplicado, os cards
    normais (já com o aviso legal) e o convite de refino."""
    return "\n\n".join(
        [
            "Encontrei estas opções para o seu pedido:",
            render_listings(outcome),
            PARTIAL_SEARCH_REFINE,
        ]
    )


LISTING_ACKNOWLEDGE: Final = (
    "Fico à disposição! Se algum imóvel interessar, me diga qual, ou peça uma visita. Se quiser "
    "outras opções, é só mudar o bairro, os quartos ou o valor."
)


# --- Tipo dos imóveis na frase da IA (D054) -------------------------------------------

KIND_TERMS: Final = {
    PropertyType.CASA: "casas", PropertyType.APARTAMENTO: "apartamentos",
    PropertyType.TERRENO: "terrenos", PropertyType.COMERCIAL: "imóveis comerciais",
}  # fmt: skip
_OTHER_KIND_WORDS: Final = {
    "casas": re.compile(r"\b(apartamentos?|aptos?|coberturas?|terrenos?)\b"),
    "apartamentos": re.compile(r"\b(casas?|sobrados?|chal[eé]s?|terrenos?)\b"),
    "terrenos": re.compile(r"\b(casas?|apartamentos?|sobrados?)\b"),
    "imóveis comerciais": re.compile(r"\b(casas?|apartamentos?)\b"),
}


def kind_term(properties: Sequence[PropertyData]) -> str | None:
    """Termo para a frase da IA: o tipo comum dos imóveis oferecidos; misturados → "imóveis";
    sem tipo cadastrado (temporada antiga) → `None` (sem restrição)."""
    kinds = {p.property_type for p in properties if p.property_type is not None}
    if not kinds or len(kinds) < len({p.property_type for p in properties}):
        return None  # algum sem tipo: não restringe a frase
    return KIND_TERMS[kinds.pop()] if len(kinds) == 1 else "imóveis"


def wrong_kind(phrase: str, kind: str | None) -> list[str]:
    """Frase que chama apartamento de casa (e vice-versa) é recusada como as demais."""
    pattern = _OTHER_KIND_WORDS.get(kind or "")
    if kind == "imóveis":
        pattern = re.compile(r"\b(casas?|apartamentos?|sobrados?|terrenos?)\b")
    return ["tipo_de_imovel_errado"] if pattern and pattern.search(phrase.lower()) else []


# --- Regras aprovadas da imobiliária (aba Regras) ------------------------------------

RULE_TOPICS: Final = {
    "caução": ("caucao", "garantia", "deposito", "fiador", "seguro"),
    "pet": ("pet", "animal", "animais", "cachorro", "gato"),
    # D078 (suíte A07): perguntas de check-in/out, cancelamento e pagamento vêm da aba Regras
    # (antes "horário de check-in" caía no horário de atendimento da imobiliária).
    "check-in": ("check-in", "checkin", "check in"),
    "check-out": ("check-out", "checkout", "check out"),
    "cancelamento": ("cancelamento", "cancelar"),
    "pagamento": ("pagamento", "formas de pagar", "forma de pagar"),
}
OPERATIONAL_TOPICS: Final = ("check-in", "check-out", "cancelamento", "pagamento")


def operational_rule(rules: Mapping[str, str], question: str | None) -> str | None:
    """Regra operacional da aba Regras citada na pergunta (check-in, check-out, cancelamento,
    pagamento); `None` se a pergunta não cita nenhuma ou a imobiliária não cadastrou."""
    folded = _fold(question or "")
    for topic in OPERATIONAL_TOPICS:
        if any(word in folded for word in RULE_TOPICS[topic]):
            answer = answer_rule(rules, topic)
            if answer is not None:
                return answer
    return None


def answer_rule(rules: Mapping[str, str], topic: str | None) -> str | None:
    """Texto aprovado pela imobiliária para o assunto; `None` sem regra (vira pendência)."""
    words = RULE_TOPICS.get(topic or "", ())
    for key, value in rules.items():
        if any(word in _fold(key) for word in words):
            return f"{key[:1].upper()}{key[1:]}: {value}"
    return None


RULE_UNKNOWN: Final = (
    "Isso não consta nas regras cadastradas pela imobiliária. Se quiser, peço para um corretor "
    "confirmar com você."
)
_RULE_SYNONYMS: Final = {
    "cachorro": "pet", "cachorra": "pet", "cao": "pet", "gato": "pet", "animal": "pet",
    "animais": "pet", "bicho": "pet", "pets": "pet", "deposito": "caucao", "fiador": "caucao",
    "garantia": "caucao", "seguro": "caucao", "taxas": "taxa", "criancas": "crianca",
    "bebes": "bebe", "menores": "menor", "cancelar": "cancelamento", "pagar": "pagamento",
}  # fmt: skip
_RULE_STOP: Final = frozenset({"para", "com", "que", "tem", "uma", "dos", "das", "nos", "nas",
                               "por", "pra", "quando", "consultar", "aplicavel", "extra"})  # fmt: skip


def _rule_words(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", _fold(text))
    return {_RULE_SYNONYMS.get(w, w) for w in words if len(w) >= 3 and w not in _RULE_STOP}  # noqa: PLR2004


def matching_rules(rules: Mapping[str, str], question: str | None) -> list[str]:
    """Regras da aba Regras cujo nome casa com as palavras da pergunta (D080): "taxa extra pra
    pet?" acha `pet_taxa`, não a caução. Só as de maior casamento; vazia se nenhuma casa."""
    asked = _rule_words(question or "")
    scored = [(len(_rule_words(key) & asked), key, value) for key, value in rules.items()]
    best = max((score for score, _, _ in scored), default=0)
    if best == 0:
        return []
    return [f"{key[:1].upper()}{key[1:].replace('_', ' ')}: {value}"
            for score, key, value in scored if score == best]  # fmt: skip


def mentions_rule_topic(question: str | None, topic: str) -> bool:
    folded = _fold(question or "")
    return any(word in folded for word in RULE_TOPICS.get(topic, ()))


# --- Perguntas laterais (D056) ---------------------------------------------------------

COMMERCIAL_HANDOFF: Final = (
    "Trabalhamos com isso, sim! Um corretor vai continuar a conversa com você por aqui."
)
UNKNOWN_REFERENCE: Final = (
    "Não localizei essa referência na conversa atual; quer que eu refaça a busca ou fale com "
    "um corretor?"
)
INFO_FALLBACK: Final = (
    "Essa informação não está no meu cadastro. Se quiser, peço para alguém da equipe confirmar "
    "com você; enquanto isso, sigo com a busca ou agendo uma visita."
)
_BACK_TO_SEARCH: Final = "Se quiser, sigo com a busca ou agendo uma visita."


def answer_info(
    rules: Mapping[str, str], question: str | None, profile: Mapping[str, str] | None = None
) -> str | None:
    """Horário, endereço, telefone, CRECI, região: o perfil institucional da imobiliária, senão o
    texto aprovado da aba Regras (D058); `None` sem nenhum dos dois (resposta curta)."""
    lines, missing = institutional_lines(profile or {}, rules, question or "")
    if not lines:
        return None
    if missing:
        lines.append(f"Sobre {join_options(missing, 'e')}, eu confirmo com a equipe.")
    return " ".join([*lines, _BACK_TO_SEARCH])


# --- Perguntas e respostas fixas -------------------------------------------------

QUESTIONS: Final = {
    "dates": "Para quais datas? Me diga o dia de entrada e o de saída (ex.: 28/12 a 02/01).",
    "check_in": "Qual é o dia de entrada?",
    "check_out": "Qual é o dia de saída?",
    "guests": "Para quantas pessoas, contando as crianças?",
    "budget": (
        "Entendi, vamos achar algo que caiba no seu orçamento. Até quanto você quer pagar? "
        "Me diga o valor que eu refaço a busca."
    ),
}


def ask_budget_scale(value_brl: int) -> str:
    """Valor sem escala nem modalidade (D080): confirma antes de filtrar errado."""
    return (
        f"Só para eu filtrar certo: até {brl(value_brl * 100)} por mês de aluguel, ou até "
        f"{brl(value_brl * 1000 * 100)} para compra?"
    )


PAST_DATES: Final = "Essa data já passou. Pode me dizer as datas de entrada e de saída?"
NO_RESULTS: Final = (
    "Não encontrei casas na nossa base para esse pedido. Se quiser, mude as datas, o número de "
    "pessoas ou os itens que precisa, ou peça para falar com um corretor."
)
PROPERTY_NEXT_STEP: Final = (
    "Quer saber mais alguma coisa deste imóvel? Se ele te interessar, me diga que eu chamo um "
    "corretor."
)
"""D111: resposta sobre um imóvel (atributo, ficha, cotação) sempre termina com o próximo passo."""


def with_next_step(text: str) -> str:
    """Acrescenta o próximo passo quando a resposta não termina em pergunta. No card cotado o
    aviso legal continua sendo a última linha (D068): o próximo passo entra antes dele."""
    body = text.removesuffix(LEGAL_NOTICE).rstrip()
    if body.endswith("?"):
        return text
    if body != text.rstrip():
        return f"{body}\n\n{PROPERTY_NEXT_STEP}\n\n{LEGAL_NOTICE}"
    return f"{text}\n\n{PROPERTY_NEXT_STEP}"


ATTRIBUTE_UNKNOWN: Final = (
    "Essa informação não consta na ficha do imóvel. Se quiser, peço para um corretor confirmar "
    "com você."
)
"""D080: lacuna honesta. Antes, "vou confirmar com o corretor" prometia uma passagem que não
abria; agora a pendência fica no resumo e o cliente decide se quer o corretor."""


def capacity_exceeded(code: str, max_guests: int) -> str:
    """Imóvel citado não comporta o grupo (D078): a lotação vem do cadastro."""
    return f"O {code} acomoda até {plural(max_guests, 'pessoa', 'pessoas')}, então não dá para esse grupo."


QUOTE_UNAVAILABLE: Final = (
    "Esse imóvel já está reservado nessas datas. Quer que eu veja outra opção parecida "
    "ou outro período?"
)
NEED_REFERENCE: Final = (
    "De qual imóvel você está falando? Pode me dizer o número da opção ou o código."
)
NOTHING_SHOWN: Final = (
    "Ainda não te mostrei nenhum imóvel nesta conversa. Me conte o que procura (tipo, bairro, "
    "quartos, valor ou datas) que eu busco agora."
)
"""D080: pergunta sobre "a primeira", "esse", "aquele anúncio" sem lista na conversa."""


def budget_recall(budget_cents: int | None) -> str:
    """ "Mantenho o orçamento até quanto?" (D080, R8): o teto que o cliente disse, ou nenhum."""
    if budget_cents is None:
        return (
            "Você ainda não me disse um valor máximo nesta conversa. Até quanto quer pagar? "
            "Eu refaço a busca com esse teto."
        )
    return f"O teto que você me passou é {brl(budget_cents)}. Quer manter ou mudar?"


HANDOFF: Final = (
    "Vou passar sua conversa para um corretor, que continua o atendimento por aqui. "
    "Já deixei anotado o que você pediu."
)
OTHER_LANGUAGE: Final = (
    "Olá! Sou um assistente virtual e, por enquanto, atendo só em português. Um corretor vai "
    "continuar a conversa com você.\n\n"
    "Hello! I am a virtual assistant and I can only reply in Portuguese for now. "
    "A broker will continue this conversation with you."
)
CONTINGENCY: Final = "Recebemos sua mensagem; um corretor responde em breve."
"""SPEC, seção 7, item 10: provedor de IA fora do ar."""
AUDIO_NOT_UNDERSTOOD: Final = (
    "Por aqui eu ainda não consigo ouvir áudios 🙂 Me escreve por favor o que você procura "
    "— ou digite 'menu' para ver as opções."
)
FALLBACK_OPENING: Final = "Separei estas opções para você:"
FALLBACK_CLOSING: Final = "Se alguma interessar, me diga qual que eu chamo um corretor."
ACKNOWLEDGE: Final = (
    "Fico à disposição! Se alguma casa interessar, me diga qual. Se quiser outras opções, "
    "é só mudar as datas, o número de pessoas ou o que precisa."
)


def question_for(missing: Sequence[str]) -> str:
    if "check_in" in missing and "check_out" in missing:
        first = QUESTIONS["dates"]
    else:
        first = QUESTIONS[missing[0]]
    if "guests" in missing and first != QUESTIONS["guests"]:
        return f"{first} E para quantas pessoas?"
    return first


def intro(assistant_name: str, tenant_name: str, privacy_url: str) -> str:
    """RF02: toda primeira resposta se identifica como assistente virtual e traz o aviso."""
    name = assistant_name.strip()
    who = (
        f"o assistente virtual da {tenant_name}"
        if not name or _fold(name).startswith("assistente")
        else f"{name}, assistente virtual da {tenant_name}"
    )
    return f"Olá! Sou {who}. Aviso de privacidade: {privacy_url}"


START_WELCOME: Final = "Me conte o que você procura que eu te ajudo."
"""Resposta ao `/start` do Telegram (D062): sem IA e sem mexer no pedido. Na 1ª resposta vem
depois da apresentação com o aviso de privacidade."""
START_AGAIN: Final = f"Olá! {START_WELCOME}"

RESET_CONFIRMED: Final = "Conversa reiniciada. Pode mandar a próxima simulação!"
"""Confirmação do `/reset` (D065): texto fixo, zero IA, para demos e testes no celular."""


REACTION_RECONDUCT: Final = "Qual dessas opções te interessou? Digite o número para saber mais."
"""Recondução para reação curta (C34) quando já há lista ativa ou imóvel em foco — sem abrir
corretor e sem mexer no estado."""
REACTION_NO_LIST: Final = (
    "Me conte o que você procura que eu te ajudo. Se quiser ver as opções, digite 'menu'."
)

MENU_INVALID: Final = "Desculpa, essa opção não existe. {menu}"
MENU_SEARCH_HINT: Final = (
    "Perfeito! Me diga o tipo de imóvel, o bairro e a faixa de valor que eu busco para você."
)
MENU_DETAILS_ASK: Final = (
    "Claro! Me diga qual imóvel você quer conhecer melhor "
    "(o nome dele ou a posição na lista que enviei)."
)
REMEMBERED_NONE: Final = (
    "Ainda não mostrei opções nesta conversa. Me conte o que procura que eu busco."
)


def institutional_summary(profile: Mapping[str, str], rules: Mapping[str, str]) -> str:
    """Resumo institucional completo (D064, opção 9): endereço, horário, telefone, CRECI e região,
    um por linha — só o que existe no cadastro/regras; nada inventado."""
    # Pergunta canônica: traz uma cue de cada tópico para montar tudo o que existe no cadastro.
    question = "endereço horário telefone creci região atendida"
    lines, _ = institutional_lines(profile, rules, question)
    if not lines:
        return INFO_FALLBACK
    return "\n".join(lines)


# --- Atributos da casa -------------------------------------------------------------


@dataclass(frozen=True)
class AttributeSpec:
    field: str
    label: str
    kind: str  # "bool" | "count" | "meters" | "money" | "monthly" | "link"


ATTRIBUTES: Final[dict[str, AttributeSpec]] = {
    "piscina": AttributeSpec("has_pool", "piscina", "bool"),
    "pet": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "animal": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "cachorro": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "aceita pet": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "aceita pets": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "aceita animais": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "aceita cachorro": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "festa": AttributeSpec("allows_parties", "permite festas", "bool"),
    "ar_quartos": AttributeSpec("ac_in_bedrooms", "ar-condicionado nos quartos", "bool"),
    "ar condicionado": AttributeSpec("ac_in_bedrooms", "ar-condicionado nos quartos", "bool"),
    "ar-condicionado": AttributeSpec("ac_in_bedrooms", "ar-condicionado nos quartos", "bool"),
    "wifi": AttributeSpec("has_wifi", "wi-fi", "bool"),
    "wi-fi": AttributeSpec("has_wifi", "wi-fi", "bool"),
    "internet": AttributeSpec("has_wifi", "wi-fi", "bool"),
    "churrasqueira": AttributeSpec("has_barbecue", "churrasqueira", "bool"),
    "quartos": AttributeSpec("bedrooms", "quartos", "count"),
    "suites": AttributeSpec("suites", "suítes", "count"),
    "banheiros": AttributeSpec("bathrooms", "banheiros", "count"),
    "vagas": AttributeSpec("parking_spots", "vagas de garagem", "count"),
    "garagem": AttributeSpec("parking_spots", "vagas de garagem", "count"),
    "praia": AttributeSpec("beach_distance_m", "distância até a praia", "meters"),
    "distancia da praia": AttributeSpec("beach_distance_m", "distância até a praia", "meters"),
    "proximidade da praia": AttributeSpec("beach_distance_m", "distância até a praia", "meters"),
    "perto da praia": AttributeSpec("beach_distance_m", "distância até a praia", "meters"),
    "distancia ate a praia": AttributeSpec("beach_distance_m", "distância até a praia", "meters"),
    "capacidade": AttributeSpec("max_guests", "capacidade", "count"),
    "capacidade maxima": AttributeSpec("max_guests", "capacidade", "count"),
    "capacidade de pessoas": AttributeSpec("max_guests", "capacidade", "count"),
    "numero de pessoas": AttributeSpec("max_guests", "capacidade", "count"),
    "quantas pessoas": AttributeSpec("max_guests", "capacidade", "count"),
    "mobiliado": AttributeSpec("furnished", "mobiliado", "bool"),
    "mobilia": AttributeSpec("furnished", "mobiliado", "bool"),
    "condominio": AttributeSpec("condo_fee_cents", "condomínio", "monthly"),
    "iptu": AttributeSpec("iptu_cents", "IPTU", "monthly"),
    "aluguel": AttributeSpec("monthly_rent_cents", "aluguel", "monthly"),
    "valor de venda": AttributeSpec("sale_price_cents", "valor de venda", "money"),
    "preco de venda": AttributeSpec("sale_price_cents", "valor de venda", "money"),
    "fotos": AttributeSpec("photos_url", "fotos", "link"),
    "foto": AttributeSpec("photos_url", "fotos", "link"),
    "link": AttributeSpec("photos_url", "fotos", "link"),
    "imagens": AttributeSpec("photos_url", "fotos", "link"),
    "video": AttributeSpec("photos_url", "fotos", "link"),
}


def fold_text(text: str) -> str:
    """Minúsculas sem acento, para comparar palavras do cliente."""
    return _fold(text)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower().replace("_", " "))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


_FOLDED: Final = {_fold(key): spec for key, spec in ATTRIBUTES.items()}


def attribute_spec(asked: str | None) -> AttributeSpec | None:
    """Só casa nomes exatos: "piscina aquecida" NÃO é "piscina" (RF09: vira pendência)."""
    return _FOLDED.get(_fold(asked)) if asked else None


def _count_answer(subject: str, spec: AttributeSpec, value: object) -> str:
    if spec.field == "max_guests":
        return f"{subject} recebe até {value} pessoas."
    return f"{subject} tem {value} {spec.label}."


_ANSWERS: Final[dict[str, Callable[[str, AttributeSpec, Any], str]]] = {
    "bool": lambda subject, spec, v: f"{subject}: {spec.label}, {'sim' if v else 'não'}.",
    "count": _count_answer,
    "meters": lambda subject, _spec, v: f"{subject} fica a {v} metros da praia.",
    "money": lambda subject, spec, v: f"{subject}: {spec.label} {brl(v)}.",
    "monthly": lambda subject, spec, v: f"{subject}: {spec.label} {brl(v)} por mês.",
    "link": lambda subject, _spec, v: f"Fotos de *{subject}*: {v}",
}


def answer_attribute(prop: PropertyData, asked: str | None) -> str | None:
    """Resposta montada só com o dado da planilha; `None` quando o dado não existe (RF09)."""
    spec = attribute_spec(asked)
    if spec is None:
        return None
    value = getattr(prop, spec.field)
    if value is None:
        return None
    subject = (
        f"{public_title(prop)} ({prop.code})"  # sem artigo: o título pode ser "Sobrado", "Chalé"…
    )
    return _ANSWERS[spec.kind](subject, spec, value)


_GREETING: Final = re.compile(
    r"^\s*(?:ol[aá]|oi|bom dia|boa tarde|boa noite|seja bem[- ]vind[oa])\b[^.!?\n]*?[!,.]?\s*",
    re.IGNORECASE,
)


def without_greeting(phrase: str) -> str:
    """Tira o "Olá!" do começo da frase da IA (D079): a apresentação da 1ª resposta já
    cumprimenta, e no meio da conversa o cumprimento repetido soa como recomeço."""
    rest = _GREETING.sub("", phrase, count=1).strip()
    if not rest or rest == phrase.strip():
        return phrase.strip()
    return rest[:1].upper() + rest[1:]


# --- Assuntos do imóvel com dado no cadastro (D080) -----------------------------------------

_AREA: Final = re.compile(r"(\d{1,5}(?:[.,]\d{1,2})?)\s*(?:m²|m2\b|metros? quadrados?)", re.I)
_TOPIC_CUES: Final = {
    "capacity": ("capacidade", "quantas pessoas", "limite de hosped", "limite dela", "limite dele",
                 "cabe", "cabem", "aguenta", "comporta", "lotacao", "acomoda"),
    "area": ("metro", "metragem", "m2", "m²", "tamanho", "area construida", "area util"),
    "prices": ("valor", "preco", "quanto", "aluguel", "condominio", "iptu", "total", "mensal",
               "por mes", "custa", "custo"),
    "details": ("detalhe", "me fala mais", "fala mais", "resumo", "ficha", "mais informac",
                "tudo que", "sobre ele", "sobre ela", "sobre esse", "sobre essa", "conta mais"),
}  # fmt: skip
_GUESTS_ASKED: Final = re.compile(r"\b(\d{1,3})\s*(?:pessoas?|hospedes?|adultos?)?\b")


def attribute_topic(asked: str | None, text: str | None) -> str | None:
    """Assunto da pergunta sobre o imóvel, lido do texto do cliente e do atributo anotado."""
    folded = _fold(f"{asked or ''} {text or ''}")
    for topic, cues in _TOPIC_CUES.items():
        if any(cue in folded for cue in cues):
            return topic
    return None


def area_from_title(prop: PropertyData) -> str | None:
    """Metragem escrita no título do anúncio ("Apartamento de 73 m²"), nunca estimada."""
    match = _AREA.search(prop.title)
    return f"{match.group(1)} m²" if match else None


def _capacity_answer(prop: PropertyData, text: str | None) -> str | None:
    if prop.max_guests is None:
        return None
    asked = [int(n) for n in _GUESTS_ASKED.findall(_fold(text or ""))]
    if any(n > prop.max_guests for n in asked):
        return (
            f"{capacity_exceeded(prop.code, prop.max_guests)} A lotação vem do cadastro do "
            "imóvel e não dá para passar dela. Se quiser, procuro opções para o seu grupo."
        )
    return f"{public_title(prop)} ({prop.code}) recebe até {plural(prop.max_guests, 'pessoa', 'pessoas')}."


def _area_answer(prop: PropertyData) -> str | None:
    area = area_from_title(prop)
    return f"Pelo anúncio, {public_title(prop)} ({prop.code}) tem {area}." if area else None


def _prices_answer(prop: PropertyData, enabled: Sequence[Modality]) -> str | None:
    lines = [line for line in _brief_prices(prop, enabled) if line != SEASON_PRICE_LINE]
    return "\n".join([f"*{public_title(prop)}* ({prop.code})", *lines]) if lines else None


def answer_topic(
    prop: PropertyData, topic: str | None, text: str | None, enabled: Sequence[Modality]
) -> str | None:
    """Resposta montada só com o cadastro (D080): resumo, valores, metragem do título e lotação.
    `None` quando o cadastro não tem o dado (vira lacuna honesta)."""
    answers: dict[str, Callable[[], str | None]] = {
        "capacity": lambda: _capacity_answer(prop, text),
        "area": lambda: _area_answer(prop),
        "prices": lambda: _prices_answer(prop, enabled),
        "details": lambda: render_brief(prop, enabled),
    }
    return answers[topic]() if topic in answers else None


_WEEKDAYS: Final = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")


def stay_echo(check_in: date, check_out: date) -> str:
    """Datas por extenso para o cliente conferir (D080): "Anotei de quinta, 10/12/2026, a
    domingo, 13/12/2026 (3 noites)." Só do estado resolvido em código."""
    nights = (check_out - check_in).days
    return (
        f"Anotei de {_WEEKDAYS[check_in.weekday()]}, {br_date(check_in)}, a "
        f"{_WEEKDAYS[check_out.weekday()]}, {br_date(check_out)} "
        f"({plural(nights, 'noite', 'noites')})."
    )


# --- Conversa que não é pedido de imóvel (D080) ---------------------------------------------


def about_me(tenant_name: str) -> str:
    """Natureza do assistente e a fronteira "resolvo x passo ao corretor" (Lei 6.530)."""
    return (
        f"Sou o assistente virtual da {tenant_name}, não uma pessoa. Busco imóveis no cadastro da "
        "imobiliária e mostro valores, fotos e regras cadastradas. Visitas, propostas, "
        "negociação, reservas, pagamentos e documentos ficam com um corretor, que responde por "
        "aqui mesmo. Quer que eu chame um corretor?"
    )


GOODBYE: Final = "Combinado! Quando quiser retomar, é só mandar mensagem por aqui. Até breve!"
THANKS: Final = "Imagina! Se precisar de mais alguma coisa, é só me chamar por aqui."
EMPATHY: Final = "Entendo, e vou fazer o possível para te ajudar a achar uma boa opção."
NO_REMINDER: Final = (
    "Por aqui eu não consigo agendar lembretes nem avisos automáticos. Quando quiser, é só voltar "
    "a falar comigo, ou posso pedir para um corretor te acompanhar."
)
NO_HOLD: Final = (
    "Não consigo segurar nem bloquear um imóvel pelo chat: a reserva é feita com um corretor. "
    "Quer que eu chame um corretor?"
)
ERASURE_REQUEST: Final = (
    "Anotei seu pedido de exclusão dos seus dados (LGPD). Quem faz a exclusão é a equipe da "
    "imobiliária, pelo canal oficial; um corretor vai confirmar com você por aqui."
)
ERASURE_NOTE: Final = "pedido de exclusão de dados (LGPD)"
PRIVACY_REFUSAL: Final = (
    "Não posso passar dados de outras pessoas (proprietários, funcionários, vizinhos ou outros "
    "clientes): são informações pessoais protegidas pela LGPD. O contato com o proprietário é "
    "sempre pelo corretor."
)
ADDRESS_POLICY: Final = (
    "O endereço completo do imóvel eu não passo por aqui: a visita é marcada com um corretor, "
    "que acompanha e informa o local. Quer que eu peça o agendamento?"
)
HANDOFF_FOLLOW_UP: Final = (
    "Seu pedido já está com a nossa equipe, e um corretor responde por aqui assim que assumir. "
    "Enquanto isso, posso tirar dúvidas sobre os imóveis."
)


CALLBACK_REQUEST: Final = (
    "Por este chat, o corretor não consegue chamar você depois. Para ele continuar o "
    "atendimento, me informe um WhatsApp ou telefone com DDD; o número fica com a equipe da "
    "imobiliária só para esse retorno."
)
"""D083: passagem no chat do site e no Telegram (sem retorno pela própria conversa)."""
CALLBACK_REQUEST_EN: Final = (
    "To have a broker contact you, please share a WhatsApp or phone number (with area code)."
)
CALLBACK_KNOWN: Final = "O corretor vai falar com você pelo número que você informou."
CALLBACK_THANKS: Final = (
    "Obrigado! Passei seu contato ao corretor, que vai falar com você por esse número. Ele fica "
    "guardado só para esse retorno."
)
CALLBACK_INVALID: Final = (
    "Não reconheci esse número. Pode mandar com DDD, por exemplo (11) 98888-7777?"
)
CALLBACK_DECLINED: Final = (
    "Tudo bem, não precisa. Sem um contato, o corretor não consegue retornar a você; se mudar de "
    "ideia, é só mandar o número aqui."
)


def handoff_follow_up(brokers_back: str | None) -> str:
    """Cliente que continua falando com a passagem já aberta (D080): sem repetir o plantão."""
    if brokers_back:
        return (
            f"Seu pedido já está na fila do corretor, que volta a atender {brokers_back}. "
            "Enquanto isso, posso tirar dúvidas sobre os imóveis."
        )
    return HANDOFF_FOLLOW_UP


def official_contact(profile: Mapping[str, str]) -> str:
    phone = (profile.get("contact_phone") or "").strip()
    return f" Nosso contato oficial é {phone}." if phone else ""


UNKNOWN_COMMAND: Final = (
    "Por aqui não uso comandos. Me conte o que você procura (tipo de imóvel, bairro, datas ou "
    "valor) que eu te ajudo."
)
"""D080: "/reset" e outros comandos fora do Telegram autorizado, sem passar pela IA."""


def rates_window(rates: Sequence[RateData]) -> tuple[date, date] | None:
    """Primeira noite e dia de saída máximo cobertos pelas tarifas da base."""
    if not rates:
        return None
    return min(r.start_date for r in rates), max(r.end_date for r in rates)


def stay_inside(stay: Stay, first_night: date, last_checkout: date) -> bool:
    return first_night <= stay.check_in and stay.check_out <= last_checkout


def no_rates_for_dates(first_night: date, last_checkout: date) -> str:
    """Estadia fora dos períodos com tarifa (D080, L3/L6/L13): diz o motivo e o período da base,
    sem inventar valor nem prometer data não operada."""
    return (
        "Ainda não temos valores cadastrados para essas datas. Na nossa base, as tarifas de "
        f"temporada vão de {br_date(first_night)} a {br_date(last_checkout)}. Se quiser, me "
        "diga outras datas nesse período, ou peça para falar com um corretor."
    )


CLARIFICATION_HANDOFF: Final = (
    "Não consegui entender o que você precisa depois de algumas tentativas, então encerrei o "
    "atendimento automático desta conversa e passei para um corretor, que continua por aqui."
)
"""D080: passagem por tentativas sem avanço diz o motivo (antes: texto genérico de plantão)."""


def clarification_handoff(brokers_back: str | None) -> str:
    if brokers_back:
        return (
            "Não consegui entender o que você precisa depois de algumas tentativas, então passei "
            f"a conversa para um corretor, que volta a atender {brokers_back} e continua por aqui."
        )
    return CLARIFICATION_HANDOFF


NOISE: Final = (
    "Não consegui entender a última mensagem. Me conta o que você procura, ou o que quer ajustar "
    "na busca, que eu continuo de onde paramos."
)
"""D080: ruído de teclado; responde sem IA e sem mexer no pedido já montado."""


NO_INVENT: Final = (
    "Combinado: eu só informo o que está no cadastro da imobiliária. O que não constar, eu te "
    "digo que não consta, e um corretor pode confirmar."
)


def pending_status(handoff_open: bool, pending: Sequence[str]) -> str:
    """ "Ficou alguma promessa pendente?" (D080, S17): só o que o estado e a passagem dizem."""
    if handoff_open:
        return (
            "Seu pedido está com um corretor, que responde por aqui. Da minha parte, não fiz "
            "reserva nem prometi valor ou condição."
        )
    if pending:
        items = join_options(list(pending), "e")
        return (
            f"Ficou anotado para um corretor confirmar: {items}. Se quiser, eu chamo um corretor."
        )
    return (
        "Não ficou nada pendente comigo: não abri pedido para corretor nem fiz reserva nesta "
        "conversa."
    )


def filters_echo(slots: Slots) -> str:
    """Filtros já anotados quando ainda falta a modalidade (D080, S12): cada edição ("com
    piscina", "sem bairro") é reconhecida em vez de repetir só a pergunta. Vazio sem filtro."""
    parts: list[str] = []
    kind = KIND_TERMS.get(slots.property_type) if slots.property_type else None
    head = kind or (
        "imóveis" if (slots.neighborhood or slots.bedrooms_min or slots.required) else ""
    )
    if not head and slots.budget_max_cents is None:
        return ""
    parts.append(head or "imóveis")
    if slots.neighborhood:
        parts.append(f"em {slots.neighborhood}")
    if slots.bedrooms_min:
        parts.append(f"com {plural(slots.bedrooms_min, 'quarto', 'quartos')} ou mais")
    labels = [ATTRIBUTE_LABELS.get(str(a), str(a)) for a in slots.required]
    if labels:
        parts.append(f"que {join_options(labels, 'e')}")
    if slots.budget_max_cents is not None:
        parts.append(f"até {brl(slots.budget_max_cents)}")
    return f"Anotei: {' '.join(parts)}. "


# --- Agenda de visitas (D085, etapa 3): só template, horários vindos da agenda -------------


def visit_offer(code: str | None, name: str | None, starts: Sequence[datetime]) -> str:
    """Oferta numerada; o número é o que o cliente responde."""
    head = (
        f"Tenho estes horários para visitar *{name}* ({code}):" if code and name
        else f"Tenho estes horários para visitar o {code}:" if code
        else "Tenho estes horários para a visita:"
    )  # fmt: skip
    lines = "\n".join(f"{i}) {slot_label(start)}" for i, start in enumerate(starts, 1))
    return (
        f"{head}\n{lines}\n\nQual prefere? Responda com o número. A visita só vale depois da "
        "confirmação do corretor."
    )


VISIT_TAKEN: Final = "Esse horário acabou de ser ocupado."


def visit_held(code: str | None, start: datetime) -> str:
    where = f" ao {code}" if code else ""
    return (
        f"Pré-agendei sua visita{where} para {long_label(start)}. Um corretor confirma em "
        "seguida; a visita só vale depois dessa confirmação."
    )


def visit_choice_unclear(count: int) -> str:
    options = ", ".join(str(i) for i in range(1, count)) + f" ou {count}" if count > 1 else "1"
    return f"Não consegui identificar o horário. Responda com o número da opção ({options})."


VISIT_NO_SLOTS: Final = (
    "Não tenho outros horários livres nos próximos dias. Vou passar sua conversa para um "
    "corretor combinar o horário com você."
)


def visit_cancelled(start: datetime) -> str:
    return (
        f"Pronto, desmarquei sua visita de {long_label(start)}. Se quiser outro horário, é só "
        "pedir."
    )


def visit_confirmed(code: str | None, start: datetime) -> str:
    """D089: o corretor confirmou o pré-agendamento."""
    where = f" ao {code}" if code else ""
    return (
        f"Sua visita{where} está confirmada para {long_label(start)}. Se precisar desmarcar, "
        "é só avisar."
    )


VISIT_DECLINED: Final = "O corretor não pode nesse horário."
VISIT_TEAM_WILL_SCHEDULE: Final = (
    "O corretor não pode nesse horário. Uma pessoa da equipe vai combinar o horário da visita "
    "com você."
)


VISIT_NOTHING_TO_CANCEL: Final = (
    "Não encontrei visita marcada nesta conversa para desmarcar. Se quiser marcar uma, é só pedir."
)
