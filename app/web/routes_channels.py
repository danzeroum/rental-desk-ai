"""Painel: canais de atendimento da imobiliária (D061) — WhatsApp, Telegram e Web (em breve).

Gestor (ou suporte dentro da conta) liga/desliga cada canal; o token do bot do Telegram é
salvo cifrado e nunca volta para a tela (só "salvo"). O mesmo catálogo, regras e corretores
atendem todos os canais ao mesmo tempo.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from app.adapters.telegram import BotInfo, TelegramGateway
from app.web.common import local_time, redirect, render, verify_csrf
from app.web.context import ManagerCtx, TenantContext
from app.workers.channels import (
    ChannelError,
    connect_telegram,
    disconnect_telegram,
    save_telegram,
    set_whatsapp_enabled,
    telegram_status,
    whatsapp_status,
)

router = APIRouter(prefix="/painel")
PAGE = "/painel/canais"
NOTICES = {
    "salvo": "Canal Telegram salvo.",
    "whatsapp": "Canal WhatsApp atualizado.",
    "desconectado": "Bot desconectado: token e webhook removidos.",
}


async def _context(ctx: TenantContext) -> dict[str, Any]:
    async with ctx.db() as session:
        telegram, whatsapp = await telegram_status(session), await whatsapp_status(session)
    return {
        "telegram": telegram,
        "whatsapp": whatsapp,
        "allowed": ", ".join(str(i) for i in telegram.allowed_chat_ids),
        "last_in": local_time(telegram.last_inbound_at) if telegram.last_inbound_at else None,
        "last_out": local_time(telegram.last_outbound_at) if telegram.last_outbound_at else None,
        "ctx": ctx,
    }


async def _page(
    request: Request, ctx: TenantContext, *, status_code: int = 200, **extra: Any
) -> Response:
    values = await _context(ctx)
    return render(request, "panel/channels.html", {**values, **extra}, status_code=status_code)


@router.get("/canais", response_class=HTMLResponse)
async def channels_page(request: Request, ctx: ManagerCtx, ok: str = "") -> Response:
    return await _page(request, ctx, notice=NOTICES.get(ok))


@router.post("/canais/telegram")
async def save_telegram_route(request: Request, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    try:
        async with ctx.db() as session:
            await save_telegram(
                session, request.app.state.keyring, ctx.tenant_id,
                enabled=form.get("enabled") == "on", token_raw=str(form.get("token", "")),
                allowed_raw=str(form.get("allowed_chat_ids", "")), user_id=ctx.user_id,
            )  # fmt: skip
    except ChannelError as exc:
        return await _page(request, ctx, status_code=400, error=f"Não salvei: {exc}.")
    return redirect(f"{PAGE}?ok=salvo")


def _gateway(request: Request) -> TelegramGateway:
    gateway: TelegramGateway = request.app.state.telegram
    return gateway


@router.post("/canais/telegram/conectar", response_class=HTMLResponse)
async def connect_telegram_route(request: Request, ctx: ManagerCtx) -> Response:
    await verify_csrf(request)
    settings = request.app.state.settings
    try:
        bot: BotInfo = await connect_telegram(
            request.app.state.sessions, request.app.state.keyring, _gateway(request),
            ctx.tenant_id, public_base_url=settings.public_base_url,
            now=request.app.state.auth.clock(),
        )  # fmt: skip
    except ChannelError as exc:
        return await _page(request, ctx, status_code=400, error=f"Não conectei: {exc}.")
    return await _page(request, ctx, connected=bot)


@router.post("/canais/telegram/desconectar")
async def disconnect_telegram_route(request: Request, ctx: ManagerCtx) -> Response:
    await verify_csrf(request)
    await disconnect_telegram(
        request.app.state.sessions, request.app.state.keyring, _gateway(request), ctx.tenant_id
    )
    return redirect(f"{PAGE}?ok=desconectado")


@router.post("/canais/whatsapp")
async def whatsapp_route(request: Request, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    try:
        async with ctx.db() as session:
            await set_whatsapp_enabled(
                session, ctx.tenant_id, enabled=form.get("enabled") == "on", user_id=ctx.user_id
            )
    except ChannelError as exc:
        return await _page(request, ctx, status_code=400, error=f"Não salvei: {exc}.")
    return redirect(f"{PAGE}?ok=whatsapp")
