"""Calendário determinístico: feriados BR/SP e resolução de datas relativas.

Tudo calculado em código (regra inviolável: calendário nunca sai do LLM). A Páscoa
e os feriados móveis saem do algoritmo gregoriano (Meeus/Jones/Butcher) para qualquer
ano; os fixos, de uma tabela anual. Toda função recebe `today` (dia local em
America/Sao_Paulo) e devolve dias concretos — mesma entrada, mesma saída, sempre.

Convenções registradas em docs/DECISIONS.md (D067):
- "Carnaval" = sexta-feira (entrada) a quarta-feira de Cinzas (saída).
- "Fim de semana" em dia útil = próxima sexta a domingo; sábado/domingo já iniciado =
  o próprio fim de semana até domingo.
- "Semana que vem" = segunda a domingo da semana seguinte à de `today`.
- Feriado já passado no ano de `today` rola para o próximo ano.
- Data absoluta já passada NÃO é resolvida (devolve vazio para o fluxo perguntar).
- Mês sem dia ("uma semana em janeiro") é ambíguo: devolver AMBÍGUO para o fluxo
  pedir as datas exatas uma única vez.
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Final

# Referência apenas para validar dias de fevereiro em qualquer mês consultado.
CALENDAR_REFERENCE_YEAR = 2000
PAIR_OF_DATES = 2  # quantidade de datas que forma um intervalo completo
MAX_MONTH = 12
MAX_DAY = 31
MAX_NIGHTS_FOR_STAY = 30
SHORT_YEAR_LENGTH = 2

if TYPE_CHECKING:
    from app.domain.extraction import Extraction


# --- Páscoa e feriados móveis -------------------------------------------------------------


def _easter(year: int) -> date:
    """Algoritmo gregoriano anônimo (válido para todo ano gregoriano)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


@dataclass(frozen=True)
class Span:
    """Intervalo fechado [start, end] de dias (ambos inclusos); noites = end-start+1."""

    start: date
    end: date

    def nights(self) -> int:
        return (self.end - self.start).days + 1


def movable_spans(year: int) -> dict[str, Span]:
    """Feriados móveis derivados da Páscoa, como intervalos fechados."""
    p = _easter(year)
    ash_wednesday = p - timedelta(days=46)
    carnaval_friday = ash_wednesday - timedelta(days=5)
    good_friday = p - timedelta(days=2)
    corpus_thursday = p + timedelta(days=60)
    return {
        "carnaval": Span(carnaval_friday, ash_wednesday),
        "pascoa": Span(good_friday, p),
        "corpus_christi": Span(corpus_thursday, corpus_thursday + timedelta(days=3)),
    }


# --- Feriados fixos (BR + SP / litoral) ----------------------------------------------------

FIXED_KEYWORDS: Final[dict[int, tuple[str, ...]]] = {
    1: ("confraternizacao", "ano novo", "reveillon", "virada"),
    4: ("tiradentes",),
    5: ("trabalho", "trabalhador"),
    6: ("constitucionalista", "revolucao", "revolução"),
    7: ("independencia", "independência"),
    8: ("pais", "pátria"),
    9: ("crianca", "criança", "aparecida"),
    11: (
        "finados",
        "todos os santos",
        "proclamacao",
        "republica",
        "república",
        "consciencia negra",
    ),
    12: ("natal",),
}

MONTH_NAMES: Final[dict[str, int]] = {
    "janeiro": 1,
    "fevereiro": 2,
    "marco": 3,
    "março": 3,
    "abril": 4,
    "maio": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "setembro": 9,
    "outubro": 10,
    "novembro": 11,
    "dezembro": 12,
}

NUMBER_WORDS: Final[dict[str, int]] = {
    "um": 1,
    "uma": 1,
    "dois": 2,
    "duas": 2,
    "tres": 3,
    "três": 3,
    "quatro": 4,
    "cinco": 5,
    "seis": 6,
    "sete": 7,
    "oito": 8,
    "nove": 9,
    "dez": 10,
    "onze": 11,
    "doze": 12,
    "treze": 13,
    "quatorze": 14,
    "quinze": 15,
    "dezesseis": 16,
    "dezessete": 17,
    "dezoito": 18,
    "dezenove": 19,
    "vinte": 20,
    "trinta": 30,
}

