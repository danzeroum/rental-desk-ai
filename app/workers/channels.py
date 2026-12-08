"""Canais de atendimento por imobiliária (D061): WhatsApp, Telegram e, no futuro, web.

Tudo aqui roda sob RLS (`tenant_session`), menos a consulta da rota do webhook, que é global e
só devolve o tenant. O token do bot e o segredo do webhook ficam cifrados (`Keyring`, com o
tenant e o id do canal no contexto) e nunca voltam à tela nem aos logs.
"""

from __future__ import annotations

import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.telegram import BotInfo, TelegramGateway, parse_chat_ids
from app.adapters.whatsapp import GatewayError
from app.core.audit import append_audit
from app.core.crypto import Keyring
from app.core.logging import get_logger
from app.core.rls import global_session, tenant_session
from app.models import Contact, TenantChannel, TenantRoute, WhatsAppAccount

log = get_logger(__name__)

TELEGRAM: Final = "telegram"
WHATSAPP: Final = "whatsapp"
TOKEN_FORMAT: Final = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{30,64}$")
MAX_ALLOWED_CHATS: Final = 50
BOT_REFUSED: Final = (
    "o Telegram recusou o token ({exc}). Ele pode ter sido trocado no @BotFather: abra o "
    "@BotFather, envie /mybots, escolha o bot, toque em “API Token” e cole o token aqui de novo"
)
HTTPS_REQUIRED: Final = (
    "o endereço público do sistema (PUBLIC_BASE_URL) precisa ser HTTPS; fale com o suporte"
)


class ChannelError(Exception):
    """Mensagem para o painel: o que o gestor precisa corrigir."""


def token_context(tenant_id: uuid.UUID, channel_id: uuid.UUID) -> str:
    return f"telegram_token:{tenant_id}:{channel_id}"


def secret_context(tenant_id: uuid.UUID, channel_id: uuid.UUID) -> str:
    return f"telegram_webhook_secret:{tenant_id}:{channel_id}"


def webhook_url(public_base_url: str, channel_id: uuid.UUID) -> str:
    return f"{public_base_url.rstrip('/')}/webhooks/telegram/{channel_id}"


TELEGRAM_SUBJECT_PREFIX: Final = "telegram:"
BROKER_TELEGRAM_LABEL: Final = "cliente do Telegram (dados no painel)"


def guest_label(channel: str, phone: str | None, external_user_id: str | None) -> str | None:
    """Como o hóspede aparece no painel: telefone no WhatsApp; no Telegram, o id do chat (é o
    que o gestor usa para exportar ou apagar os dados do titular)."""
    if channel == TELEGRAM and external_user_id:
        return f"Telegram {external_user_id}"
    return phone


async def channel_row(session: AsyncSession, channel: str) -> TenantChannel | None:
    row: TenantChannel | None = await session.scalar(
        select(TenantChannel).where(TenantChannel.channel == channel)
    )
    return row


async def _ensure(session: AsyncSession, tenant_id: uuid.UUID, channel: str) -> TenantChannel:
    row = await channel_row(session, channel)
    if row is None:
        row = TenantChannel(tenant_id=tenant_id, channel=channel, enabled=True, config_json={})
        session.add(row)
        await session.flush()
    return row


# --- Painel: estado ----------------------------------------------------------------------


@dataclass(frozen=True)
class TelegramStatus:
    enabled: bool
    has_token: bool
    bot_username: str | None
    registered: bool
    allowed_chat_ids: list[int]
    last_inbound_at: datetime | None
    last_outbound_at: datetime | None

    @property
    def state(self) -> str:
        if not self.enabled:
            return "Desativado"
        if not self.has_token:
            return "Aguardando token"
        if not self.registered:
            return "Token salvo: falta testar e registrar o webhook"
        return "Conectado"

    @property
    def link(self) -> str | None:
        return BotInfo(0, self.bot_username).link if self.bot_username else None


@dataclass(frozen=True)
class WhatsAppStatus:
    display_phone: str | None
    enabled: bool


