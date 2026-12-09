"""Política da temporada respondida com o catálogo (D080, bateria L5-L7). Puro, sem I/O.

"Vocês atendem julho?", "quais feriadões vocês cobrem?", "até quando dá pra reservar?", "tem
mínimo de noites?", "tem tempo máximo de estadia?": antes o motor pedia datas, contava
tentativa e passava ao corretor. As respostas saem das tarifas aprovadas (período coberto,
pacotes, mínimo de noites) e do calendário de feriados; nada é estimado. O que não está
cadastrado (máximo de estadia, programação de eventos) é dito como não cadastrado.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Final

from app.domain.catalog import RateData
from app.domain.holidays import fixed_holiday_dates, movable_spans

_MOVABLE_NAMES: Final = {
    "carnaval": "Carnaval", "pascoa": "Páscoa", "corpus_christi": "Corpus Christi",
}  # fmt: skip
_FIXED_NAMES: Final = {"confraternização universal": "Ano Novo"}


def _br(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def _join(items: Sequence[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} e {items[-1]}"


def window(rates: Sequence[RateData]) -> tuple[date, date] | None:
    """Primeira noite e último dia de saída com tarifa cadastrada."""
    if not rates:
        return None
    return min(r.start_date for r in rates), max(r.end_date for r in rates)


def holidays_inside(first: date, last_checkout: date) -> list[str]:
    """Feriados (fixos e móveis) com alguma noite dentro do período com tarifa."""
    found: list[tuple[date, str]] = []
    for year in range(first.year, last_checkout.year + 1):
        for day, name in fixed_holiday_dates(year):
            if first <= day < last_checkout:
                found.append((day, _FIXED_NAMES.get(name, name)))
        for key, span in movable_spans(year).items():
            if first <= span.start < last_checkout:
                found.append((span.start, _MOVABLE_NAMES.get(key, key)))
    if any(name == "Ano Novo" for _, name in found):
        found.append((date(first.year, 12, 31), "Réveillon"))
    seen: dict[str, date] = {}
    for day, name in sorted(found):
        seen.setdefault(name, day)
    return list(seen)


def coverage(rates: Sequence[RateData]) -> str | None:
    """Período coberto pelas tarifas, feriados dentro dele e pacotes; `None` sem tarifa."""
    span = window(rates)
    if span is None:
        return None
    first, last = span
    holidays = holidays_inside(first, last)
    packages = sorted({r.package_name for r in rates if r.package_name})
    text = (
        f"Na nossa base, as tarifas de temporada vão de {_br(first)} a {_br(last)}"
        + (f", incluindo {_join(holidays)}" if holidays else "")
        + "."
    )
    if packages:
        text += f" Há {'pacote' if len(packages) == 1 else 'pacotes'} de {_join(packages)}."
    return (
        f"{text} Fora desse período ainda não temos valores cadastrados. Me diga as datas e o "
        "número de pessoas que eu vejo as opções."
    )


def stay_limits(rates: Sequence[RateData]) -> str | None:
    """Mínimo de noites das tarifas (geral e de pacote) e o máximo, que não é cadastrado."""
    span = window(rates)
    if span is None:
        return None
    regular = sorted({r.min_nights for r in rates if not r.package_name})
    packages = sorted(
        {(r.package_name, r.min_nights) for r in rates if r.package_name and r.min_nights > 1}
    )
    if not regular or regular == [1]:
        minimum = "Na maior parte do calendário não há mínimo de noites (a partir de 1 noite)"
    else:
        minimum = f"O mínimo de noites varia de {regular[0]} a {regular[-1]} conforme o período"
    if packages:
        minimum += "; " + "; ".join(f"o pacote {n} exige {m} noites" for n, m in packages)
    return (
        f"{minimum}. Não há limite máximo de estadia cadastrado: para estadias longas eu faço a "
        f"cotação pelas datas dentro do período com tarifa ({_br(span[0])} a {_br(span[1])}), e "
        "um corretor confirma as condições."
    )
