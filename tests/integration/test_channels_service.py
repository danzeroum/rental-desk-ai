# ruff: noqa: F811 - a fixture `keyring` vem de test_pipeline
"""Serviço de canais (D061) direto, sem o painel: estados, mensagens de erro claras e limpeza."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.adapters.telegram import BotInfo, FakeTelegramGateway
from app.adapters.whatsapp import GatewayError
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.models import Contact, TenantChannel
from app.workers.channels import (
    BROKER_TELEGRAM_LABEL,
    TELEGRAM,
    ChannelError,
    TelegramStatus,
    connect_telegram,
    contact_channel_enabled,
    disconnect_telegram,
    guest_label,
    inbound_channel,
    save_telegram,
    telegram_status,
    telegram_target,
)
from tests.factories import create_tenant
from tests.integration.test_pipeline import Sessions, keyring  # noqa: F401 - fixture

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
TOKEN = "333333333:CCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCC"
HTTPS = "https://rental.exemplo"


async def _tenant(ops: Sessions) -> uuid.UUID:
    return await create_tenant(ops, "Imobiliária Canais")


async def _save(
    app: Sessions, keyring: Keyring, tenant_id: uuid.UUID, *, enabled: bool = True,
    token_raw: str = "", allowed_raw: str = "",
) -> None:  # fmt: skip
    async with tenant_session(app, tenant_id) as session:
        await save_telegram(
            session, keyring, tenant_id, enabled=enabled, token_raw=token_raw,
            allowed_raw=allowed_raw, user_id=None,
        )  # fmt: skip


def _bot_id() -> int:
    """Um bot só pode estar em uma imobiliária: cada execução usa um id novo."""
    return 10_000_000 + uuid.uuid4().int % 89_999_999


def test_status_labels() -> None:
    base = TelegramStatus(True, True, "rita_bot", True, [], None, None)
    assert base.state == "Conectado" and base.link == "https://t.me/rita_bot"
    assert TelegramStatus(False, True, None, True, [], None, None).state == "Desativado"
    assert TelegramStatus(True, False, None, False, [], None, None).state == "Aguardando token"
    assert TelegramStatus(True, True, None, False, [], None, None).state.startswith("Token salvo")
    assert TelegramStatus(True, True, None, False, [], None, None).link is None
    assert guest_label(TELEGRAM, None, "123") == "Telegram 123"
    assert guest_label("whatsapp", "+5511", None) == "+5511"
    assert "Telegram" in BROKER_TELEGRAM_LABEL


async def test_clear_errors_before_and_during_connection(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id = await _tenant(ops_sessions)
    fake = FakeTelegramGateway(bots={TOKEN: BotInfo(_bot_id(), "canais_bot")})

    async def connect(base: str = HTTPS) -> BotInfo:
        return await connect_telegram(
            app_sessions,
            keyring,
            fake,
            tenant_id,
            public_base_url=base,
            now=NOW,
        )

    with pytest.raises(ChannelError, match="HTTPS"):
        await connect("http://rental.exemplo")
    with pytest.raises(ChannelError, match="cole o token"):
        await connect()  # nada salvo ainda
    bad_inputs: tuple[tuple[dict[str, str], str], ...] = (
        ({"allowed_raw": "12, abc"}, "chat id inválido"),
        ({"allowed_raw": ",".join(str(i) for i in range(60))}, "no máximo"),
        ({"token_raw": "123:curto"}, "não parece de um bot"),
    )
    for bad, message in bad_inputs:
        with pytest.raises(ChannelError, match=message):
            await _save(
                app_sessions, keyring, tenant_id, token_raw=bad.get("token_raw", ""),
                allowed_raw=bad.get("allowed_raw", ""),
            )  # fmt: skip
    await _save(app_sessions, keyring, tenant_id, enabled=False)
    with pytest.raises(ChannelError, match="cole o token"):
        await connect()  # linha existe, sem token
    await _save(app_sessions, keyring, tenant_id, token_raw=TOKEN, allowed_raw="5, 6")
    async with tenant_session(app_sessions, tenant_id) as session:
        status = await telegram_status(session)
    assert status.has_token and status.allowed_chat_ids == [5, 6] and not status.registered

    fake.fail_with = GatewayError("Telegram respondeu 401: Unauthorized", retryable=False)
    with pytest.raises(ChannelError, match="não aceitou o token"):
        await connect()
    fake.fail_with = None

    async def refuse(token: str, url: str, secret: str) -> None:
        raise GatewayError("Telegram respondeu 400: bad webhook", retryable=False)

    fake.set_webhook = refuse  # type: ignore[method-assign]
    with pytest.raises(ChannelError, match="não registrou o webhook"):
        await connect()


async def test_disconnect_survives_telegram_errors_and_clears_everything(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id = await _tenant(ops_sessions)
    fake = FakeTelegramGateway(bots={TOKEN: BotInfo(_bot_id(), "canais2_bot")})
    await disconnect_telegram(app_sessions, keyring, fake, tenant_id)
    await _save(app_sessions, keyring, tenant_id, token_raw=TOKEN)
    bot = await connect_telegram(
        app_sessions,
        keyring,
        fake,
        tenant_id,
        public_base_url=HTTPS,
        now=NOW,
    )
    assert bot.username == "canais2_bot"
    async with tenant_session(app_sessions, tenant_id) as session:
        row = await session.scalar(select(TenantChannel))
        assert row is not None
        found = await inbound_channel(session, keyring, tenant_id, row.id)
        contact = Contact(tenant_id=tenant_id, channel=TELEGRAM, channel_id=row.id,
                          external_user_id="77")  # fmt: skip
        assert await contact_channel_enabled(session, contact)
        target = await telegram_target(session, keyring, tenant_id, contact)
        missing = await telegram_target(
            session,
            keyring,
            tenant_id,
            Contact(tenant_id=tenant_id, channel=TELEGRAM),
        )
    assert found is not None and found.enabled and found.secret
    assert target is not None and target.token == TOKEN and target.chat_id == 77
    assert missing is None

    fake.fail_with = GatewayError("rede", retryable=True)
    await disconnect_telegram(app_sessions, keyring, fake, tenant_id)
    async with tenant_session(app_sessions, tenant_id) as session:
        row = await session.get(TenantChannel, row.id)
        assert row is not None
        assert (row.credentials_enc, row.webhook_secret_enc, row.bot_username) == (None,) * 3
        assert not row.enabled and not await contact_channel_enabled(session, contact)
        assert await telegram_target(session, keyring, tenant_id, contact) is None