async def telegram_status(session: AsyncSession) -> TelegramStatus:
    row = await channel_row(session, TELEGRAM)
    if row is None:
        return TelegramStatus(False, False, None, False, [], None, None)
    return TelegramStatus(
        enabled=row.enabled, has_token=row.credentials_enc is not None,
        bot_username=row.bot_username, registered=row.webhook_registered_at is not None,
        allowed_chat_ids=[int(x) for x in row.config_json.get("allowed_chat_ids", [])],
        last_inbound_at=row.last_inbound_at, last_outbound_at=row.last_outbound_at,
    )  # fmt: skip


async def whatsapp_status(session: AsyncSession) -> WhatsAppStatus:
    account = await session.scalar(select(WhatsAppAccount).limit(1))
    row = await channel_row(session, WHATSAPP)
    return WhatsAppStatus(
        display_phone=account.display_phone if account else None,
        enabled=row is None or row.enabled,
    )


# --- Painel: alterações ------------------------------------------------------------------


def _clean_token(raw: str) -> str | None:
    token = raw.strip()
    if not token:
        return None
    if not TOKEN_FORMAT.match(token):
        raise ChannelError(
            "o token não parece de um bot do Telegram (formato 123456789:ABC…, copiado do "
            "@BotFather)"
        )
    return token


def _clean_chat_ids(raw: str) -> list[int]:
    try:
        ids = parse_chat_ids(raw)
    except ValueError as exc:
        raise ChannelError(f"{exc}; use números separados por vírgula") from exc
    if len(ids) > MAX_ALLOWED_CHATS:
        raise ChannelError(f"no máximo {MAX_ALLOWED_CHATS} chats autorizados no piloto")
    return ids


async def save_telegram(
    session: AsyncSession,
    keyring: Keyring,
    tenant_id: uuid.UUID,
    *,
    enabled: bool,
    token_raw: str,
    allowed_raw: str,
    user_id: uuid.UUID | None,
) -> None:
    """Liga/desliga, troca o token (vazio mantém o salvo) e a lista de chats do piloto."""
    token, allowed = _clean_token(token_raw), _clean_chat_ids(allowed_raw)
    row = await _ensure(session, tenant_id, TELEGRAM)
    row.enabled = enabled
    row.config_json = {**row.config_json, "allowed_chat_ids": allowed}
    if token is not None:
        row.credentials_enc = keyring.encrypt(token, context=token_context(tenant_id, row.id))
        secret = secrets.token_urlsafe(32)
        row.webhook_secret_enc = keyring.encrypt(secret, context=secret_context(tenant_id, row.id))
        row.external_account_id = row.bot_username = row.webhook_registered_at = None
    await append_audit(
        session, tenant_id=tenant_id, event_type="settings_changed",
        payload={"user_id": str(user_id) if user_id else None, "channel": TELEGRAM,
                 "enabled": enabled, "token_changed": token is not None,
                 "allowed_chats": len(allowed)},
    )  # fmt: skip


def _token(keyring: Keyring, tenant_id: uuid.UUID, row: TenantChannel) -> str:
    if row.credentials_enc is None:
        raise ChannelError("cole o token do bot (@BotFather) e salve antes de testar")
    return keyring.decrypt(row.credentials_enc, context=token_context(tenant_id, row.id))