WEEKDAY_ALIASES: Final[dict[int, tuple[str, ...]]] = {
    0: ("segunda", "segunda-feira"),
    1: ("terca", "terça", "terca-feira", "terça-feira"),
    2: ("quarta", "quarta-feira"),
    3: ("quinta", "quinta-feira"),
    4: ("sexta", "sexta-feira"),
    5: ("sabado", "sábado"),
    6: ("domingo",),
}

MOVABLE_KEYWORDS: Final[dict[str, tuple[str, ...]]] = {
    "carnaval": ("carnaval", "entrudo"),
    "pascoa": ("pascoa", "páscoa", "semana santa"),
    "corpus_christi": ("corpus christi", "corpuschristi", "corpus"),
}


def fixed_holiday_dates(year: int) -> list[tuple[date, str]]:
    """Datas fixas do ano relevantes para o litoral de SP, na ordem do calendário."""
    days = [
        (date(year, 1, 1), "confraternização universal"),
        (date(year, 1, 25), "Aniversário de São Paulo"),
        (date(year, 4, 21), "Tiradentes"),
        (date(year, 5, 1), "Dia do Trabalho"),
        (date(year, 7, 9), "Revolução Constitucionalista"),
        (date(year, 9, 7), "Independência do Brasil"),
        (date(year, 10, 12), "Nossa Senhora Aparecida"),
        (date(year, 11, 2), "Finados"),
        (date(year, 11, 15), "Proclamação da República"),
        (date(year, 11, 20), "Consciência Negra"),
        (date(year, 12, 25), "Natal"),
    ]
    return sorted(days)


# --- Utilidades de texto ------------------------------------------------------------------


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _week_monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _infer_year(day: int, month: int, year_part: str | None, today: date) -> date | None:
    """Inferência de ano: mantém o informado; senão escolhe a próxima ocorrência."""
    try:
        if year_part:
            short = len(year_part) == SHORT_YEAR_LENGTH
            y = int(year_part) + (CALENDAR_REFERENCE_YEAR if short else 0)
            return date(y, month, day)
        candidate = date(today.year, month, day)
        return candidate if candidate >= today else date(today.year + 1, month, day)
    except ValueError:
        return None


# --- Resolução de feriado nomeado --------------------------------------------------------


def _special_date_texts(lowered: str) -> list[tuple[int, int]]:
    """Datas especiais por nome: [(dia, mês)] para '25 de janeiro', '9 de julho' etc."""
    found: list[tuple[int, int]] = []
    for md in (
        "25 de janeiro",
        "9 de julho",
        "7 de setembro",
        "12 de outubro",
        "2 de novembro",
        "15 de novembro",
        "20 de novembro",
        "1 de maio",
        "21 de abril",
        "1 de janeiro",
    ):
        if md in lowered:
            day_s, month_s = md.split(" de ")
            found.append((int(day_s), MONTH_NAMES[month_s]))
    return found


def _named_holiday_span(lowered: str, today: date) -> Span | None:
    """Feriado nomeado no texto ('réveillon', 'carnaval', 'natal', ...).
    Feriado já passado no ano corrente rola automaticamente para o próximo ano.
    """
    # Réveillon / virada: janela documentada 28/12-02/01
    if any(w in lowered for w in ("reveillon", "virada do ano", "ano novo", "confraternizacao")):
        y = today.year
        span = Span(date(y, 12, 28), date(y + 1, 1, 1))
        if span.end < today:
            span = Span(date(y + 1, 12, 28), date(y + 2, 1, 1))
        return span
    # Datas especiais com dia explícito no nome ('25 de janeiro', '9 de julho' etc.)
    for day, month in _special_date_texts(lowered):
        cand = _infer_year(day, month, None, today)
        if cand is None:
            return None
        return Span(cand, cand)
    # Móveis pela Páscoa (Carnaval, Páscoa/Semana Santa, Corpus Christi)
    for key, aliases in MOVABLE_KEYWORDS.items():
        if any(alias in lowered for alias in aliases):
            spans = movable_spans(today.year)
            span = spans[key]
            if span.end < today:
                span = movable_spans(today.year + 1)[key]
            return span
    # Fixos genéricos: a palavra do texto decide qual feriado é
    for keyword_month, keywords in FIXED_KEYWORDS.items():
        matched_kw = next((kw for kw in keywords if kw in lowered), None)
        if matched_kw is None:
            continue
        label_hits = [
            (d, lbl)
            for year in range(today.year, today.year + 2)
            for d, lbl in fixed_holiday_dates(year)
            if d.month == keyword_month and any(kw in _fold(lbl) for kw in keywords)
        ]
        for d, _lbl in sorted(label_hits):
            if d >= today:
                return Span(d, d)
    return None


