"""D102: imagem recebida do cliente (WhatsApp e Telegram), do webhook ao disco.

O webhook só guarda a referência do canal; o worker baixa pela API oficial, passa pelo mesmo
`sanitize` da imagem enviada (EXIF/GPS fora), grava com retenção, apaga a referência e registra
no `audit_log` só ids e hash. Recusada, indisponível ou imobiliária fora de serviço: nada vai
para o disco e a conversa mostra "não recebida". FORCE RLS entre imobiliárias."""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select, update
from structlog.testing import capture_logs

from app.adapters.media_storage import LocalMediaStorage
from app.adapters.telegram import BotInfo, FakeTelegramGateway
from app.adapters.transcriber import FakeTranscriber
from app.adapters.whatsapp import Channel, FakeWhatsAppGateway, GatewayError, Media
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.demo import seed_listing_demo
from app.domain import media
from app.models import AuditLog, ConversationMedia, Message, Tenant
from app.models.enums import Direction, MessageKind, TenantStatus
from app.workers.inbound_media import InboundMediaReceiver
from app.workers.processor import ConversationProcessor, RecordingHandler, utcnow
from tests.factories import create_tenant
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_chat_midia_e_endereco import assert_clean, photo
from tests.integration.test_live_simulator import Worker
from tests.integration.test_telegram_channel import (
    NOW,
    TOKEN_A,
    _connect,
    _messages,
    new_chat,
)
from tests.integration.test_telegram_channel import post as telegram_post
from tests.integration.test_webhook_flow import (  # noqa: F401 - fixtures
    GUEST,
    Sessions,
    client,
    keyring,
    later_queue,
    post,
    redis,
    tenant,
    webhook,
)

pytestmark = pytest.mark.integration
CAPTION = "Olha a vista da varanda"


class CountingGateway(FakeWhatsAppGateway):
    """O fake da Meta, contando os downloads (imobiliária suspensa não pode baixar)."""

    fetched: list[str]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.fetched = []

    async def fetch_media(self, channel: Channel, media_id: str) -> Media:
        self.fetched.append(media_id)
        return await super().fetch_media(channel, media_id)


def image_item(mid: str, media_id: str, caption: str | None = CAPTION) -> dict[str, Any]:
    image: dict[str, Any] = {"id": media_id, "mime_type": "image/jpeg"}
    if caption:
        image["caption"] = caption
    return {"from": GUEST, "id": mid, "timestamp": str(int(time.time())), "type": "image",
            "image": image}  # fmt: skip


def receiver(
    app: Sessions, keyring: Keyring, gateway: FakeWhatsAppGateway, root: Path,  # noqa: F811
    telegram: FakeTelegramGateway | None = None,
) -> InboundMediaReceiver:  # fmt: skip
    return InboundMediaReceiver(
        sessions=app, gateway=gateway, keyring=keyring, storage=LocalMediaStorage(root),
        clock=utcnow, telegram=telegram, retention_days=30,
    )  # fmt: skip


async def run_worker(
    app: Sessions, redis: Redis, keyring: Keyring, gateway: FakeWhatsAppGateway,  # noqa: F811
    root: Path,
) -> RecordingHandler:  # fmt: skip
    queue = later_queue(redis)
    await queue.ensure_groups()
    handler = RecordingHandler()
    processor = ConversationProcessor(
        sessions=app, queue=queue, gateway=gateway, transcriber=FakeTranscriber(),
        keyring=keyring, handler=handler, media=receiver(app, keyring, gateway, root),
    )  # fmt: skip
    await queue.pump()
    for job in await queue.read("t", block_ms=10):
        await processor.process(job.tenant_id, job.conversation_id)
    return handler


async def rows(app: Sessions, tenant_id: uuid.UUID, model: Any) -> list[Any]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(select(model)))


async def audits(app: Sessions, tenant_id: uuid.UUID, event: str) -> list[AuditLog]:
    async with tenant_session(app, tenant_id) as session:
        found = await session.scalars(select(AuditLog).where(AuditLog.event_type == event))
        return list(found)


def files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()]