async def connect_telegram(
    sessions: async_sessionmaker[AsyncSession],
    keyring: Keyring,
    gateway: TelegramGateway,
    tenant_id: uuid.UUID,
    *,
    public_base_url: str,
    now: datetime,
) -> BotInfo:
    """`getMe` + `setWebhook`: confere o token, prende o bot a esta imobiliária e registra a
    URL pública (HTTPS) com o segredo do cabeçalho."""
    if not public_base_url.startswith("https://"):
        raise ChannelError(HTTPS_REQUIRED)
    async with tenant_session(sessions, tenant_id) as session:
        row = await channel_row(session, TELEGRAM)
        if row is None:
            raise ChannelError("cole o token do bot (@BotFather) e salve antes de testar")
        token, channel_id = _token(keyring, tenant_id, row), row.id
        secret = keyring.decrypt(
            row.webhook_secret_enc or b"", context=secret_context(tenant_id, row.id)
        )
    try:
        bot = await gateway.get_me(token)
    except GatewayError as exc:
        raise ChannelError(BOT_REFUSED.format(exc=exc)) from exc
    try:
        async with tenant_session(sessions, tenant_id) as session:
            row = await session.get(TenantChannel, channel_id, with_for_update=True)
            if row is None:  # pragma: no cover - apagada entre as duas transações
                raise ChannelError("canal removido; salve o token de novo")
            row.external_account_id, row.bot_username = str(bot.id), bot.username
            await session.flush()
            await session.execute(
                insert(TenantRoute)
                .values(channel=TELEGRAM, external_id=str(channel_id), tenant_id=tenant_id)
                .on_conflict_do_nothing(index_elements=["channel", "external_id"])
            )
    except IntegrityError as exc:
        raise ChannelError(f"o bot @{bot.username} já está conectado a outra imobiliária") from exc
    try:
        await gateway.set_webhook(token, webhook_url(public_base_url, channel_id), secret)
    except GatewayError as exc:
        raise ChannelError(
            f"o token está salvo, mas o Telegram não registrou o webhook ({exc}). Tente "
            "“Conectar e testar” de novo em alguns minutos; se continuar, fale com o suporte"
        ) from exc
    async with tenant_session(sessions, tenant_id) as session:
        row = await session.get(TenantChannel, channel_id)
        if row is not None:
            row.webhook_registered_at = now
        await append_audit(
            session, tenant_id=tenant_id, event_type="channel_connected",
            payload={"channel": TELEGRAM, "bot_username": bot.username},
        )  # fmt: skip
    log.info("telegram_conectado", bot_username=bot.username)
    return bot


async def connect_telegram_in_one_step(
    sessions: async_sessionmaker[AsyncSession],
    keyring: Keyring,
    gateway: TelegramGateway,
    tenant_id: uuid.UUID,
    *,
    token_raw: str,
    allowed_raw: str | None,
    public_base_url: str,
    now: datetime,
    user_id: uuid.UUID | None,
) -> BotInfo:
    """“Conectar e testar” (D074): salva, testa, registra o webhook e liga o canal num POST.

    Token novo é conferido no Telegram (`getMe`) **antes** de ser gravado: recusado, nada muda e
    o token anterior continua valendo. Token vazio testa de novo o que já está salvo. Se o
    webhook falhar depois de o token novo ser aceito, ele fica salvo e o canal não é ligado.
    `allowed_raw=None` (formulário sem o campo) mantém a lista de chats do piloto."""
    token = _clean_token(token_raw)
    _clean_chat_ids(allowed_raw or "")  # erro de digitação aparece antes de qualquer chamada
    if not public_base_url.startswith("https://"):
        raise ChannelError(HTTPS_REQUIRED)
    if token is not None:
        try:
            await gateway.get_me(token)
        except GatewayError as exc:
            raise ChannelError(BOT_REFUSED.format(exc=exc)) from exc
    async with tenant_session(sessions, tenant_id) as session:
        row = await channel_row(session, TELEGRAM)
        if token is None and (row is None or row.credentials_enc is None):
            raise ChannelError("cole o token do bot (@BotFather) no campo 2")
        if allowed_raw is None:
            kept = row.config_json.get("allowed_chat_ids", []) if row else []
            allowed_raw = ", ".join(str(i) for i in kept)
        await save_telegram(
            session, keyring, tenant_id, enabled=row.enabled if row else False,
            token_raw=token_raw, allowed_raw=allowed_raw, user_id=user_id,
        )  # fmt: skip
    bot = await connect_telegram(
        sessions, keyring, gateway, tenant_id, public_base_url=public_base_url, now=now
    )
    async with tenant_session(sessions, tenant_id) as session:
        row = await channel_row(session, TELEGRAM)
        if row is not None and not row.enabled:
            row.enabled = True
            await append_audit(
                session, tenant_id=tenant_id, event_type="settings_changed",
                payload={"user_id": str(user_id) if user_id else None, "channel": TELEGRAM,
                         "enabled": True},
            )  # fmt: skip
    return bot