# --- Datas numéricas explícitas ------------------------------------------------------------

_DATE_TOKEN = re.compile(r"\b(\d{1,2})[\/\-.](\d{1,2})(?:[\/\-.](\d{2,4}))?\b")
_NIGHTS_RE = re.compile(
    r"\b(\d+|um|uma|dois|duas|tres|três|quatro|cinco|seis|sete|oito|nove|dez|"
    r"onze|doze|treze|quinze)\s*(?:noites?|diarias?|dias)\b"
)
_WORD_DATES = {
    "janeiro": 1,
    "fevereiro": 2,
    "março": 3,
    "abril": 4,
    "maio": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "setembro": 9,
    "outubro": 10,
    "novembro": 11,
    "dezembro": 12,
}
_DOW_NUM = {v: k for k, v in WEEKDAY_ALIASES.items()}


def _valid_calendar_day(day: int, month: int) -> bool:
    return 1 <= day <= calendar.monthrange(CALENDAR_REFERENCE_YEAR + month, month)[1]


def _fold_number(word: str) -> int | None:
    if word.isdigit():
        return int(word)
    return NUMBER_WORDS.get(word, None)


def _text_dates(text: str, today: date) -> list[date]:
    """Datas citadas na frase, válidas, em ordem: ``10/12``, ``10 de dezembro``.
    Ignora números soltos sem mês (não são datas completas)."""
    folded = _fold(text)
    out: list[date] = []
    for m in _DATE_TOKEN.finditer(folded):
        day, month, year_part = int(m.group(1)), int(m.group(2)), m.group(3)
        if month > MAX_MONTH or day > MAX_DAY or not _valid_calendar_day(day, month):
            continue
        dt: date | None
        if year_part:
            dt = date(
                int(year_part)
                + (CALENDAR_REFERENCE_YEAR if len(year_part) == SHORT_YEAR_LENGTH else 0),
                month,
                day,
            )
        else:
            dt = _infer_year(day, month, None, today)
        if dt is not None:
            out.append(dt)
    for m in re.finditer(
        r"\b(\d{1,2}|um|uma|dois|duas|tres|três|quatro|cinco|seis|sete|oito|nove|dez|"
        r"onze|doze)\s+de\s+(" + "|".join(_WORD_DATES) + r")\b",
        folded,
    ):
        d_num = _fold_number(m.group(1))
        m_num = _WORD_DATES.get(m.group(2))
        if d_num is None or m_num is None or not _valid_calendar_day(d_num, m_num):
            continue
        dt2: date | None = _infer_year(d_num, m_num, None, today)
        if dt2 is not None:
            out.append(dt2)
    return out


def _explicit_dates(text: str, today: date) -> list[date]:
    """Datas válidas a partir de hoje (ano inferido para amanhã ou além), sem repetições."""
    found: list[date] = []
    seen: set[tuple[int, int]] = set()
    for dt in _text_dates(text, today):
        if dt < today:
            continue
        if (dt.day, dt.month) in seen:
            continue
        seen.add((dt.day, dt.month))
        found.append(dt)
    return found


def _has_invalid_date(text: str) -> bool:
    """True quando a frase pede data que não existe (ex.: 30 de fevereiro ou 31/02)."""
    folded = _fold(text)
    for m in _DATE_TOKEN.finditer(folded):
        day, month = int(m.group(1)), int(m.group(2))
        if month > MAX_MONTH or day > MAX_DAY or not _valid_calendar_day(day, month):
            return True
    for m in re.finditer(
        r"\b(\d{1,2}|dois|duas|tres|três|quatro|cinco|seis|sete|oito|nove|dez|"
        r"onze|doze|um|uma)\s+de\s+(" + "|".join(_WORD_DATES) + r")\b",
        folded,
    ):
        d_num = _fold_number(m.group(1))
        m_num = _WORD_DATES.get(m.group(2))
        if d_num and m_num and not _valid_calendar_day(d_num, m_num):
            return True
    return False


def _nights_in_text(text: str) -> int | None:
    """Número de noites/diárias citado na frase (número puro ou palavra)."""
    match = _NIGHTS_RE.search(text)
    if match is None:
        return None
    raw = match.group(1)
    n = int(raw) if raw.isdigit() else NUMBER_WORDS.get(_fold(raw), None)
    return n if n and 0 < n <= MAX_NIGHTS_FOR_STAY else None


