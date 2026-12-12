"""Tempo real do app móvel (D098): `GET /stream` (Server-Sent Events).

O laço (assinatura no Redis, ping de 20 s, filtro por papel) é o mesmo do painel (D100), em
`app/workers/live_events.py`. Aqui ficam só a credencial do app e a duração:

- a cada ping a família de sessão é conferida no banco (revogação vale mesmo se o aviso pelo
  Redis se perder); `sessao.revogada` só para a própria pessoa, e a conexão fecha;
- a conexão dura no máximo a validade do access token (15 min): o app reconecta com o token
  renovado, e ninguém fica ouvindo com um token vencido.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.app.context import AppContext, app_context
from app.core.app_tokens import ACCESS_TTL
from app.core.logging import get_logger
from app.models import TenantMember
from app.workers.live_events import Listener, events

log = get_logger(__name__)
router = APIRouter()


def listener(ctx: AppContext) -> Listener:
    async def still_valid() -> bool:
        async with ctx.db() as session:
            active = await ctx.state.sessions.is_active(session, ctx.claims.sid)
            member = await session.scalar(
                select(TenantMember.id).where(TenantMember.user_id == ctx.user_id)
            )
        return active and member is not None

    return Listener(
        ctx.tenant_id, ctx.user_id, ctx.is_manager, db=ctx.db, still_valid=still_valid,
        disconnected=ctx.request.is_disconnected, ping_seconds=ctx.state.ping_seconds,
    )  # fmt: skip


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    ctx = await app_context(request)
    max_seconds = min(ctx.state.stream_seconds, ACCESS_TTL.total_seconds())
    log.info("app_stream_aberto")
    return StreamingResponse(
        events(listener(ctx), request.app.state.redis, max_seconds=max_seconds),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
