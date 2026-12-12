"""Adaptador do Telegram (D061): leitura do update, segredo do webhook, chats do piloto,
formatação de saída e erros da Bot API sem vazar o token."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest

from app.adapters.telegram import (
    MAX_TEXT,
    BotApiGateway,
    FakeTelegramGateway,
    chat_allowed,
    chunks_html,
    external_id,
    mask_chat_id,
    parse_chat_ids,
    parse_update,
    secret_matches,
    split_text,
    to_html,
)
from app.adapters.whatsapp import GatewayError
from app.core.masking import mask_pii

TOKEN = "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw"


def update(text: str | None = "Oi", **extra: Any) -> dict[str, Any]:
    message: dict[str, Any] = {
        "message_id": 42, "date": 1_764_860_000,
        "chat": {"id": 987654321, "type": "private"},
        "from": {"id": 987654321, "is_bot": False, "first_name": "Ana", "username": "ana_t"},
    }  # fmt: skip
    if text is not None:
        message["text"] = text
    message.update(extra)
    return {"update_id": 1001, "message": message}


def test_parse_private_text_message() -> None:
    parsed = parse_update(update("Quero comprar um apartamento"))
    assert parsed is not None
    assert (parsed.chat_id, parsed.message_id, parsed.update_id) == (987654321, 42, 1001)
    assert parsed.text == "Quero comprar um apartamento" and parsed.first_name == "Ana"
    assert parsed.username == "ana_t" and parsed.unsupported is None
    assert parsed.timestamp == datetime.fromtimestamp(1_764_860_000, tz=UTC)
    assert "987654321" not in repr(parsed) and "Ana" not in repr(parsed)  # fora dos logs


def test_start_command_is_a_greeting_and_media_is_flagged() -> None:
    for command in ("/start", "/start abc", "/start@rita_bot", "/START"):
        start = parse_update(update(command))
        assert start is not None and start.text == "/start"
    voice = parse_update(update(None, voice={"file_id": "x"}))
    assert voice is not None and voice.text is None and voice.unsupported == "voice"
    photo = parse_update(update(None, photo=[{}]))
    assert photo is not None and photo.unsupported == "photo"


@pytest.mark.parametrize(
    "payload",
    [
        {"update_id": 1, "edited_message": update()["message"]},
        {"update_id": 1, "message": {**update()["message"], "chat": {"id": -100, "type": "group"}}},
        {
            "update_id": 1,
            "message": {**update()["message"], "from": {"id": 5, "is_bot": True}},
        },
        {"message": update()["message"]},
        {"update_id": 1, "message": {**update()["message"], "date": "ontem"}},
        {"update_id": 1, "message": "texto"},
    ],
)
def test_ignored_updates(payload: dict[str, Any]) -> None:
    assert parse_update(payload) is None


def test_secret_header_in_constant_time() -> None:
    assert secret_matches("s3cr3t-abc", "s3cr3t-abc")
    assert not secret_matches("s3cr3t-abc", "s3cr3t-abd")
    assert not secret_matches("s3cr3t-abc", None) and not secret_matches(None, "x")
    assert not secret_matches("a", "a" * 300)


def test_allowed_chats_for_the_pilot() -> None:
    assert parse_chat_ids("123, -456;123\n789") == [123, -456, 789]
    with pytest.raises(ValueError, match="chat id inválido"):
        parse_chat_ids("123, @ana")
    assert chat_allowed({}, 5) and chat_allowed({"allowed_chat_ids": []}, 5)
    assert chat_allowed({"allowed_chat_ids": [5, 6]}, 6)
    assert not chat_allowed({"allowed_chat_ids": [5]}, 6)


def test_ids_and_masks() -> None:
    assert external_id("r1", 10, 42) == "telegram:r1:10:42"
    assert mask_chat_id(987654321) == "…321"
    assert mask_pii(f"https://api.telegram.org/bot{TOKEN}/sendMessage").count("[TOKEN_BOT]") == 1


def test_html_formatting_never_breaks() -> None:
    assert to_html("*Casa Azul* (LT01)\nR$ 1.000 <promo> & mais") == (
        "<b>Casa Azul</b> (LT01)\nR$ 1.000 &lt;promo&gt; &amp; mais"
    )
    assert to_html("5 * 3 = 15") == "5 * 3 = 15"  # asterisco solto fica como texto
    long = "\n\n".join(f"*Casa {i}*\n" + "x" * 300 for i in range(40))
    parts = chunks_html(long)
    assert len(parts) > 1 and all(len(p) <= MAX_TEXT for p in parts)
    assert all(p.count("<b>") == p.count("</b>") for p in parts)
    assert split_text("a" * 10, 4) == ["aaaa", "aaaa", "aa"]


def gateway(handler: Any) -> tuple[BotApiGateway, list[float]]:
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    return BotApiGateway(transport=httpx2.MockTransport(handler), sleep=sleep), sleeps


async def test_send_message_uses_html_and_returns_id() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == f"/bot{TOKEN}/sendMessage"
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json={"ok": True, "result": {"message_id": 77}})

    bot, _ = gateway(handler)
    assert await bot.send_message(TOKEN, 987654321, "*Oi*") == 77
    assert seen[0]["parse_mode"] == "HTML" and seen[0]["text"] == "<b>Oi</b>"
    assert seen[0]["chat_id"] == 987654321


async def test_retryable_errors_retry_then_raise_without_token() -> None:
    calls = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(429, json={"ok": False, "description": "Too Many Requests"})

    bot, sleeps = gateway(handler)
    with pytest.raises(GatewayError) as caught:
        await bot.send_message(TOKEN, 1, "oi")
    assert calls == 3 and sleeps == [0.5, 1.0] and caught.value.retryable
    assert TOKEN not in str(caught.value) and "Too Many Requests" in str(caught.value)


async def test_blocked_bot_is_not_retried() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            403, json={"ok": False, "description": "Forbidden: bot was blocked by the user"}
        )

    bot, sleeps = gateway(handler)
    with pytest.raises(GatewayError) as caught:
        await bot.send_message(TOKEN, 1, "oi")
    assert not caught.value.retryable and caught.value.status == 403 and sleeps == []


async def test_network_failure_message_has_no_url() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError(f"falhou {request.url}")

    bot, _ = gateway(handler)
    with pytest.raises(GatewayError) as caught:
        await bot.get_me(TOKEN)
    assert caught.value.retryable and TOKEN not in str(caught.value)


async def test_get_me_and_webhook_registration() -> None:
    requests: dict[str, dict[str, Any]] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        requests[method] = json.loads(request.content or b"{}")
        if method == "getMe":
            result: Any = {"id": 7001, "is_bot": True, "username": "rita_bot"}
        else:
            result = True
        return httpx2.Response(200, json={"ok": True, "result": result})

    bot, _ = gateway(handler)
    info = await bot.get_me(TOKEN)
    assert (info.id, info.username, info.link) == (7001, "rita_bot", "https://t.me/rita_bot")
    await bot.set_webhook(TOKEN, "https://app.exemplo/webhooks/telegram/x", "seg")
    assert requests["setWebhook"]["secret_token"] == "seg"
    assert requests["setWebhook"]["allowed_updates"] == ["message"]
    await bot.delete_webhook(TOKEN)
    assert "deleteWebhook" in requests


async def test_not_a_bot_or_refused() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("getMe"):
            return httpx2.Response(200, json={"ok": True, "result": {"id": 1, "is_bot": False}})
        return httpx2.Response(200, json={"ok": False})

    bot, _ = gateway(handler)
    with pytest.raises(GatewayError, match="não é de um bot"):
        await bot.get_me(TOKEN)
    with pytest.raises(GatewayError, match="recusou"):
        await bot.delete_webhook(TOKEN)


async def test_fake_gateway_records_and_fails_on_demand() -> None:
    fake = FakeTelegramGateway()
    await fake.send_message(TOKEN, 5, "oi")
    assert fake.texts_to(5) == ["oi"]
    fake.fail_with = GatewayError("bloqueado", retryable=False, status=403)
    with pytest.raises(GatewayError):
        await fake.get_me(TOKEN)


async def test_send_photo_is_multipart_with_the_bytes_and_no_url() -> None:
    """D101: a foto vai como arquivo (multipart `sendPhoto`), nunca como URL nossa."""
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"ok": True, "result": {"message_id": 42}})

    content = b"\x89PNG\r\n\x1a\n" + b"p" * 32
    gw = BotApiGateway(transport=httpx2.MockTransport(handler))
    assert await gw.send_photo(TOKEN, "900000555", content, "image/png", "Vista") == 42
    (request,) = seen
    assert request.url.path.endswith("/sendPhoto")
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert content in request.content
    assert b'name="photo"' in request.content and b"Vista" in request.content
    assert b"https://" not in request.content.replace(TOKEN.encode(), b"")