# --- Padrões relativos: fim de semana, semanas, dias da semana -----------------------------


def _phrase_span(lowered: str, today: date) -> Span | None:
    """'esse fim de semana', 'fds', 'semana que vem', 'esta semana'."""
    dow = today.weekday()
    last_weekend = _last_weekend_of_month(lowered, today)
    if last_weekend is not None:
        return last_weekend
    if "fim de semana" in lowered or "final de semana" in lowered or "fds" in lowered:
        # D080: fim de semana = entrada na sexta (ou hoje, se já é sábado) e saída no domingo;
        # o span é das noites (a saída é o dia seguinte ao fim do span).
        if dow >= calendar.SATURDAY:
            start = today - timedelta(days=dow - calendar.SATURDAY)
        else:
            start = today + timedelta(days=(4 - dow) % 7)
        sunday = start + timedelta(days=(calendar.SUNDAY - start.weekday()) % 7)
        return Span(start, sunday - timedelta(days=1))
    m = re.search(r"semana\s+(que\s+)?(vem|passada|anterior)", lowered)
    if m:
        mon = _week_monday(today)
        mon = mon + timedelta(days=7 if "vem" in m.group(0) else -7)
        return Span(mon, mon + timedelta(days=6))
    if re.search(r"(?:esta|essa|nesta|nesse|neste)\s+semana", lowered):
        mon = _week_monday(today)
        return Span(mon, mon + timedelta(days=6))
    return None


def _last_weekend_of_month(lowered: str, today: date) -> Span | None:
    """ "último fim de semana do mês" (D080): sexta a domingo do último sábado do mês (do mês que
    vem, se pedido ou se o deste mês já passou)."""
    if not re.search(r"ultimo\s+(?:fim|final)\s+de\s+semana", lowered):
        return None
    year, month = today.year, today.month
    if re.search(r"mes\s+que\s+vem|proximo\s+mes", lowered):
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)  # noqa: PLR2004
    for _ in range(2):
        last_day = date(year, month, calendar.monthrange(year, month)[1])
        saturday = last_day - timedelta(days=(last_day.weekday() - calendar.SATURDAY) % 7)
        friday = saturday - timedelta(days=1)
        if friday >= today:
            return Span(friday, saturday)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)  # noqa: PLR2004
    return None


def _weekday_interval(lowered: str, today: date) -> Span | None:
    """'de quinta a domingo', 'sexta até domingo', 'segunda a quarta da semana que vem'."""
    words = lowered.split()
    first: int | None = None
    last: int | None = None
    for w in words:
        for iso, aliases in WEEKDAY_ALIASES.items():
            if w in aliases or w.rstrip(",.;") in aliases:
                if first is None:
                    first = iso
                elif last is None:
                    last = iso
                break
    if first is None or last is None:
        return None
    base = today
    if "que" in words and any(w in words for w in ("vem", "vir")):
        base = _week_monday(today) + timedelta(days=7)
    elif "semana" in words and any(w in words for w in ("passada", "anterior")):
        base = _week_monday(today) - timedelta(days=7)
    elif "semana" in words:
        base = _week_monday(today)
    shift = (first - base.weekday()) % 7
    start = base + timedelta(days=shift)
    # D080: "de quinta a domingo" é entrada na quinta e saída no domingo (3 noites); o span é das
    # noites, então termina na véspera do dia de saída.
    span_days = (last - first) % 7 or 7
    return Span(start, start + timedelta(days=span_days - 1))


def _checkin_with_duration(lowered: str, today: date) -> Span | None:
    """'chegando dia 10 por 4 noites': check-in numérico + duração na mesma frase."""
    nums = _explicit_dates(lowered, today)
    if not nums:
        return None
    nights = _nights_in_text(lowered)
    if nights is None:
        return None
    ci = nums[0]
    return Span(ci, ci + timedelta(days=nights))


