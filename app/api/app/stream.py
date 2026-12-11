"""Tempo real do app móvel (D098): `GET /stream` (Server-Sent Events).

- Assina `app:events:<tenant_id>` no Redis (todos os processos publicam lá).
- `: ping` a cada 20 s; a cada ping a sessão é conferida no banco (revogação vale mesmo se o
  aviso pelo Redis se perder).
- Filtro estrito: corretor só recebe o que veria pela API (conversa que assumiu, passagem
  aberta ou dele, visita dele); `sessao.revogada` só para a própria pessoa, e a conexão fecha.
- A conexão dura no máximo a validade do access token (15 min): o app reconecta com o token
  renovado, e ninguém fica ouvindo com um token vencido.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, Final

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.app.context import AppContext, app_context
from app.core import app_events
from app.core.app_tokens import ACCESS_TTL
from app.core.logging import get_logger
from app.models import Booking, Handoff, Resource, TenantMember
from app.models.enums import HandoffStatus

log = get_logger(__name__)
router = APIRouter()

PING_SECONDS: Final = 20.0
POLL_SECONDS: Final = 1.0


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


async def visible(ctx: AppContext, event: app_events.AppEvent) -> bool:
    """O que esta pessoa pode receber: mesma regra das rotas REST."""
    if event.audience == app_events.USER:
        return event.ref == str(ctx.user_id)
    if event.audience == app_events.TEAM or ctx.is_manager:
        return True
    try:
        ref = uuid.UUID(event.ref or "")
    except ValueError:
        return False
    check = _BROKER_CHECKS.get(event.audience)
    if check is None:
        return False
    async with ctx.db() as session:
        return await check(session, ref, ctx.user_id)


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


async def _still_valid(ctx: AppContext) -> bool:
    async with ctx.db() as session:
        active = await ctx.state.sessions.is_active(session, ctx.claims.sid)
        member = await session.scalar(
            select(TenantMember.id).where(TenantMember.user_id == ctx.user_id)
        )
    return active and member is not None


async def events(ctx: AppContext, redis: Redis, *, max_seconds: float) -> AsyncIterator[str]:
    pubsub = redis.pubsub()
    await pubsub.subscribe(app_events.channel(ctx.tenant_id))
    started = last_ping = time.monotonic()
    try:
        yield ": conectado\n\n"
        while time.monotonic() - started < max_seconds:
            if await ctx.request.is_disconnected():
                break
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=POLL_SECONDS)
            if message is not None:
                event = app_events.AppEvent.decode(ctx.tenant_id, message["data"])
                if event is not None and await visible(ctx, event):
                    yield sse(event.type, event.data)
                    if event.type == app_events.SESSION_REVOKED:
                        break
            if time.monotonic() - last_ping >= ctx.state.ping_seconds:
                last_ping = time.monotonic()
                if not await _still_valid(ctx):
                    yield sse(app_events.SESSION_REVOKED, {})
                    break
                yield ": ping\n\n"
            await asyncio.sleep(0)
    finally:
        await pubsub.unsubscribe()
        await pubsub.aclose()  # type: ignore[no-untyped-call]


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    ctx = await app_context(request)
    max_seconds = min(ctx.state.stream_seconds, ACCESS_TTL.total_seconds())
    log.info("app_stream_aberto")
    return StreamingResponse(
        events(ctx, request.app.state.redis, max_seconds=max_seconds),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