async def disconnect_telegram(
    sessions: async_sessionmaker[AsyncSession],
    keyring: Keyring,
    gateway: TelegramGateway,
    tenant_id: uuid.UUID,
) -> None:
    """Remove o webhook no Telegram (se der) e apaga token, segredo e rota."""
    async with tenant_session(sessions, tenant_id) as session:
        row = await channel_row(session, TELEGRAM)
        if row is None:
            return
        token = _token(keyring, tenant_id, row) if row.credentials_enc else None
    if token is not None:
        try:
            await gateway.delete_webhook(token)
        except GatewayError as exc:
            log.warning("telegram_webhook_nao_removido", status=exc.status)
    async with tenant_session(sessions, tenant_id) as session:
        row = await channel_row(session, TELEGRAM)
        if row is None:  # pragma: no cover
            return
        await session.execute(
            delete(TenantRoute).where(
                TenantRoute.channel == TELEGRAM, TenantRoute.external_id == str(row.id)
            )
        )
        row.credentials_enc = row.webhook_secret_enc = None
        row.external_account_id = row.bot_username = row.webhook_registered_at = None
        row.enabled = False
        await append_audit(
            session, tenant_id=tenant_id, event_type="channel_disconnected",
            payload={"channel": TELEGRAM},
        )  # fmt: skip


async def set_whatsapp_enabled(
    session: AsyncSession, tenant_id: uuid.UUID, *, enabled: bool, user_id: uuid.UUID | None
) -> None:
    if await session.scalar(select(WhatsAppAccount.id).limit(1)) is None:
        raise ChannelError("nenhum número de WhatsApp conectado a esta imobiliária")
    row = await _ensure(session, tenant_id, WHATSAPP)
    row.enabled = enabled
    await append_audit(
        session, tenant_id=tenant_id, event_type="settings_changed",
        payload={"user_id": str(user_id) if user_id else None, "channel": WHATSAPP,
                 "enabled": enabled},
    )  # fmt: skip


# --- Worker e webhook ----------------------------------------------------------------------


async def route_tenant(
    sessions: async_sessionmaker[AsyncSession], channel_id: uuid.UUID
) -> uuid.UUID | None:
    """Webhook do Telegram: id do canal → imobiliária (tabela global, sem segredo)."""
    async with global_session(sessions) as session:
        tenant_id: uuid.UUID | None = await session.scalar(
            select(TenantRoute.tenant_id).where(
                TenantRoute.channel == TELEGRAM, TenantRoute.external_id == str(channel_id)
            )
        )
    return tenant_id


@dataclass(frozen=True)
class InboundChannel:
    """O que o webhook precisa do canal, já decifrado e conferido sob RLS."""

    id: uuid.UUID
    enabled: bool
    secret: str | None
    config: dict[str, Any]


async def inbound_channel(
    session: AsyncSession, keyring: Keyring, tenant_id: uuid.UUID, channel_id: uuid.UUID
) -> InboundChannel | None:
    row = await session.get(TenantChannel, channel_id)
    if row is None or row.channel != TELEGRAM:
        return None
    secret = (
        keyring.decrypt(row.webhook_secret_enc, context=secret_context(tenant_id, row.id))
        if row.webhook_secret_enc
        else None
    )
    ready = row.enabled and row.credentials_enc is not None
    return InboundChannel(row.id, ready, secret, dict(row.config_json))


async def contact_channel_enabled(session: AsyncSession, contact: Contact) -> bool:
    """O assistente responde por este canal? WhatsApp sem configuração: sim (como sempre foi)."""
    if contact.channel == TELEGRAM:
        row = await session.get(TenantChannel, contact.channel_id) if contact.channel_id else None
        return row is not None and row.enabled and row.credentials_enc is not None
    row = await channel_row(session, WHATSAPP)
    return row is None or row.enabled


@dataclass(frozen=True)
class TelegramTarget:
    channel_id: uuid.UUID
    token: str
    chat_id: int


async def telegram_target(
    session: AsyncSession, keyring: Keyring, tenant_id: uuid.UUID, contact: Contact
) -> TelegramTarget | None:
    """Para onde vai a resposta do Telegram; `None` com canal desligado ou sem token."""
    if contact.channel_id is None or contact.external_user_id is None:
        return None
    row = await session.get(TenantChannel, contact.channel_id)
    if row is None or not row.enabled or row.credentials_enc is None:
        return None
    token = keyring.decrypt(row.credentials_enc, context=token_context(tenant_id, row.id))
    return TelegramTarget(row.id, token, int(contact.external_user_id))
