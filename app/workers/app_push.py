"""Push do app móvel (D098): quem recebe e o que vai.

Só `passagem.criada` (toda a equipe) e `mensagem.nova` do cliente (gestores e quem assumiu a
conversa) viram push, e só para quem está `online` no plantão e tem aparelho registrado.
Conteúdo fixo, sem dado pessoal: tipo do evento e id da conversa.
"""

from __future__ import annotations

import uuid
from typing import Final

from redis.asyncio import Redis
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.factory import build_push
from app.adapters.push import PushError, PushMessage, PushSender
from app.core.app_events import HANDOFF_CREATED, MESSAGE_NEW, AppEvent, RedisEventSink, configure
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.models import AppDevice, Handoff, TenantMember
from app.models.enums import DutyStatus, MemberRole

log = get_logger(__name__)

TITLES: Final = {
    HANDOFF_CREATED: ("Nova passagem", "Um cliente quer falar com a equipe. Abra o app."),
    MESSAGE_NEW: ("Nova mensagem de cliente", "Abra o app para ver a conversa."),
}


def configure_app_events(
    redis: Redis, sessions: async_sessionmaker[AsyncSession], keyring: Keyring, settings: Settings
) -> None:
    """Tempo real e push do app neste processo (worker e scheduler; o web monta no lifespan)."""
    sender = build_push(settings)
    configure(RedisEventSink(redis, PushDispatcher(sessions=sessions, keyring=keyring,
                                                   sender=sender)))  # fmt: skip


def device_context(tenant_id: uuid.UUID) -> str:
    """Contexto do AES-GCM do token do aparelho: cifrado de uma imobiliária não abre noutra."""
    return f"app_device:{tenant_id}"


class PushDispatcher:
    def __init__(
        self, *, sessions: async_sessionmaker[AsyncSession], keyring: Keyring, sender: PushSender
    ) -> None:
        self.sessions, self.keyring, self.sender = sessions, keyring, sender

    async def dispatch(self, event: AppEvent) -> None:
        if event.type not in TITLES:
            return
        if event.type == MESSAGE_NEW and event.data.get("from") != "lead":
            return
        conversation = str(event.data.get("conversation_id") or "")
        async with tenant_session(self.sessions, event.tenant_id) as session:
            devices = await self._devices(session, event, conversation)
        title, body = TITLES[event.type]
        message = PushMessage(title, body, {"type": event.type, "conversation_id": conversation})
        stale: list[uuid.UUID] = []
        for device_id, cipher in devices:
            token = self.keyring.decrypt(cipher, context=device_context(event.tenant_id))
            try:
                if not await self.sender.send(token, message):
                    stale.append(device_id)
            except PushError:
                log.warning("push_nao_entregue", tipo=event.type)
        if stale:
            async with tenant_session(self.sessions, event.tenant_id) as session:
                await session.execute(delete(AppDevice).where(AppDevice.id.in_(stale)))
            log.info("aparelhos_descartados", total=len(stale))

    async def _devices(
        self, session: AsyncSession, event: AppEvent, conversation: str
    ) -> list[tuple[uuid.UUID, bytes]]:
        query = (
            select(AppDevice.id, AppDevice.token_cipher, TenantMember.role, AppDevice.user_id)
            .join(TenantMember, TenantMember.user_id == AppDevice.user_id)
            .where(TenantMember.duty_status == DutyStatus.ONLINE.value)
        )
        rows = (await session.execute(query)).all()
        if event.type == HANDOFF_CREATED:
            return [(r[0], r[1]) for r in rows]
        owners: set[uuid.UUID] = set()
        if conversation:
            owners = set(
                await session.scalars(
                    select(Handoff.assumed_by).where(
                        Handoff.conversation_id == uuid.UUID(conversation),
                        Handoff.assumed_by.is_not(None),
                    )
                )
            )
        return [(r[0], r[1]) for r in rows if r[2] == MemberRole.GESTOR.value or r[3] in owners]
