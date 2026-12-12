"""D102: imagem recebida do cliente — leitura da foto do Telegram, download pela Bot API sem
vazar o token, e a situação que o painel e o app mostram (recebida, baixando, não recebida,
arquivo que o sistema não abre)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest

from app.adapters.telegram import MAX_PHOTO_BYTES, BotApiGateway, parse_update
from app.adapters.whatsapp import GatewayError
from app.api.app.views import message_json
from app.domain import media
from app.models import ConversationMedia, Message
from app.models.enums import Direction, MessageKind, MessageOrigin
from app.web.routes_conversa import _timeline_item
from tests.unit.test_telegram_adapter import TOKEN, update

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def test_telegram_photo_picks_the_largest_size_within_5_mb_and_keeps_the_caption() -> None:
    photo = [
        {"file_id": "P-S", "width": 90, "height": 90, "file_size": 2_000},
        {"file_id": "P-M", "width": 800, "height": 800, "file_size": 120_000},
        {"file_id": "P-XL", "width": 5000, "height": 5000, "file_size": MAX_PHOTO_BYTES + 1},
    ]
    parsed = parse_update(update(None, photo=photo, caption="  Fachada  "))
    assert parsed is not None
    assert (parsed.photo_file_id, parsed.text, parsed.unsupported) == ("P-M", "Fachada", None)
    assert "P-M" not in repr(parsed)  # a referência fica fora dos logs


def test_telegram_photo_without_caption_or_too_large() -> None:
    plain = parse_update(update(None, photo=[{"file_id": "A", "width": 1, "height": 1}]))
    assert plain is not None and plain.photo_file_id == "A" and plain.text is None
    huge = [{"file_id": "B", "width": 9, "height": 9, "file_size": MAX_PHOTO_BYTES + 1}]
    too_big = parse_update(update(None, photo=huge))
    assert too_big is not None and too_big.photo_file_id is None
    assert too_big.unsupported == "photo"  # vira "arquivo que o sistema não abre"
    video = parse_update(update(None, video={"file_id": "V"}, caption="vídeo"))
    assert video is not None and video.photo_file_id is None and video.text is None


async def test_download_file_uses_get_file_and_never_leaks_the_token() -> None:
    seen: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("/getFile"):
            return httpx2.Response(200, json={"ok": True, "result": {
                "file_id": "F", "file_path": "photos/file_7.jpg", "file_size": 3}})  # fmt: skip
        return httpx2.Response(200, content=b"JPG")

    gateway = BotApiGateway(transport=httpx2.MockTransport(handler))
    assert await gateway.download_file(TOKEN, "F") == b"JPG"
    assert seen == [f"/bot{TOKEN}/getFile", f"/file/bot{TOKEN}/photos/file_7.jpg"]


@pytest.mark.parametrize(
    "result",
    [
        {"file_path": "../../etc/passwd", "file_size": 3},
        {"file_size": 3},
        {"file_path": "photos/x.jpg", "file_size": MAX_PHOTO_BYTES + 1},
    ],
)
async def test_download_file_refuses_odd_paths_and_large_files(result: dict[str, Any]) -> None:
    downloads: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/getFile"):
            return httpx2.Response(200, json={"ok": True, "result": result})
        downloads.append(request.url.path)
        return httpx2.Response(200, content=b"x")

    gateway = BotApiGateway(transport=httpx2.MockTransport(handler))
    with pytest.raises(GatewayError) as error:
        await gateway.download_file(TOKEN, "F")
    assert downloads == [] and TOKEN not in str(error.value)


async def test_download_errors_and_oversized_bodies_hide_the_token() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/getFile"):
            return httpx2.Response(200, json={"ok": True, "result": {"file_path": "p/a.jpg"}})
        return httpx2.Response(200, content=b"x" * (MAX_PHOTO_BYTES + 1))

    with pytest.raises(GatewayError) as large:
        await BotApiGateway(transport=httpx2.MockTransport(handler)).download_file(TOKEN, "F")
    assert not large.value.retryable and TOKEN not in str(large.value)

    def gone(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/getFile"):
            return httpx2.Response(200, json={"ok": True, "result": {"file_path": "p/a.jpg"}})
        return httpx2.Response(502)

    gateway = BotApiGateway(transport=httpx2.MockTransport(gone))
    with pytest.raises(GatewayError) as failed:
        await gateway.download_file(TOKEN, "F")
    assert failed.value.retryable and failed.value.status == 502
    assert TOKEN not in str(failed.value)


def test_image_status_rules() -> None:
    assert media.image_status(stored=True, channel_ref=True) == media.RECEIVED
    assert media.image_status(stored=False, channel_ref=True) == media.PENDING
    assert media.image_status(stored=False, channel_ref=False) == media.NOT_RECEIVED
    assert media.image_notice(media.RECEIVED) is None
    assert media.image_notice(media.PENDING) == media.PENDING_NOTICE
    assert media.image_notice(media.NOT_RECEIVED) == media.NOT_RECEIVED_NOTICE


def _inbound(kind: MessageKind, *, ref: str | None = None, body: str | None = None) -> Message:
    return Message(
        id=uuid.uuid4(), conversation_id=uuid.uuid4(), direction=Direction.INBOUND,
        kind=kind.value, body=body, media_ref=ref, created_at=NOW, origin=MessageOrigin.GUEST,
    )  # fmt: skip


def _record(message: Message) -> ConversationMedia:
    return ConversationMedia(
        id=uuid.uuid4(), message_id=message.id, conversation_id=message.conversation_id,
        storage_key="k", mime_type="image/jpeg", size_bytes=10, sha256="0" * 64,
        expires_at=NOW, purged_at=None,
    )  # fmt: skip


def test_app_json_tells_received_pending_not_received_and_unsupported() -> None:
    received = _inbound(MessageKind.IMAGE, body="Vista")
    record = _record(received)
    body = message_json(received, {}, record)
    assert (body["kind"], body["image_status"], body["text"]) == ("image", "received", "Vista")
    assert body["image"]["url"] == f"/api/v1/app/midias/{record.id}"
    pending = message_json(_inbound(MessageKind.IMAGE, ref="META-1"), {})
    assert (pending["image"], pending["image_status"]) == (None, "pending")
    assert "META-1" not in str(pending)  # a referência do canal nunca vai para o app
    lost = message_json(_inbound(MessageKind.IMAGE), {})
    assert lost["image_status"] == "not_received"
    other = message_json(_inbound(MessageKind.OTHER), {})
    assert (other["kind"], other["image_status"]) == ("media", None)
    text = message_json(_inbound(MessageKind.TEXT, body="Oi"), {})
    assert (text["kind"], text["image_status"]) == ("text", None)


def test_panel_timeline_shows_the_same_notices() -> None:
    received = _inbound(MessageKind.IMAGE)
    assert _timeline_item(received, {}, "Cliente", _record(received))["notice"] is None
    pending = _timeline_item(_inbound(MessageKind.IMAGE, ref="X"), {}, "Cliente")
    assert pending["notice"] == media.PENDING_NOTICE
    lost = _timeline_item(_inbound(MessageKind.IMAGE), {}, "Cliente")
    assert lost["notice"] == media.NOT_RECEIVED_NOTICE
    other = _timeline_item(_inbound(MessageKind.OTHER), {}, "Cliente")
    assert other["notice"] == media.UNSUPPORTED_MEDIA_NOTICE
    assert _timeline_item(_inbound(MessageKind.TEXT, body="Oi"), {}, "Cliente")["notice"] is None
