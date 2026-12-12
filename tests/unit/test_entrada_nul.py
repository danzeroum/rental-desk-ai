"""Bug achado pela bateria do piloto: byte nulo (`\\x00`) no texto virava erro 500 (o Postgres
recusa NUL em `text`). Agora a equipe recebe 422 com mensagem clara, e o texto que chega do
cliente (WhatsApp, Telegram) perde o NUL em vez de travar a gravação, o que faria a Meta
reenviar sem fim."""

from __future__ import annotations

from app.adapters.telegram import parse_update
from app.adapters.whatsapp_webhook import parse_webhook
from app.domain import media
from app.domain.app_rules import INVALID_CHARACTER, text_problem
from tests.unit.test_telegram_adapter import update
from tests.unit.test_whatsapp_webhook import payload


def test_team_text_and_caption_with_nul_are_refused_clearly() -> None:
    assert text_problem("oi\x00tudo bem") == INVALID_CHARACTER
    assert text_problem("oi, tudo bem") is None
    assert media.caption_problem("vista\x00") is not None
    assert media.caption_problem("vista") is None


def test_guest_text_loses_the_nul_on_every_channel() -> None:
    item = {"from": "5511999990000", "id": "w1", "type": "text", "text": {"body": "o\x00i"}}
    (msg,) = parse_webhook(payload(item)).messages
    assert msg.text == "oi"
    only_nul = {"from": "5511999990000", "id": "w2", "type": "text", "text": {"body": "\x00"}}
    (empty,) = parse_webhook(payload(only_nul)).messages
    assert empty.text is None
    parsed = parse_update(update("bo\x00m dia"))
    assert parsed is not None and parsed.text == "bom dia"