def _month_only_ambiguity(lowered: str) -> bool:
    """Mês citado sem dia junto de pedido de estadia ('uma semana em janeiro')."""
    if not re.search(
        r"janeiro|fevereiro|marco|março|abril|maio|junho|julho|agosto|"
        r"setembro|outubro|novembro|dezembro",
        lowered,
    ):
        return False
    if _DATE_TOKEN.search(lowered):
        return False
    return bool(
        re.search(
            r"(?:semana|semanas|dias|noites|diarias|ferias|temporada|pacote)\s+(em|de|no|na)\s+"
            r"(?:janeiro|fevereiro|marco|março|abril|maio|junho|julho|agosto|setembro|"
            r"outubro|novembro|dezembro)|mes\s+(?:de\s+)?(?:janeiro|fevereiro|marco|março|abril|"
            r"maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)",
            lowered,
        )
    )


# --- Entrada principal ---------------------------------------------------------------------


@dataclass(frozen=True)
class RelativeResult:
    check_in: date | None = None
    check_out: date | None = None
    ambiguous: bool = False


def _span_result(span: Span) -> RelativeResult:
    """Span fechado -> resultado com check-out exclusivo (convenção do produto)."""
    return RelativeResult(check_in=span.start, check_out=span.end + timedelta(days=1))


def date_range_from_text(text: str, today: date) -> RelativeResult:  # noqa: PLR0911, PLR0912
    """Resolve datas relativas/explícitas do texto do cliente.

    Precedência: datas numéricas > feriado nomeado > frases relativas > intervalo por
    dia da semana > check-in + noites > mês sem dia (ambíguo). Sem padrão reconhecido,
    devolve vazio e não altera nada.
    """
    if not text:
        return RelativeResult()
    lowered = _fold(text)

    # data impossível na frase (ex.: 31/02 ou 30/03) contamina tudo: vazio -> pergunta de novo
    if _has_invalid_date(lowered):
        return RelativeResult()

    nums = _explicit_dates(lowered, today)
    if len(nums) >= PAIR_OF_DATES:
        a, b = nums[0], nums[1]
        if b < a:
            # Travessia de virada de mês/ano: o segundo dia passa ao ano seguinte.
            try:
                b = date(a.year + 1, b.month, b.day)
            except ValueError:
                return RelativeResult()
        return RelativeResult(a, b)
    if len(nums) == 1:
        nights = _nights_in_text(lowered)
        ci = nums[0]
        if ci < today:
            return RelativeResult()
        if nights:
            return RelativeResult(ci, ci + timedelta(days=nights))
        return RelativeResult(check_in=ci)

    span = _named_holiday_span(lowered, today)
    if span is not None:
        return _span_result(span)
    span = _weekday_interval(lowered, today)
    if span is not None:
        return _span_result(span)
    span = _phrase_span(lowered, today)
    if span is not None:
        return _span_result(span)
    span = _checkin_with_duration(lowered, today)
    if span is not None:
        return _span_result(span)
    if _month_only_ambiguity(lowered):
        return RelativeResult(ambiguous=True)
    return RelativeResult()


_DAY_MONTH: Final = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")


def impossible_date_in_text(text: str) -> bool:
    """Data escrita que não existe no calendário (30/02, 31/04, 29/02 fora de ano bissexto)."""
    for day, month, year in _DAY_MONTH.findall(text):
        d, m = int(day), int(month)
        if not 1 <= m <= 12:  # noqa: PLR2004
            return True
        y = int(year) if year else 2028  # sem ano: aceita 29/02 (algum ano bissexto)
        y = y + 2000 if y < 100 else y  # noqa: PLR2004
        if not 1 <= d <= calendar.monthrange(y, m)[1]:
            return True
    return False


def ground_dates(extraction: Extraction, text: str, today: date) -> Extraction:
    """Guarda determinística de datas (D067): se o texto tem datas resolvidas em código,
    elas prevalecem sobre o palpite do LLM (mesmo padrão de `ground_reference`).

    Em resultado ambíguo (mês sem dia), remove datas inventadas para forçar a pergunta
    única às datas exatas.
    """
    result = date_range_from_text(text, today)
    if result.ambiguous or impossible_date_in_text(text):
        # D078 (suíte B02): "30/02" não existe; o LLM costuma "corrigir" para outra data e a
        # cotação saía com datas que o cliente não pediu. Sem datas, o motor pergunta de novo.
        update = extraction.slots_update.model_copy(update={"check_in": None, "check_out": None})
        return extraction.model_copy(update={"slots_update": update})
    if result.check_in is None and result.check_out is None:
        return extraction
    update = extraction.slots_update.model_copy(
        update={"check_in": result.check_in, "check_out": result.check_out}
    )
    return extraction.model_copy(update={"slots_update": update})
