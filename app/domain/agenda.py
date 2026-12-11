"""Agenda de visitas (D085): cálculo de horários livres. Puro, sem I/O.

Modelo genérico de disponibilidade, usado hoje só pela visita ao imóvel:

- **Grade semanal** do recurso (corretor): a escala de plantão dele (`duty_hours`) ou, sem
  escala, o horário dos corretores da imobiliária; mesmo formato de `hours.BusinessHours`.
- **Ocupado:** bloqueios do corretor (folga, compromisso), bloqueios do imóvel (chave única,
  inquilino no local) e agendamentos ativos (`hold` ainda válido ou `confirmed`).
- **Horário livre:** começa num múltiplo do passo, cabe inteiro numa janela da grade com a
  duração da visita, não encosta em nada ocupado (com a folga de deslocamento antes e depois),
  começa estritamente depois de "agora + antecedência" e respeita o horizonte.

O motor oferece poucos horários (`offer`), em dias diferentes primeiro, e só o código decide
horário: a IA nunca inventa nem confirma (regra 1 do CLAUDE.md).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Final

from app.core.config import TIMEZONE
from app.domain.hours import BusinessHours

HOLD: Final = "hold"
CONFIRMED: Final = "confirmed"
CANCELLED: Final = "cancelled"
EXPIRED: Final = "expired"
BOOKING_STATUSES: Final = (HOLD, CONFIRMED, CANCELLED, EXPIRED)
ACTIVE_STATUSES: Final = frozenset({HOLD, CONFIRMED})
MAX_REOFFERS: Final = 5
OFFER_COUNT: Final = 3
"""Horários oferecidos ao cliente de uma vez (o primeiro de cada dia, em dias diferentes)."""


@dataclass(frozen=True)
class Settings:
    """Padrões iniciais, ajustáveis por imobiliária (D085)."""

    duration: timedelta = timedelta(minutes=60)
    step: timedelta = timedelta(minutes=30)
    buffer: timedelta = timedelta(minutes=0)
    """Folga antes e depois de cada visita (deslocamento entre imóveis)."""
    min_notice: timedelta = timedelta(hours=2)
    horizon_days: int = 14
    hold_for: timedelta = timedelta(hours=24)
    """Validade do pré-agendamento enquanto o corretor não confirma."""
    max_reoffers: int = 2
    """Novas ofertas automáticas depois de recusas do corretor, antes de a equipe combinar o
    horário direto com o cliente (D089)."""

    @classmethod
    def from_json(cls, raw: dict[str, Any] | None) -> Settings:
        data = raw or {}
        defaults = cls()

        def whole(key: str, low: int, high: int) -> int | None:
            """Inteiro na faixa; `true`/`false` do JSON não valem como número."""
            value = data.get(key)
            if isinstance(value, bool) or not isinstance(value, int):
                return None
            return value if low <= value <= high else None

        def minutes(key: str, default: timedelta, low: int, high: int) -> timedelta:
            value = whole(key, low, high)
            return default if value is None else timedelta(minutes=value)

        horizon = whole("horizon_days", 1, 60)
        reoffers = whole("max_reoffers", 0, MAX_REOFFERS)
        return cls(
            duration=minutes("duration_minutes", defaults.duration, 15, 480),
            step=minutes("step_minutes", defaults.step, 5, 240),
            buffer=minutes("buffer_minutes", defaults.buffer, 0, 240),
            min_notice=minutes("min_notice_minutes", defaults.min_notice, 0, 7 * 24 * 60),
            horizon_days=defaults.horizon_days if horizon is None else horizon,
            hold_for=minutes("hold_minutes", defaults.hold_for, 10, 7 * 24 * 60),
            max_reoffers=defaults.max_reoffers if reoffers is None else reoffers,
        )


@dataclass(frozen=True, order=True)
class Interval:
    start: datetime
    end: datetime

    def overlaps(self, other: Interval) -> bool:
        return self.start < other.end and other.start < self.end

    def widened(self, by: timedelta) -> Interval:
        return Interval(self.start - by, self.end + by)


@dataclass(frozen=True, order=True)
class Slot:
    start: datetime
    end: datetime
    resource_id: Any = field(default=None, compare=False)


@dataclass(frozen=True)
class BookingData:
    """Agendamento já existente, como o cálculo precisa vê-lo."""

    start: datetime
    end: datetime
    status: str
    hold_expires_at: datetime | None = None
    property_code: str | None = None

    def blocks(self, now: datetime) -> bool:
        """Ocupa o horário? Pré-agendamento vencido não ocupa (a expiração pode atrasar)."""
        if self.status == CONFIRMED:
            return True
        return self.status == HOLD and (self.hold_expires_at is None or self.hold_expires_at > now)


def weekly_windows(grade: BusinessHours, first_day: date, days: int) -> list[Interval]:
    """Janelas da grade semanal entre `first_day` e `days` dias depois, no fuso da operação."""
    windows = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        for start, end in grade.shifts[day.weekday()]:
            windows.append(Interval(
                datetime.combine(day, start, TIMEZONE), datetime.combine(day, end, TIMEZONE)
            ))  # fmt: skip
    return windows


def _first_aligned(moment: datetime, window_start: datetime, step: timedelta) -> datetime:
    """Primeiro início ≥ `moment` alinhado ao passo, contado a partir do começo da janela."""
    if moment <= window_start:
        return window_start
    steps = -(-(moment - window_start) // step)  # teto da divisão
    return window_start + steps * step


def free_slots(
    windows: Iterable[Interval],
    busy: Iterable[Interval],
    *,
    now: datetime,
    settings: Settings,
    resource_id: Any = None,
) -> list[Slot]:
    """Todos os horários livres, em ordem."""
    earliest = now + settings.min_notice
    latest = now + timedelta(days=settings.horizon_days)
    taken = sorted(b.widened(settings.buffer) for b in busy)
    slots: list[Slot] = []
    for window in sorted(windows):
        start = _first_aligned(max(earliest, window.start), window.start, settings.step)
        if start <= earliest:
            # Estritamente depois da antecedência: com o pré-agendamento valendo até
            # "início - antecedência", o corretor ganha ao menos um passo para confirmar.
            start += settings.step
        while start + settings.duration <= window.end and start <= latest:
            candidate = Interval(start, start + settings.duration)
            if not any(candidate.overlaps(t) for t in taken):
                slots.append(Slot(candidate.start, candidate.end, resource_id))
            start += settings.step
    return slots


def busy_intervals(
    bookings: Iterable[BookingData], blocks: Iterable[Interval], *, now: datetime
) -> list[Interval]:
    return [*blocks, *(Interval(b.start, b.end) for b in bookings if b.blocks(now))]


def offer(slots: Sequence[Slot], count: int = OFFER_COUNT) -> list[Slot]:
    """Poucos horários para o cliente escolher: o primeiro de cada dia, em dias diferentes; se
    faltarem dias, completa com os seguintes mais cedo."""
    chosen: list[Slot] = []
    days: set[date] = set()
    for slot in slots:
        day = slot.start.astimezone(TIMEZONE).date()
        if day not in days:
            chosen.append(slot)
            days.add(day)
        if len(chosen) == count:
            return chosen
    for slot in slots:
        if len(chosen) == count:
            break
        if slot not in chosen:
            chosen.append(slot)
    return sorted(chosen)


def hold_expiry(slot_start: datetime, *, now: datetime, settings: Settings) -> datetime:
    """Validade do pré-agendamento: `hold_for` a partir de agora, mas nunca depois do limite de
    antecedência do próprio horário (o corretor precisa confirmar antes da visita)."""
    return min(now + settings.hold_for, slot_start - settings.min_notice)


def conflicts(candidate: Interval, busy: Iterable[Interval], buffer: timedelta) -> bool:
    """Checagem final na hora de gravar (o horário pode ter sido ocupado depois da oferta)."""
    return any(candidate.overlaps(b.widened(buffer)) for b in busy)
