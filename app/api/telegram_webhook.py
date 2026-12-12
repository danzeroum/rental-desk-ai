"""Webhook do Telegram (Bot API oficial, D061).

`POST /webhooks/telegram/{canal}`: a rota global diz a imobiliária; sob RLS dela, o segredo do
cabeçalho `X-Telegram-Bot-Api-Secret-Token` é conferido em tempo constante antes de ler o corpo
como JSON. A mensagem segue o mesmo caminho do WhatsApp (gravação idempotente, fila, worker).
Atualização ignorada (grupo, edição, chat fora do piloto, canal desligado) responde 200 para o
Telegram não reenviar; erro interno responde 500 e o reenvio é deduplicado pelo `external_id`.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Final

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import update

from app.adapters.telegram import (
    TelegramUpdate,
    chat_allowed,
    external_id,
    mask_chat_id,
    parse_update,
    secret_matches,
)
from app.adapters.whatsapp_webhook import InboundMessage
from app.core.logging import bind_context, get_logger
from app.core.rls import tenant_session
from app.models import TenantChannel
from app.models.enums import MessageKind
from app.workers.channels import TELEGRAM, InboundChannel, inbound_channel, route_tenant
from app.workers.ingest import ChannelContact, ingest_channel_message

MAX_BODY_BYTES: Final = 256_000
SECRET_HEADER: Final = "x-telegram-bot-api-secret-token"  # noqa: S105 - nome do cabeçalho
IGNORED: Final = {"status": "ignored"}

router = APIRouter(prefix="/webhooks/telegram", tags=["webhook"])
log = get_logger(__name__)


async def _body(request: Request) -> bytes:
    if int(request.headers.get("content-length") or 0) > MAX_BODY_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "corpo grande demais")
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "corpo grande demais")
    return body


async def _channel(request: Request, channel_id: uuid.UUID) -> tuple[uuid.UUID, InboundChannel]:
    sessions = request.app.state.sessions
    tenant_id = await route_tenant(sessions, channel_id)
    if tenant_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "canal desconhecido")
    bind_context(tenant_id=str(tenant_id))
    async with tenant_session(sessions, tenant_id) as session:
        channel = await inbound_channel(session, request.app.state.keyring, tenant_id, channel_id)
    if channel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "canal desconhecido")
    return tenant_id, channel


def _inbound(update: TelegramUpdate, channel_id: uuid.UUID) -> InboundMessage:
    voice = update.unsupported in {"voice", "audio"}
    kind = MessageKind.TEXT if update.text else (MessageKind.AUDIO if voice else MessageKind.OTHER)
    if update.photo_file_id is not None:
        kind = MessageKind.IMAGE  # D102: a foto é baixada e limpa pelo worker
    return InboundMessage(
        phone_number_id=TELEGRAM, wa_id="", kind=kind, timestamp=update.timestamp,
        external_id=external_id(channel_id, update.chat_id, update.message_id), text=update.text,
        media_id=update.photo_file_id,
    )  # fmt: skip


@router.post("/{channel_id}")
async def receive(channel_id: uuid.UUID, request: Request) -> dict[str, str]:
    body = await _body(request)
    tenant_id, channel = await _channel(request, channel_id)
    if not secret_matches(channel.secret, request.headers.get(SECRET_HEADER)):
        log.warning("telegram_segredo_invalido", bytes=len(body))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "segredo inválido")
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "JSON inválido") from None
    update_msg = parse_update(payload) if isinstance(payload, dict) else None
    if update_msg is None:
        return IGNORED
    if not channel.enabled:
        log.info("telegram_canal_desativado")
        return IGNORED
    if not chat_allowed(channel.config, update_msg.chat_id):
        log.info("telegram_chat_nao_autorizado", chat=mask_chat_id(update_msg.chat_id))
        return IGNORED
    now = datetime.now(UTC)
    contact = ChannelContact(TELEGRAM, channel.id, str(update_msg.chat_id), update_msg.first_name)
    await ingest_channel_message(
        _inbound(update_msg, channel.id), contact, tenant_id=tenant_id,
        sessions=request.app.state.sessions, queue=request.app.state.queue, now=now,
    )  # fmt: skip
    async with tenant_session(request.app.state.sessions, tenant_id) as session:
        await session.execute(
            update(TenantChannel).where(TenantChannel.id == channel.id).values(last_inbound_at=now)
        )
    return {"status": "ok"}