async def test_whatsapp_image_is_downloaded_cleaned_and_kept_private(
    client: TestClient, settings: Settings, tenant: tuple[uuid.UUID, str],  # noqa: F811
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,  # noqa: F811
    keyring: Keyring, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    tenant_id, pnid = tenant
    assert post(client, settings, webhook(pnid, image_item("wamid.img1", "META-IMG-1"))) == 200
    (pending,) = await rows(app_sessions, tenant_id, Message)
    assert (pending.kind, pending.media_ref) == (MessageKind.IMAGE, "META-IMG-1")
    gateway = FakeWhatsAppGateway(media={"META-IMG-1": Media(photo((640, 480)), "image/jpeg")})
    with capture_logs() as logs:
        handler = await run_worker(app_sessions, redis, keyring, gateway, tmp_path)

    assert handler.batches[0].messages[0].text == CAPTION  # a legenda segue para o assistente
    (message,) = await rows(app_sessions, tenant_id, Message)
    assert message.media_ref is None  # a referência da Meta não fica no banco
    (record,) = await rows(app_sessions, tenant_id, ConversationMedia)
    assert record.message_id == message.id and record.mime_type == "image/jpeg"
    assert record.storage_key.startswith(f"{tenant_id}/") and record.purged_at is None
    assert (record.expires_at - record.created_at).days in {29, 30}
    (stored,) = files(tmp_path)
    content = stored.read_bytes()
    assert_clean(content)
    assert len(content) == record.size_bytes and stored.stat().st_mode & 0o077 == 0
    (audit,) = await audits(app_sessions, tenant_id, "inbound_image_received")
    assert audit.payload["media_id"] == str(record.id)
    assert audit.payload["sha256"] == record.sha256
    flat = str(audit.payload) + str(logs)
    assert GUEST not in flat and CAPTION not in flat and "META-IMG-1" not in flat

    other = await create_tenant(ops_sessions)  # FORCE RLS: outra imobiliária não vê
    assert await rows(app_sessions, other, ConversationMedia) == []


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"%PDF-1.7 isto nao e uma imagem", "media_unsupported_type"),
        (b"\xff\xd8\xff" + b"0" * (media.MAX_BYTES + 1), "media_too_large"),
        (None, "download_failed"),
    ],
)
async def test_rejected_or_unavailable_image_never_reaches_the_disk(
    client: TestClient, settings: Settings, tenant: tuple[uuid.UUID, str],  # noqa: F811
    app_sessions: Sessions, redis: Redis, keyring: Keyring, tmp_path: Path,  # noqa: F811
    content: bytes | None, reason: str,
) -> None:  # fmt: skip
    tenant_id, pnid = tenant
    post(client, settings, webhook(pnid, image_item("wamid.bad", "META-BAD")))
    available = {} if content is None else {"META-BAD": Media(content, "image/jpeg")}
    handler = await run_worker(
        app_sessions, redis, keyring, FakeWhatsAppGateway(media=available), tmp_path
    )
    assert len(handler.batches) == 1  # a conversa segue: o assistente ainda lê a legenda
    assert await rows(app_sessions, tenant_id, ConversationMedia) == []
    assert files(tmp_path) == []
    (message,) = await rows(app_sessions, tenant_id, Message)
    assert message.media_ref is None
    (audit,) = await audits(app_sessions, tenant_id, "inbound_image_not_received")
    assert audit.payload["reason"] == reason


async def test_inactive_tenant_does_not_download_the_image(
    client: TestClient, settings: Settings, tenant: tuple[uuid.UUID, str],  # noqa: F811
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,  # noqa: F811
    keyring: Keyring, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    tenant_id, pnid = tenant
    post(client, settings, webhook(pnid, image_item("wamid.susp", "META-SUSP")))
    async with ops_sessions() as session, session.begin():
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(status=TenantStatus.SUSPENDED)
        )
    gateway = CountingGateway(media={"META-SUSP": Media(photo(), "image/jpeg")})
    handler = await run_worker(app_sessions, redis, keyring, gateway, tmp_path)
    assert gateway.fetched == [] and handler.batches == [] and files(tmp_path) == []
    (message,) = await rows(app_sessions, tenant_id, Message)
    assert message.media_ref is None
    (audit,) = await audits(app_sessions, tenant_id, "inbound_image_not_received")
    assert audit.payload["reason"] == "tenant_inactive"


