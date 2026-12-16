"""Push do app móvel (D098, D099): quem recebe e o que vai.

Três avisos, sempre com conteúdo fixo e só ids (nada de nome, telefone ou texto do cliente):

- `passagem.criada`: toda a equipe **no plantão** (`online`). É o único aviso que a pausa corta.
- `mensagem.nova` do cliente: quem assumiu a conversa (mesmo em pausa: a conversa é dela) e os
  gestores no plantão.
- `visita.atualizada` quando a visita fica **confirmada**: o corretor dono da visita (mesmo em
  pausa) e os gestores no plantão — menos quem confirmou, que já sabe.

Conversa de telefone simulado (simulador e test-drive, D106) não gera push.

Aparelho que o FCM diz não existir mais é apagado na hora, na sessão RLS da imobiliária
(papel da aplicação, sem `BYPASSRLS`). Falha passageira (rede, 429, 5xx) só vai para o log: a
ação que gerou o evento já terminou e não é desfeita.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Final

from redis.asyncio import Redis
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.factory import build_push
from app.adapters.push import PushError, PushMessage, PushSender
from app.core.app_events import (
    HANDOFF_CREATED,
    MESSAGE_NEW,
    VISIT_UPDATED,
    AppEvent,
    RedisEventSink,
    configure,
)
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain.agenda import CONFIRMED
from app.domain.simulation import is_simulated_phone
from app.models import (
    AppDevice,
    Booking,
    Contact,
    Conversation,
    Handoff,
    Resource,
    TenantMember,
)
from app.models.enums import DutyStatus, MemberRole

log = get_logger(__name__)

TITLES: Final = {
    HANDOFF_CREATED: ("Nova passagem", "Um cliente quer falar com a equipe. Abra o app."),
    MESSAGE_NEW: ("Nova mensagem de cliente", "Abra o app para ver a conversa."),
    VISIT_UPDATED: ("Visita confirmada", "Abra a agenda do app para ver os detalhes."),
}
DATA_KEYS: Final = {
    HANDOFF_CREATED: ("handoff_id", "conversation_id"),
    MESSAGE_NEW: ("conversation_id",),
    VISIT_UPDATED: ("visit_id",),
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


def push_message(event: AppEvent) -> PushMessage | None:
    """Título e corpo fixos + ids do evento; `None` se o evento não vira push."""
    if event.type not in TITLES or (event.type == MESSAGE_NEW and event.data.get("from") != "lead"):
        return None
    title, body = TITLES[event.type]
    data = {"type": event.type}
    data |= {key: str(event.data[key]) for key in DATA_KEYS[event.type] if event.data.get(key)}
    try:
        return PushMessage(title, body, data)
    except ValueError:
        log.warning("push_evento_invalido", tipo=event.type)
        return None


@dataclass(frozen=True)
class Audience:
    """Quem recebe: `owners` mesmo em pausa; `gestores` e `everyone` só no plantão."""

    owners: frozenset[uuid.UUID] = frozenset()
    gestores: bool = False
    everyone: bool = False
    skip: uuid.UUID | None = None


class PushDispatcher:
    def __init__(
        self, *, sessions: async_sessionmaker[AsyncSession], keyring: Keyring, sender: PushSender
    ) -> None:
        self.sessions, self.keyring, self.sender = sessions, keyring, sender

    async def dispatch(self, event: AppEvent) -> None:
        message = push_message(event)
        if message is None:
            return
        async with tenant_session(self.sessions, event.tenant_id) as session:
            if await _simulated_conversation(session, event):
                log.info("push_simulado_ignorado", tipo=event.type)
                return
            audience = await self._audience(session, event)
            devices = await self._devices(session, audience) if audience else []
        stale: list[uuid.UUID] = []
        for device_id, cipher in devices:
            token = self.keyring.decrypt(cipher, context=device_context(event.tenant_id))
            try:
                if not await self.sender.send(token, message):
                    stale.append(device_id)
            except PushError as exc:
                log.warning("push_nao_entregue", tipo=event.type, motivo=str(exc))
        if stale:
            await self._forget(event.tenant_id, stale)

    async def _forget(self, tenant_id: uuid.UUID, stale: list[uuid.UUID]) -> None:
        """Token recusado pelo FCM: o aparelho some (o app registra de novo no próximo login)."""
        async with tenant_session(self.sessions, tenant_id) as session:
            await session.execute(delete(AppDevice).where(AppDevice.id.in_(stale)))
        log.info("aparelhos_descartados", total=len(stale), motivo="token_recusado_pelo_fcm")

    async def _audience(self, session: AsyncSession, event: AppEvent) -> Audience | None:
        if event.type == HANDOFF_CREATED:
            return Audience(everyone=True)
        if event.type == MESSAGE_NEW:
            owners = await session.scalars(
                select(Handoff.assumed_by).where(
                    Handoff.conversation_id == uuid.UUID(str(event.data["conversation_id"])),
                    Handoff.assumed_by.is_not(None),
                )
            )
            return Audience(owners=frozenset(o for o in owners if o), gestores=True)
        row = (
            await session.execute(
                select(Booking.status, Booking.confirmed_by, TenantMember.user_id)
                .join(Resource, Resource.id == Booking.resource_id)
                .outerjoin(TenantMember, TenantMember.id == Resource.member_id)
                .where(Booking.id == uuid.UUID(str(event.data["visit_id"])))
            )
        ).first()
        if row is None or row[0] != CONFIRMED:
            return None
        owner = frozenset({row[2]}) if row[2] else frozenset()
        return Audience(owners=owner, gestores=True, skip=row[1])

    async def _devices(
        self, session: AsyncSession, audience: Audience
    ) -> list[tuple[uuid.UUID, bytes]]:
        rows = (
            await session.execute(
                select(AppDevice.id, AppDevice.token_cipher, AppDevice.user_id,
                       TenantMember.role, TenantMember.duty_status)
                .join(TenantMember, TenantMember.user_id == AppDevice.user_id)
            )
        ).all()  # fmt: skip
        return [
            (device_id, cipher)
            for device_id, cipher, user_id, role, duty in rows
            if user_id != audience.skip and _wants(audience, user_id, role, duty)
        ]


async def _simulated_conversation(session: AsyncSession, event: AppEvent) -> bool:
    """Conversa de telefone simulado (Demonstração ao Vivo, test-drive D106): ninguém da equipe
    é chamado, nem por push. O tempo real do painel e do app continua."""
    conversation_id = event.data.get("conversation_id")
    if not conversation_id:
        return False
    phone = await session.scalar(
        select(Contact.phone_e164)
        .join(Conversation, Conversation.contact_id == Contact.id)
        .where(Conversation.id == uuid.UUID(str(conversation_id)))
    )
    return is_simulated_phone(phone)


def _wants(audience: Audience, user_id: uuid.UUID, role: str, duty: str) -> bool:
    if user_id in audience.owners:
        return True
    online = duty == DutyStatus.ONLINE.value
    return online and (audience.everyone or (audience.gestores and role == MemberRole.GESTOR.value))
