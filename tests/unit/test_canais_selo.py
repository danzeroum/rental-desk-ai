"""D074: selo do cartão do Telegram em Canais (mesmo critério de "parado" do menu e do Início)."""

from __future__ import annotations

from app.web.routes_channels import _telegram_badge
from app.workers.channels import TelegramStatus


def _status(*, enabled: bool, token: bool, registered: bool) -> TelegramStatus:
    return TelegramStatus(enabled, token, "bot" if registered else None, registered, [], None, None)


def test_badge_active_stopped_or_off() -> None:
    assert _telegram_badge(_status(enabled=True, token=True, registered=True)) == ("ok", "Ativo")
    assert _telegram_badge(_status(enabled=True, token=True, registered=False)) == (
        "erro",
        "Parado",
    )
    assert _telegram_badge(_status(enabled=True, token=False, registered=False))[1] == "Parado"
    off = _status(enabled=False, token=True, registered=True)
    assert _telegram_badge(off) == ("sem-ponto", "Desligado")