async def test_redelivered_image_is_kept_only_once(
    client: TestClient, settings: Settings, tenant: tuple[uuid.UUID, str],  # noqa: F811
    app_sessions: Sessions, keyring: Keyring, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    tenant_id, pnid = tenant
    post(client, settings, webhook(pnid, image_item("wamid.dup", "META-DUP")))
    (message,) = await rows(app_sessions, tenant_id, Message)
    gateway = FakeWhatsAppGateway(media={"META-DUP": Media(photo(), "image/jpeg")})
    media_receiver = receiver(app_sessions, keyring, gateway, tmp_path)
    copy = Message(id=message.id, conversation_id=message.conversation_id,
                   kind=MessageKind.IMAGE, media_ref="META-DUP")  # fmt: skip
    assert await media_receiver.receive(tenant_id, [message]) == 1
    assert await media_receiver.receive(tenant_id, [copy]) == 0  # outro worker, mesma mensagem
    assert len(await rows(app_sessions, tenant_id, ConversationMedia)) == 1
    assert len(files(tmp_path)) == 1  # o arquivo do segundo download foi apagado


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as panel_page:
        yield panel_page


async def test_telegram_photo_is_downloaded_and_cleaned(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,  # noqa: F811
    keyring: Keyring, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    bots = FakeTelegramGateway(bots={TOKEN_A: BotInfo(7001, "rita_teste_bot")})
    panel.app.state.telegram = bots
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    channel, secret = await _connect(panel, app_sessions, demo.tenant_id, TOKEN_A)
    chat = new_chat()
    bots.files["FILE-BIG"] = photo((800, 600))
    body = {"update_id": 9, "message": {
        "message_id": 9, "date": 1_764_860_000, "caption": "Fachada",
        "chat": {"id": chat, "type": "private"},
        "from": {"id": chat, "is_bot": False, "first_name": "Cliente"},
        "photo": [{"file_id": "FILE-SMALL", "width": 90, "height": 60, "file_size": 1200},
                  {"file_id": "FILE-BIG", "width": 800, "height": 600, "file_size": 90_000}],
    }}  # fmt: skip
    assert telegram_post(panel, channel, secret, body).json() == {"status": "ok"}
    gateway = FakeWhatsAppGateway()
    worker = Worker(
        app_sessions, redis, keyring, telegram=bots,
        media=receiver(app_sessions, keyring, gateway, tmp_path, telegram=bots),
    )  # fmt: skip
    await worker.drain()
    (message,) = await _messages(
        app_sessions, demo.tenant_id, chat, Message.direction == Direction.INBOUND
    )
    assert (message.kind, message.body, message.media_ref) == (MessageKind.IMAGE, "Fachada", None)
    async with tenant_session(app_sessions, demo.tenant_id) as session:
        record = await session.scalar(
            select(ConversationMedia).where(ConversationMedia.message_id == message.id)
        )
    assert record is not None
    (stored,) = [p for p in files(tmp_path) if p.name.startswith(str(record.id))]
    assert_clean(stored.read_bytes())


async def test_whatsapp_gateway_error_is_logged_without_the_reference(
    client: TestClient, settings: Settings, tenant: tuple[uuid.UUID, str],  # noqa: F811
    app_sessions: Sessions, redis: Redis, keyring: Keyring, tmp_path: Path,  # noqa: F811
) -> None:  # fmt: skip
    tenant_id, pnid = tenant
    post(client, settings, webhook(pnid, image_item("wamid.err", "META-ERR")))

    class Broken(FakeWhatsAppGateway):
        async def fetch_media(self, channel: Channel, media_id: str) -> Media:
            raise GatewayError("Meta respondeu 500", retryable=True, status=500)

    with capture_logs() as logs:
        await run_worker(app_sessions, redis, keyring, Broken(), tmp_path)
    failed = [e for e in logs if e["event"] == "imagem_recebida_falhou"]
    assert failed and failed[0]["status"] == 500 and "META-ERR" not in str(logs)
    (audit,) = await audits(app_sessions, tenant_id, "inbound_image_not_received")
    assert audit.payload["reason"] == "download_failed"
