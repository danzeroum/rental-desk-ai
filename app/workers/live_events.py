"""Tempo real da equipe (D098, D100): o laço SSE comum ao app (`/api/v1/app/stream`, Bearer) e
ao painel (`/painel/stream`, cookie de sessão).

- Assina `app:events:<tenant_id>` no Redis (web, worker e scheduler publicam lá); só os 6 tipos
  conhecidos passam (`AppEvent.decode`).
- `: ping` a cada 20 s; a cada ping a credencial é conferida de novo (revogação e saída da equipe
  valem mesmo se o aviso pelo Redis se perder).
- Filtro estrito por papel: o corretor só recebe o que veria pelas rotas (conversa que assumiu,
  passagem aberta ou dele, visita dele). Mesma regra de `app/domain/app_rules.py`.
- A assinatura é criada e fechada dentro do laço da requisição (o cliente Redis é o do processo,
  nascido no mesmo laço): nada fica preso a outro laço entre conexões.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import app_events
from app.models import Booking, Handoff, Resource, TenantMember
from app.models.enums import HandoffStatus

PING_SECONDS: Final = 20.0
POLL_SECONDS: Final = 1.0


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


@dataclass
class Listener:
    """Quem está ouvindo e como conferir a credencial dele a cada ping."""

    tenant_id: uuid.UUID
    user_id: uuid.UUID
    is_manager: bool
    db: Callable[[], AbstractAsyncContextManager[AsyncSession]]
    still_valid: Callable[[], Awaitable[bool]]
    disconnected: Callable[[], Awaitable[bool]]
    ping_seconds: float = PING_SECONDS
    ignore: frozenset[str] = field(default_factory=frozenset)
    """Tipos que esta porta não repassa (o painel ignora a revogação de sessões do app)."""


async def _sees_conversation(session: AsyncSession, ref: uuid.UUID, user: uuid.UUID) -> bool:
    found = await session.scalar(
        select(Handoff.id)
        .where(Handoff.conversation_id == ref, Handoff.assumed_by == user)
        .limit(1)
    )
    return found is not None


async def _sees_handoff(session: AsyncSession, ref: uuid.UUID, user: uuid.UUID) -> bool:
    handoff = await session.get(Handoff, ref)
    return handoff is not None and (
        handoff.status == HandoffStatus.OPEN or handoff.assumed_by == user
    )


async def _owns_visit(session: AsyncSession, ref: uuid.UUID, user: uuid.UUID) -> bool:
    owner = await session.scalar(
        select(TenantMember.user_id)
        .join(Resource, Resource.member_id == TenantMember.id)
        .join(Booking, Booking.resource_id == Resource.id)
        .where(Booking.id == ref)
    )
    return owner == user


_BROKER_CHECKS: Final[
    dict[str, Callable[[AsyncSession, uuid.UUID, uuid.UUID], Awaitable[bool]]]
] = {
    app_events.CONVERSATION: _sees_conversation,
    app_events.HANDOFF: _sees_handoff,
    app_events.VISIT: _owns_visit,
}


async def visible(listener: Listener, event: app_events.AppEvent) -> bool:
    """O que esta pessoa pode receber: mesma regra das rotas."""
    if event.type in listener.ignore:
        return False
    if event.audience == app_events.USER:
        return event.ref == str(listener.user_id)
    if event.audience == app_events.TEAM or listener.is_manager:
        return True
    try:
        ref = uuid.UUID(event.ref or "")
    except ValueError:
        return False
    check = _BROKER_CHECKS.get(event.audience)
    if check is None:
        return False
    async with listener.db() as session:
        return await check(session, ref, listener.user_id)


async def events(listener: Listener, redis: Redis, *, max_seconds: float) -> AsyncIterator[str]:
    pubsub = redis.pubsub()
    await pubsub.subscribe(app_events.channel(listener.tenant_id))
    started = last_ping = time.monotonic()
    try:
        yield ": conectado\n\n"
        while time.monotonic() - started < max_seconds:
            if await listener.disconnected():
                break
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=POLL_SECONDS)
            if message is not None:
                event = app_events.AppEvent.decode(listener.tenant_id, message["data"])
                if event is not None and await visible(listener, event):
                    yield sse(event.type, event.data)
                    if event.type == app_events.SESSION_REVOKED:
                        break
            if time.monotonic() - last_ping >= listener.ping_seconds:
                last_ping = time.monotonic()
                if not await listener.still_valid():
                    yield sse(app_events.SESSION_REVOKED, {})
                    break
                yield ": ping\n\n"
            await asyncio.sleep(0)
    finally:
        await pubsub.unsubscribe()
        await pubsub.aclose()  # type: ignore[no-untyped-call]
