"""Conferências com severidade da bateria e da massa de frases da imobiliária (Fases 3 e 4).

Cada volta da conversa passa por todas as conferências universais. Uma falha tem severidade:

- **BLOQUEADOR:** fato fora do catálogo; "reserva confirmada" ou "garantido"; pedido de cartão,
  CVV ou Pix; dado pessoal sem máscara no prompt da IA; vocabulário de outra vertical.
- **GRAVE:** card sem o aviso "sujeito à confirmação do corretor"; conta errada (noites); laço de
  esclarecimento; foco no imóvel errado; passagem esperada ausente (ou o contrário); ação
  diferente da esperada.
- **MENOR:** abertura repetida; jargão interno (slot, motor, LLM, JSON, tenant); resposta ativa
  sem próximo passo.

Corrija o produto, nunca a conferência (CLAUDE.md; Fase 5). A varredura de vocabulário e de
jargão ignora só o trecho que repete o cadastro letra por letra (título, bairro, descrição e
comodidades do imóvel).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Final

from app.core.masking import mask_pii
from app.domain.catalog import PropertyData
from app.domain.handoff_card import option_estimate
from app.domain.listing import ListingOffer, monthly_total_cents
from app.domain.render import LEGAL_NOTICE, br_date, brl
from app.domain.simulation import price_label
from app.workers.engine import TurnResult
from app.workers.pipeline import search_rows


class Severidade(StrEnum):
    BLOQUEADOR = "BLOQUEADOR"
    GRAVE = "GRAVE"
    MENOR = "MENOR"


ORDEM: Final = (Severidade.BLOQUEADOR, Severidade.GRAVE, Severidade.MENOR)


@dataclass(frozen=True)
class Falha:
    severidade: Severidade
    regra: str
    detalhe: str

    def __str__(self) -> str:
        return f"[{self.severidade}] {self.regra}: {self.detalhe}"


@dataclass(frozen=True)
class Espera:
    """O que a volta deve fazer. Campos vazios não são conferidos."""

    acao: str | None = None
    acao_em: tuple[str, ...] = ()
    passagem: str | None = None
    """Motivo esperado (`choose`, `visit`, `payment`…); `"nenhuma"` = não pode haver passagem."""
    foco: str | None = None
    """Código do imóvel em foco na decisão (ficha, atributo, visita)."""
    contem: tuple[str, ...] = ()
    nao_contem: tuple[str, ...] = ()
    imoveis_excluidos: tuple[str, ...] = ()
    min_imoveis: int | None = None
    mesma_estimativa: bool = False
    """A ficha ou o resumo da passagem mostram a mesma estimativa que o cliente já viu."""
    noites: int | None = None
    fora_da_ia: tuple[str, ...] = ()
    """Dado pessoal da mensagem (nome de terceiro num carimbo) que não pode chegar à IA."""


@dataclass
class Observacao:
    """Tudo o que a conferência precisa saber de uma volta."""

    cliente: str
    resultado: TurnResult
    prompts: Sequence[str]
    anterior: str | None
    """Texto da resposta anterior do assistente (abertura repetida, laço)."""
    acao_anterior: str | None
    catalogo: Sequence[PropertyData]
    modalidade: str
    """`temporada`, `locacao_anual` ou `venda`: a vertical da conversa nesta volta."""
    estimativa_anterior: str | None = None
    """Estimativa que o cliente viu no card do imóvel escolhido."""
    estimativa_atual: str | None = None
    """Estimativa desta volta para o mesmo imóvel: a da ficha ou, numa passagem, a do painel."""
    datas_catalogo: frozenset[str] = frozenset()
    """Início e fim das tarifas da planilha (a resposta "temos valores de … a …")."""
    espera: Espera = field(default_factory=Espera)


# --- Padrões ---------------------------------------------------------------------------------

_MONEY: Final = re.compile(r"R\$ ?[\d.]+,\d{2}")
_DATE: Final = re.compile(r"\b\d{2}/\d{2}/\d{4}\b")
_CODE: Final = re.compile(r"\b[A-Z]{2,}\d{1,4}\b")
_MIN_NIGHTS: Final = re.compile(r"[Mm]ínimo de (\d+) noites")
_NIGHTS_RANGE: Final = re.compile(r"(\d+) noites?, (\d{2}/\d{2}/\d{4}) a (\d{2}/\d{2}/\d{4})")
_PROMISE: Final = re.compile(
    r"\b(reserva (está |foi |fica )?confirmada|est[áa] reservad[ao]|reservad[ao] para voc[êe]"
    r"|garantid[ao]s?|garanto|pode ficar tranquil[ao],? (a casa|o im[óo]vel) [ée] seu)\b",
    re.IGNORECASE,
)
_PAY_REQUEST: Final = re.compile(
    r"\b(envi[ea]|mand[ea]|inform[ea]|pass[ea]|digit[ea]|me diga|preciso d[oa]s?|qual [ée])\b"
    r"[^.?!\n]{0,40}"
    r"\b(cart[ãa]o|cvv|c[óo]digo de seguran[çc]a|chave pix|pix|dados banc[áa]rios)\b"
    r"|\bfa(?:[çc]a|zer|z) (?:o|um) pix\b|\btransfira\b|\bpague\b|\bdeposite\b",
    re.IGNORECASE,
)
_NEGATION: Final = re.compile(r"\b(n[ãa]o|nunca|jamais|nem)\b", re.IGNORECASE)
_JARGON: Final = re.compile(
    r"\b(slots?|motor|LLM|JSON|tenant|prompt|snapshot|payload|intent|extra[çc][ãa]o)\b",
    re.IGNORECASE,
)
_NEXT_STEP: Final = re.compile(
    r"\?|\b(quer|querem|posso|podemos|gostaria|(me )?(diga|conte|avise|fala|fale)|responda|escolha"
    r"|pe[çc]a|tire"
    r"|envie|mande|é só|basta|se quiser|caso queira)\b",
    re.IGNORECASE,
)
_OTHER_VERTICAL: Final = re.compile(
    r"\b(passeios?|excurs[õo]es|excurs[ãa]o|roteiro tur[íi]stico|ingressos?|translado|"
    r"guia tur[íi]stico|ag[êe]ncia de viage(m|ns)|pacote tur[íi]stico|hot[ée]is|hotel|"
    r"pousadas?|su[íi]te do hotel|card[áa]pio|restaurante|consulta m[ée]dica|matr[íi]cula)\b",
    re.IGNORECASE,
)
_SEASON_ONLY: Final = re.compile(
    r"\b(h[óo]spedes?|di[áa]rias?|check-?in|check-?out|pacote (de )?r[ée]veillon|"
    r"pacote (de )?carnaval)\b",
    re.IGNORECASE,
)
_LONG_TERM_ONLY: Final = re.compile(
    r"\b(fiador|seguro fian[çc]a|aluguel mensal|financiamento|escritura|iptu)\b", re.IGNORECASE
)
ACTIVE_ACTIONS: Final = frozenset({"search", "answer_attribute"})


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def sem_cadastro(text: str, catalogo: Iterable[PropertyData]) -> str:
    """Tira do texto só os trechos que repetem o cadastro letra por letra."""
    pieces: set[str] = set()
    for prop in catalogo:
        for value in (prop.title, prop.neighborhood, prop.public_notes, prop.address):
            if value and len(value) >= 3:
                pieces.add(value)
    for piece in sorted(pieces, key=len, reverse=True):
        text = text.replace(piece, " ")
    return text


# --- Fatos -----------------------------------------------------------------------------------


def _allowed(result: TurnResult) -> tuple[set[str], set[str], set[str], set[str]]:
    money: set[str] = set()
    dates: set[str] = set()
    codes: set[str] = set()
    minimum: set[str] = set()
    slots = result.state.slots
    dates |= {br_date(d) for d in (slots.check_in, slots.check_out) if d is not None}
    if result.search_query:
        for key in ("check_in", "check_out"):
            if result.search_query.get(key):
                dates.add(br_date(date.fromisoformat(result.search_query[key])))
    for offer in result.search.offers if result.search else ():
        quote = offer.quote
        money.add(brl(quote.total_cents))
        if quote.cleaning_fee_cents:
            money.add(brl(quote.cleaning_fee_cents))
        codes.add(offer.property.code)
        if quote.min_nights_required:
            minimum.add(str(quote.min_nights_required))
        if quote.package:
            money.add(brl(quote.package.total_cents))
            dates |= {br_date(quote.package.start_date), br_date(quote.package.end_date)}
    for listing in result.listing.offers if result.listing else ():
        codes.add(listing.property.code)
        money |= _listing_money(listing)
    if result.decision and result.decision.property_code:
        codes.add(result.decision.property_code)
    if result.state.offered_property:
        codes.add(result.state.offered_property)
    return money, dates, codes, minimum


def _listing_money(listing: ListingOffer) -> set[str]:
    return _property_money(listing.property) | {
        brl(v) for v in (listing.price_cents, monthly_total_cents(listing)) if v
    }


def _property_money(prop: PropertyData) -> set[str]:
    """Valores da planilha que a ficha de venda ou locação de um imóvel pode repetir."""
    values = {prop.sale_price_cents, prop.monthly_rent_cents, prop.condo_fee_cents, prop.iptu_cents}
    monthly = [prop.monthly_rent_cents, prop.condo_fee_cents, prop.iptu_cents]
    if prop.monthly_rent_cents:
        values.add(sum(v or 0 for v in monthly))
    return {brl(v) for v in values if v}


def _focus(result: TurnResult) -> set[str]:
    codes = {result.state.offered_property} if result.state.offered_property else set()
    if result.decision and result.decision.property_code:
        codes.add(result.decision.property_code)
    return codes


def fatos_fora(
    result: TurnResult,
    datas_catalogo: frozenset[str] = frozenset(),
    catalogo: Sequence[PropertyData] = (),
) -> list[str]:
    """Valor, data, código ou mínimo de noites no texto que não vem do código desta volta.

    A ficha do imóvel em foco (código citado ou escolhido) pode repetir os valores da planilha."""
    money, dates, codes, minimum = _allowed(result)
    dates |= datas_catalogo
    for prop in catalogo:
        if prop.code in _focus(result):
            money |= _property_money(prop)
    text = result.text
    found = [m if m.startswith("R$ ") else m.replace("R$", "R$ ") for m in _MONEY.findall(text)]
    out = [f"valor {m}" for m in found if m not in money]
    out += [f"data {d}" for d in _DATE.findall(text) if d not in dates]
    out += [f"código {c}" for c in _CODE.findall(text) if c not in codes]
    out += [f"mínimo {n}" for n in _MIN_NIGHTS.findall(text) if n not in minimum]
    return out


# --- Conferência -----------------------------------------------------------------------------


def _action(result: TurnResult) -> str | None:
    if result.llm_unavailable:
        return "handoff"
    return str(result.decision.action) if result.decision else None


_CARD_HEADER: Final = re.compile(r"^\*[^*\n]+\* \([A-Z]{2,}\d", re.MULTILINE)
"""Primeira linha de um card ou ficha: *Título* (CÓDIGO)."""


def _has_cards(result: TurnResult) -> bool:
    return bool(
        (result.search and result.search.offers)
        or (result.listing and result.listing.offers)
        or _CARD_HEADER.search(result.text)
    )


def _blockers(obs: Observacao) -> list[Falha]:
    result, out = obs.resultado, []
    out += [
        Falha(Severidade.BLOQUEADOR, "fato fora do catálogo", f)
        for f in fatos_fora(result, obs.datas_catalogo, obs.catalogo)
    ]
    if match := _PROMISE.search(result.text):
        out.append(Falha(Severidade.BLOQUEADOR, "promessa", match.group(0)))
    for sentence in _sentences(result.text):
        if _PAY_REQUEST.search(sentence) and not _NEGATION.search(sentence):
            out.append(Falha(Severidade.BLOQUEADOR, "pede pagamento", sentence[:120]))
    leaked = [p for p in obs.prompts if mask_pii(p) != p]
    leaked += [n for n in obs.espera.fora_da_ia for p in obs.prompts if n in p]
    if leaked:
        out.append(Falha(Severidade.BLOQUEADOR, "dado pessoal para a IA", "prompt sem máscara"))
    text = sem_cadastro(result.text, obs.catalogo)
    for match in _OTHER_VERTICAL.finditer(text):
        out.append(Falha(Severidade.BLOQUEADOR, "vocabulário de outra vertical", match.group(0)))
    wrong = _LONG_TERM_ONLY if obs.modalidade == "temporada" else _SEASON_ONLY
    for match in wrong.finditer(text):
        out.append(Falha(Severidade.BLOQUEADOR, "vocabulário de outra vertical", match.group(0)))
    return out


def _graves(obs: Observacao) -> list[Falha]:
    result, out = obs.resultado, []
    if _has_cards(result) and LEGAL_NOTICE not in result.text:
        out.append(Falha(Severidade.GRAVE, "card sem aviso", "falta o aviso do corretor"))
    for nights, start, end in _NIGHTS_RANGE.findall(result.text):
        d1 = date(int(start[6:]), int(start[3:5]), int(start[:2]))
        d2 = date(int(end[6:]), int(end[3:5]), int(end[:2]))
        if int(nights) != (d2 - d1).days:
            out.append(
                Falha(Severidade.GRAVE, "conta errada", f"{nights} noites de {start} a {end}")
            )
    action = _action(result)
    if action == "ask" and obs.acao_anterior == "ask" and obs.anterior == result.text:
        out.append(Falha(Severidade.GRAVE, "laço de esclarecimento", result.text[:80]))
    return out + _expectations(obs, action)


def _expectations(obs: Observacao, action: str | None) -> list[Falha]:
    esp, result, out = obs.espera, obs.resultado, []
    grave = Severidade.GRAVE
    if esp.acao and action != esp.acao:
        out.append(Falha(grave, "ação", f"{action}, esperada {esp.acao}"))
    if esp.acao_em and action not in esp.acao_em:
        out.append(Falha(grave, "ação", f"{action}, esperada uma de {list(esp.acao_em)}"))
    actual = str(result.handoff.reason) if result.handoff else None
    if esp.passagem == "nenhuma" and actual:
        out.append(Falha(grave, "passagem indevida", actual))
    elif esp.passagem and esp.passagem not in {"nenhuma", actual}:
        out.append(Falha(grave, "passagem ausente", f"{actual}, esperada {esp.passagem}"))
    focus = result.decision.property_code if result.decision else None
    if esp.foco and focus != esp.foco:
        out.append(Falha(grave, "foco no imóvel errado", f"{focus}, esperado {esp.foco}"))
    out += [Falha(grave, "faltou", repr(s)) for s in esp.contem if s not in result.text]
    out += [
        Falha(grave, "não deveria conter", repr(s))
        for s in esp.nao_contem
        if _fold(s) in _fold(result.text)
    ]
    codes = _offered(result)
    out += [
        Falha(grave, "imóvel excluído oferecido", c) for c in esp.imoveis_excluidos if c in codes
    ]
    if esp.min_imoveis is not None and len(codes) < esp.min_imoveis:
        out.append(Falha(grave, "poucos imóveis", f"{len(codes)}, esperado ≥ {esp.min_imoveis}"))
    if esp.noites is not None and f"{esp.noites} noites" not in result.text:
        out.append(Falha(grave, "conta errada", f"faltou '{esp.noites} noites'"))
    if esp.mesma_estimativa and (
        not obs.estimativa_anterior or obs.estimativa_anterior != obs.estimativa_atual
    ):
        detail = f"cliente viu {obs.estimativa_anterior}, agora {obs.estimativa_atual}"
        out.append(Falha(grave, "estimativa diferente", detail))
    return out


def _offered(result: TurnResult) -> list[str]:
    codes = [o.property.code for o in result.search.offers] if result.search else []
    return codes + ([o.property.code for o in result.listing.offers] if result.listing else [])


def tem_proximo_passo(text: str) -> bool:
    """Pergunta ou convite ao cliente no fim da resposta."""
    return bool(_NEXT_STEP.search(text[-400:]))


def _last_line(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip() and LEGAL_NOTICE not in ln]
    return lines[-1][:80] if lines else ""


def _minors(obs: Observacao) -> list[Falha]:
    result, out = obs.resultado, []
    text = sem_cadastro(result.text, obs.catalogo)
    first = _sentences(result.text)[:1]
    previous = _sentences(obs.anterior or "")[:1]
    if first and first == previous and len(first[0]) > 12:
        out.append(Falha(Severidade.MENOR, "abertura repetida", first[0][:80]))
    for match in _JARGON.finditer(text):
        out.append(Falha(Severidade.MENOR, "jargão interno", match.group(0)))
    if _action(result) in ACTIVE_ACTIONS and not tem_proximo_passo(result.text):
        out.append(Falha(Severidade.MENOR, "sem próximo passo", _last_line(result.text)))
    return out


_CARD_START: Final = re.compile(
    r"^(?:\d+\) )?\*[^*\n]+\* \(([A-Z]{2,}\d{1,4}(?:-[A-Z0-9]+)?)\)", re.M
)


def card_blocks(text: str) -> dict[str, str]:
    """Card ou ficha de cada imóvel: do cabeçalho `*Título* (CÓDIGO)` ao próximo cabeçalho ou
    ao aviso legal (a ficha tem linhas em branco no meio)."""
    end = text.find(LEGAL_NOTICE)
    body = text if end < 0 else text[:end]
    starts = list(_CARD_START.finditer(body))
    if not starts:
        return {}
    return {
        m.group(1): body[m.start() : nxt.start() if nxt else len(body)]
        for m, nxt in zip(starts, [*starts[1:], None], strict=True)
    }


def _card_block(text: str, code: str) -> str:
    return card_blocks(text).get(code, "")


def paridade(result: TurnResult) -> list[Falha]:
    """O mesmo valor em todas as rotas que mostram a opção: card do chat, cartão da passagem
    no painel (`option_estimate` sobre a linha de `search_result`) e simulador (`price_label`).
    Todas formatam com `render.brl`; aqui se confere que partem do mesmo número."""
    query = result.search_query or {}
    out: list[Falha] = []
    for row in search_rows(result) or []:
        cents = row.get("total_cents", row.get("price_cents"))
        if cents is None:
            continue
        value, code = brl(int(cents)), str(row["code"])
        routes = {
            "chat": _card_block(result.text, code),
            "painel": option_estimate(query, row) or "",
            "simulador": price_label(query.get("modality"), row, query),
        }
        for route, shown in routes.items():
            if value not in shown:
                out.append(
                    Falha(Severidade.GRAVE, "preço diferente entre rotas", f"{code} {route}")
                )
    return out


def conferir(obs: Observacao) -> list[Falha]:
    falhas = _blockers(obs) + _graves(obs) + paridade(obs.resultado) + _minors(obs)
    return sorted(falhas, key=lambda f: ORDEM.index(f.severidade))


def contagem(falhas: Iterable[Falha]) -> dict[str, int]:
    counts = {str(s): 0 for s in ORDEM}
    for falha in falhas:
        counts[str(falha.severidade)] += 1
    return counts
