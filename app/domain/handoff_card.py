"""Cartão de passagem no painel (D071): tempo de espera, canal, link do WhatsApp, estimativa da
opção escolhida e quem pode ver o contato ou marcar o desfecho. Puro, sem I/O."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any, Final

from app.domain.render import brl, plural

WAIT_LONG: Final = timedelta(minutes=30)
"""Acima disso o cartão fica em destaque (borda e selo em alerta)."""
CHANNEL_LABELS: Final = {"whatsapp": "WhatsApp", "telegram": "Telegram", "web": "Web"}
SIMULATED_LABEL: Final = "Simulador"
_DIGITS: Final = re.compile(r"\D")


def waiting_label(created: datetime, now: datetime) -> str:
    """ "Esperando há 4 min", "há 2 h 5 min", "há 3 dias"."""
    minutes = max(int((now - created).total_seconds() // 60), 0)
    if minutes < 60:  # noqa: PLR2004
        return f"Esperando há {minutes} min"
    hours, rest = divmod(minutes, 60)
    if hours < 24:  # noqa: PLR2004
        return f"Esperando há {hours} h" + (f" {rest} min" if rest else "")
    return f"Esperando há {plural(hours // 24, 'dia', 'dias')}"


def waiting_long(created: datetime, now: datetime) -> bool:
    return now - created > WAIT_LONG


def channel_label(channel: str, *, simulated: bool) -> str:
    return SIMULATED_LABEL if simulated else CHANNEL_LABELS.get(channel, channel)


def wa_link(phone_e164: str | None) -> str | None:
    """`https://wa.me/<E.164 sem +>` (decisão 1 do handoff). `None` sem telefone."""
    digits = _DIGITS.sub("", phone_e164 or "")
    return f"https://wa.me/{digits}" if digits else None


def can_contact(*, is_manager: bool, assumed_by_me: bool) -> bool:
    """Telefone/chat e WhatsApp: o gestor sempre; o corretor só na passagem que assumiu."""
    return is_manager or assumed_by_me


def can_set_outcome(*, status: str, is_manager: bool, assumed_by_me: bool) -> bool:
    """Desfecho (decisão 2): passagem já assumida; gestor ou quem a assumiu."""
    return status != "open" and (is_manager or assumed_by_me)


def _nights(order: Mapping[str, Any]) -> int | None:
    try:
        nights = (
            date.fromisoformat(order["check_out"]) - date.fromisoformat(order["check_in"])
        ).days
    except (KeyError, TypeError, ValueError):
        return None
    return nights if nights > 0 else None


def option_estimate(order: Mapping[str, Any], row: Mapping[str, Any] | None) -> str | None:
    """Valor da opção escolhida como a busca mostrou ao cliente (linha de `search_result`).
    Sem linha da busca, não há valor (o cartão mostra só o imóvel)."""
    if not row:
        return None
    modality = order.get("modality")
    if row.get("total_cents") is not None:
        nights = _nights(order)
        suffix = f" por {plural(nights, 'noite', 'noites')}" if nights else " pela estadia"
        return f"{brl(int(row['total_cents']))}{suffix}"
    if row.get("price_cents") is None:
        return None
    price = brl(int(row["price_cents"]))
    if modality == "venda":
        return f"Valor de venda: {price}"
    if modality == "locacao_anual":
        return f"Aluguel: {price} por mês"
    return price
