"""Agenda de visitas na conversa (D085, etapa 3): o que o cliente escolheu, sem IA. Puro.

Depois de uma oferta ("1) qui 17/12 às 10h, 2) …"), a resposta do cliente é lida aqui, antes do
modelo: a IA nunca escolhe nem inventa horário (regra 1). Também ficam aqui os rótulos dos
horários e os pedidos de "outro horário" e de desmarcar.

Também define a interface que o motor usa (`VisitAgenda`): em produção, o serviço da agenda
(`app/workers/agenda.py`); no conjunto de ouro, uma agenda em memória.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Final, Protocol

from app.core.config import TIMEZONE
from app.domain.agenda import (
    Interval,
    Settings,
    Slot,
    free_slots,
    hold_expiry,
    offer,
    weekly_windows,
)
from app.domain.hours import BusinessHours

WEEKDAY_SHORT: Final = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
WEEKDAY_LONG: Final = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
_WEEKDAY_WORDS: Final = {
    "segunda": 0, "seg": 0, "terca": 1, "ter": 1, "quarta": 2, "qua": 2, "quinta": 3, "qui": 3,
    "sexta": 4, "sex": 4, "sabado": 5, "sab": 5, "domingo": 6, "dom": 6,
}  # fmt: skip
_ORDINALS: Final = {"primeir": 0, "segund": 1, "terceir": 2, "quart": 3, "quint": 4}
_HOUR: Final = re.compile(r"\b(\d{1,2})\s*(?:h|:|horas?\b)\s*(\d{2})?")
_DAY_MONTH: Final = re.compile(r"\b(\d{1,2})/(\d{1,2})\b")
_DAY_ONLY: Final = re.compile(r"\bdia\s+(\d{1,2})\b")
_OPTION: Final = re.compile(r"^(?:(?:a|o|opcao|op|numero|n)\s*)?(\d)\b")
_MORE: Final = re.compile(
    r"\b(nenhum[a]?\b|outr[oa]s? (horario|data|dia|opc)"
    r"|nao (da|serve|posso) (nenhum|nesses|nesse|esses)|mais (horarios|opcoes|tarde|cedo))"
)
_CANCEL: Final = re.compile(
    r"\b(desmarc\w*|cancel\w*\s+(a\s+|minha\s+)?visita|nao vou (mais )?(poder|conseguir) ir"
    r"|nao posso (mais )?ir|nao vou mais\b)"
)
SHORT_REPLY_WORDS: Final = 8


class Pick(StrEnum):
    CHOSEN = "chosen"
    MORE = "more"
    UNCLEAR = "unclear"
    NONE = "none"


@dataclass(frozen=True)
class Choice:
    pick: Pick
    start: datetime | None = None


@dataclass(frozen=True)
class Held:
    booking_id: uuid.UUID
    start: datetime
    end: datetime
    expires_at: datetime


class VisitAgenda(Protocol):
    """O que o motor pede à agenda: oferecer, segurar e desmarcar."""

    async def offer(
        self, property_code: str | None, after: datetime | None = None
    ) -> list[Slot]: ...

    async def hold(self, start: datetime, property_code: str | None) -> Held | None: ...

    async def cancel(self, booking_id: uuid.UUID) -> bool: ...


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def local(moment: datetime) -> datetime:
    return moment.astimezone(TIMEZONE)


def hour_label(moment: datetime) -> str:
    at = local(moment)
    return f"{at.hour}h" if at.minute == 0 else f"{at.hour}h{at.minute:02d}"


def slot_label(moment: datetime) -> str:
    """`qui 17/12 às 10h` (oferta, curto)."""
    at = local(moment)
    return f"{WEEKDAY_SHORT[at.weekday()]} {at:%d/%m} às {hour_label(at)}"


def long_label(moment: datetime) -> str:
    """`quinta-feira, 17/12, às 10h` (confirmações)."""
    at = local(moment)
    day = WEEKDAY_LONG[at.weekday()]
    suffix = "-feira" if at.weekday() < 5 else ""  # noqa: PLR2004
    return f"{day}{suffix}, {at:%d/%m}, às {hour_label(at)}"


def _matches(text: str, slot: datetime, today: date) -> list[bool]:
    """Para cada pista do texto (dia da semana, data, hora), se o horário bate. Vazio = nenhuma
    pista no texto."""
    at = local(slot)
    checks: list[bool] = []
    words = set(re.findall(r"[a-z]+", text))
    weekdays = {_WEEKDAY_WORDS[w] for w in words if w in _WEEKDAY_WORDS}
    if weekdays:
        checks.append(at.weekday() in weekdays)
    if "hoje" in words:
        checks.append(at.date() == today)
    if "amanha" in words:
        checks.append(at.date() == today + timedelta(days=1))
    for day, month in _DAY_MONTH.findall(text):
        checks.append((at.day, at.month) == (int(day), int(month)))
    for day in _DAY_ONLY.findall(text):
        checks.append(at.day == int(day))
    for hour, minute in _HOUR.findall(text):
        checks.append((at.hour, at.minute) == (int(hour), int(minute or 0)))
    if "manha" in words:
        checks.append(at.hour < 12)  # noqa: PLR2004
    if "tarde" in words and not _MORE.search(text):
        checks.append(at.hour >= 12)  # noqa: PLR2004
    return checks


def read_choice(text: str, offered: Sequence[datetime], today: date) -> Choice:
    """Escolha entre os horários oferecidos. `NONE`: a mensagem não é sobre os horários (o
    atendimento segue normal); `UNCLEAR`: parece escolha, mas não aponta um só horário."""
    folded = _fold(text)
    if not folded or not offered:
        return Choice(Pick.NONE)
    if _MORE.search(folded):
        return Choice(Pick.MORE)
    short = len(folded.split()) <= SHORT_REPLY_WORDS
    picked = _by_position(folded, offered) if short else None
    if picked is not None:
        return picked
    hits = [slot for slot in offered if (checks := _matches(folded, slot, today)) and all(checks)]
    if len(hits) == 1:
        return Choice(Pick.CHOSEN, hits[0])
    has_hint = any(_matches(folded, slot, today) for slot in offered)
    return Choice(Pick.UNCLEAR if has_hint and short else Pick.NONE)


def _by_position(folded: str, offered: Sequence[datetime]) -> Choice | None:
    """ "2", "opção 2", "a segunda"."""
    option = _OPTION.match(folded)
    if option:
        index = int(option.group(1)) - 1
        return (
            Choice(Pick.CHOSEN, offered[index])
            if 0 <= index < len(offered)
            else (Choice(Pick.UNCLEAR))
        )
    ordinal = _ordinal(folded, offered)
    return Choice(Pick.CHOSEN, offered[ordinal]) if ordinal is not None else None


def _ordinal(folded: str, offered: Sequence[datetime]) -> int | None:
    """ "A segunda", "a terceira opção". "Segunda" e "quinta" também são dias da semana: com
    "-feira", ou com algum horário oferecido nesse dia e sem "opção", vale o dia."""
    for stem, index in _ORDINALS.items():
        match = re.search(rf"\b{stem}([ao])\b(?:[- ]?feira)?", folded)
        if match is None or index >= len(offered):
            continue
        weekday = _WEEKDAY_WORDS.get(f"{stem}a")
        said_option = "opc" in folded or bool(re.search(rf"\ba\s+{stem}a\b", folded))
        is_day = match.group(0).endswith("feira") or (
            weekday is not None and any(local(s).weekday() == weekday for s in offered)
        )
        if is_day and not said_option:
            return None
        return index
    return None


def wants_to_cancel(text: str) -> bool:
    return bool(_CANCEL.search(_fold(text)))


@dataclass
class MemoryAgenda:
    """Agenda em memória com a mesma regra da real (`agenda.free_slots`): conjunto de ouro,
    testes do motor e demonstrações. Um corretor só, grade fixa."""

    now: datetime
    grade: BusinessHours = field(default_factory=lambda: BusinessHours.from_json(None))
    settings: Settings = field(default_factory=Settings)
    taken: dict[uuid.UUID, Interval] = field(default_factory=dict)

    def _free(self) -> list[Slot]:
        first = local(self.now).date()
        windows = weekly_windows(self.grade, first, self.settings.horizon_days + 1)
        return free_slots(windows, list(self.taken.values()), now=self.now, settings=self.settings)

    async def offer(self, property_code: str | None, after: datetime | None = None) -> list[Slot]:
        free = [s for s in self._free() if after is None or s.start > after]
        return offer(free)

    async def hold(self, start: datetime, property_code: str | None) -> Held | None:
        if not any(s.start == start for s in self._free()):
            return None
        booking_id = uuid.uuid4()
        end = start + self.settings.duration
        self.taken[booking_id] = Interval(start, end)
        return Held(
            booking_id, start, end, hold_expiry(start, now=self.now, settings=self.settings)
        )

    async def cancel(self, booking_id: uuid.UUID) -> bool:
        return self.taken.pop(booking_id, None) is not None
