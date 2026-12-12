"""Chat embutido do painel (D100): ler e responder o cliente pelo navegador, em tempo real.

Paridade com o app móvel: toda regra (quem vê, quem responde, janela de 24 h do WhatsApp, PARAR,
modelo aprovado, ficha por template Jinja, `client_id` idempotente, trilha) vem da mesma mesa de
conversa (`app/workers/conversation_desk.py`). Aqui só ficam a sessão por cookie + CSRF e o HTML.

Sem JS, tudo funciona por formulário e redirecionamento (PRG). Com HTMX, as ações devolvem a
conversa inteira (`_conversa.html`), inclusive a recusa (com o status certo: 403, 409 ou 422), e
`painel-conversa.js` deixa o HTMX trocar a tela também nesses casos.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Final

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.api.media_http import image_response, read_capped
from app.core import app_events
from app.core.logging import get_logger
from app.domain import media
from app.domain.app_rules import WHATSAPP_WINDOW, refusal
from app.domain.handoff_card import channel_label
from app.domain.simulation import is_simulated_phone
from app.models import AppUser, ConversationMedia, Message, TenantMember
from app.models.enums import MessageKind, MessageOrigin
from app.web.common import SESSION_COOKIE, auth, local_time, redirect, render, verify_csrf
from app.web.context import ManagerCtx, TenantContext, TenantCtx
from app.web.routes_panel import (
    FILTERS,
    OUTCOME_LABELS,
    _filter_counts,
    _handoff_rows,
    panel_desk,
    paused_for,
)
from app.workers.conversation_desk import ConversationView, Desk, DeskError, sender_type
from app.workers.live_events import Listener, events

log = get_logger(__name__)
router = APIRouter(prefix="/painel")

AUTHOR_LABELS: Final = {
    "cliente": "Cliente", "ia": "Assistente", "equipe": "Equipe",
    "business": "Pelo app WhatsApp Business",
}  # fmt: skip
MSG_SENT: Final = "Mensagem enviada."
MSG_CARD_SENT: Final = "Ficha enviada."
MSG_TEMPLATE_SENT: Final = "Modelo enviado."
MSG_IMAGE_SENT: Final = "Imagem enviada."
MSG_REASSIGNED: Final = "Passagem reatribuída."
MSG_FAILED: Final = "O canal recusou a mensagem: ela ficou marcada como não entregue."
NOTICES: Final = {
    "enviada": MSG_SENT, "ficha": MSG_CARD_SENT, "modelo": MSG_TEMPLATE_SENT,
    "imagem": MSG_IMAGE_SENT, "reatribuida": MSG_REASSIGNED, "falhou": MSG_FAILED,
}  # fmt: skip


def _show(raw: str) -> str:
    return raw if raw in FILTERS else "abertas"


def _uuid(raw: object, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(raw or ""))
    except ValueError as exc:
        raise DeskError(refusal("VALIDATION_ERROR", f"Campo {field} inválido.")) from exc


# --- Montagem da conversa aberta ----------------------------------------------------------------


def _image(record: ConversationMedia | None) -> dict[str, Any] | None:
    """D101: imagem pelo endpoint autenticado do painel; expurgada vira o aviso."""
    if record is None:
        return None
    return {"url": f"/painel/midias/{record.id}", "expired": record.purged_at is not None,
            "notice": media.PURGED_NOTICE}  # fmt: skip


def _timeline_item(
    message: Message, names: dict[uuid.UUID, str], guest: str,
    record: ConversationMedia | None = None,
) -> dict[str, Any]:  # fmt: skip
    kind = sender_type(message)
    side = {"lead": "cliente", "assistant": "ia"}.get(kind, "equipe")
    if message.origin == MessageOrigin.BUSINESS_APP:
        side = "business"
    author = guest if side == "cliente" else AUTHOR_LABELS[side]
    if side == "equipe" and message.sent_by_user_id:
        author = names.get(message.sent_by_user_id, AUTHOR_LABELS["equipe"])
    return {
        "id": message.id, "side": side, "author": author,
        "text": message.body or message.transcript or "",
        "time": local_time(message.created_at, "%d/%m %H:%M"),
        "template": message.kind == MessageKind.TEMPLATE.value,
        "failed": message.delivery_status == "failed", "error": message.delivery_error,
        "simulated": message.delivery_status == "simulated",
        "image": _image(record),
        "notice": _media_notice(message, record),
    }  # fmt: skip


def _media_notice(message: Message, record: ConversationMedia | None) -> str | None:
    """D102: imagem do cliente ainda baixando ou não recebida; arquivo que o sistema não abre."""
    if message.kind == MessageKind.OTHER.value:
        return media.UNSUPPORTED_MEDIA_NOTICE
    if message.kind != MessageKind.IMAGE.value:
        return None
    status = media.image_status(stored=record is not None, channel_ref=bool(message.media_ref))
    return media.image_notice(status)


async def _team(ctx: TenantContext) -> list[tuple[uuid.UUID, str]]:
    async with ctx.db() as session:
        rows = await session.execute(
            select(AppUser.id, AppUser.display_name)
            .join(TenantMember, TenantMember.user_id == AppUser.id)
            .where(AppUser.is_active.is_(True))
            .order_by(AppUser.display_name)
        )
    return [(uid, name) for uid, name in rows.all()]


async def _conversation_part(
    ctx: TenantContext, desk: Desk, conv: ConversationView
) -> dict[str, Any]:
    page = await desk.messages(conv.conversation.id)
    guest = conv.contact.profile_name or "Cliente"
    now = ctx.now()
    window = conv.window(now)
    block = desk.reply_block(conv)
    muted = conv.conversation.muted_until
    return {
        "conv": conv,
        "timeline": [
            _timeline_item(m, page.names, guest, page.media.get(m.id)) for m in page.items
        ],
        "has_more": page.has_more,
        "window": {
            "applies": window.applies, "open": window.can_send_freeform,
            "until": local_time(window.expires_at, "%d/%m %H:%M") if window.expires_at else None,
            "hours": int(WHATSAPP_WINDOW.total_seconds() // 3600),
        },
        "block": block,
        "templates": [
            {"name": t.name, "label": t.label, "preview": t.preview(desk.actor.tenant.name)}
            for t in desk.templates(conv)
        ],
        "muted_until": local_time(muted, "%d/%m %H:%M") if muted and muted > now else None,
        "simulated": is_simulated_phone(conv.contact.phone_e164),
        "channel": channel_label(
            conv.contact.channel, simulated=is_simulated_phone(conv.contact.phone_e164)
        ),
    }  # fmt: skip


async def pane_context(
    ctx: TenantContext, handoff_id: uuid.UUID, *, show: str = "abertas",
    notice: str | None = None, error: str | None = None, draft: str = "",
    client_id: uuid.UUID | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Tudo o que a conversa aberta mostra. Corretor só vê a conversa da passagem que assumiu;
    da passagem aberta vê o pedido e o botão Assumir (D098, D100)."""
    desk = await panel_desk(ctx)
    row = await desk.handoff_row(handoff_id)  # 404 ou 403 conforme o papel
    cards = await _handoff_rows(ctx, "todas", only=handoff_id)
    if not cards:  # pragma: no cover - acabou de ser lida com a mesma regra
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Passagem não encontrada.")
    sees = ctx.is_manager or row.handoff.assumed_by == ctx.user_id
    part = await _conversation_part(ctx, desk, await desk.load(row.handoff.conversation_id)) \
        if sees else {"conv": None}  # fmt: skip
    return {
        "r": cards[0], "handoff_id": handoff_id, "conversation_id": row.handoff.conversation_id,
        "show": show, "outcomes": OUTCOME_LABELS, "notice": notice, "error": error,
        "draft": draft, "client_id": client_id or uuid.uuid4(), "image_client_id": uuid.uuid4(),
        "team": await _team(ctx) if ctx.is_manager else [],
        **part,
    }  # fmt: skip


async def pane_response(
    ctx: TenantContext, handoff_id: uuid.UUID, *, partial: bool, status_code: int,
    show: str = "abertas", notice: str | None = None, error: str | None = None,
    draft: str = "", client_id: uuid.UUID | None = None,
) -> HTMLResponse:  # fmt: skip
    """Com HTMX, só a conversa; sem JS, a página inteira (lista + conversa)."""
    pane = await pane_context(
        ctx, handoff_id, show=show, notice=notice, error=error, draft=draft, client_id=client_id
    )
    if partial:
        return render(ctx.request, "panel/_conversa.html", {"p": pane, "ctx": ctx}, status_code)
    return await _page(ctx, show, pane, status_code)


async def assumed_pane(
    ctx: TenantContext, handoff_id: uuid.UUID, *, conflict: str | None, partial: bool
) -> HTMLResponse:
    """Depois de "Assumir" na conversa aberta. Quem perdeu a corrida vê quem assumiu (409); se
    nem pode mais ver a passagem (corretor), recebe só o aviso no lugar da conversa."""
    code = status.HTTP_409_CONFLICT if conflict else status.HTTP_200_OK
    try:
        return await pane_response(ctx, handoff_id, partial=partial, status_code=code,
                                   error=conflict)  # fmt: skip
    except DeskError:
        if conflict is None:
            raise
    return render(ctx.request, "panel/_conversa_recusa.html", {"error": conflict}, code)


async def _page(
    ctx: TenantContext, show: str, pane: dict[str, Any] | None, status_code: int = 200
) -> HTMLResponse:
    return render(
        ctx.request, "panel/handoffs.html",
        {"rows": await _handoff_rows(ctx, show), "show": show, "outcomes": OUTCOME_LABELS,
         "ctx": ctx, "counts": await _filter_counts(ctx), "paused": await paused_for(ctx),
         "p": pane, "notice": None, "error": None},
        status_code,
    )  # fmt: skip


# --- Páginas e pedaços --------------------------------------------------------------------------


@router.get("/passagens/fila", response_class=HTMLResponse)
async def queue_fragment(
    request: Request, ctx: TenantCtx, show: str = "abertas", atual: str = ""
) -> Response:
    """Abas com contagem + lista (o tempo real pede de novo a cada evento de passagem)."""
    show = _show(show)
    return render(
        request, "panel/_fila.html",
        {"rows": await _handoff_rows(ctx, show), "show": show, "outcomes": OUTCOME_LABELS,
         "counts": await _filter_counts(ctx), "atual": atual, "ctx": ctx},
    )  # fmt: skip


@router.get("/passagens/{handoff_id}", response_class=HTMLResponse)
async def conversation_page(
    request: Request, handoff_id: uuid.UUID, ctx: TenantCtx, show: str = "abertas", ok: str = ""
) -> Response:
    pane = await pane_context(ctx, handoff_id, show=_show(show), notice=NOTICES.get(ok))
    if pane["notice"] == MSG_FAILED:
        pane["notice"], pane["error"] = None, MSG_FAILED
    return await _page(ctx, _show(show), pane)


@router.get("/passagens/{handoff_id}/conversa", response_class=HTMLResponse)
async def conversation_fragment(
    request: Request, handoff_id: uuid.UUID, ctx: TenantCtx, show: str = "abertas"
) -> Response:
    pane = await pane_context(ctx, handoff_id, show=_show(show))
    return render(request, "panel/_conversa.html", {"p": pane, "ctx": ctx})


@router.get("/conversas/{conversation_id}/linha", response_class=HTMLResponse)
async def timeline_fragment(
    request: Request, conversation_id: uuid.UUID, ctx: TenantCtx
) -> Response:
    """Só a linha do tempo (mensagem nova chegou): não mexe no que a pessoa está digitando."""
    desk = await panel_desk(ctx)
    part = await _conversation_part(ctx, desk, await desk.load(conversation_id))
    return render(request, "panel/_linha_tempo.html", {"p": part})


@router.get("/conversas/{conversation_id}/imoveis", response_class=HTMLResponse)
async def property_search(
    request: Request, conversation_id: uuid.UUID, ctx: TenantCtx, property_code: str = ""
) -> Response:
    """Busca rápida no catálogo aprovado (código ou bairro) enquanto a pessoa digita no campo da
    ficha. Cada resultado já leva seu `client_id` (clicar duas vezes não manda duas fichas)."""
    desk = await panel_desk(ctx)
    conv = await desk.load(conversation_id)
    query = property_code[:100]
    found = await desk.find_properties(query)
    return render(
        request, "panel/_imoveis.html",
        {"found": found, "q": query, "conversation_id": conv.conversation.id,
         "client_ids": [uuid.uuid4() for _ in found]},
    )  # fmt: skip


# --- Ações --------------------------------------------------------------------------------------


async def _act(
    request: Request, ctx: TenantContext, conversation_id: uuid.UUID, form: dict[str, Any],
    *, action: Callable[[Desk], Awaitable[uuid.UUID]], ok: str,
) -> Response:  # fmt: skip
    """Roda a ação na mesa de conversa e responde do jeito certo (HTMX ou PRG), com a recusa
    na própria conversa e o rascunho preservado (mesmo `client_id`: tentar de novo não duplica)."""
    htmx = "hx-request" in request.headers
    show = _show(str(form.get("show", "abertas")))
    desk = await panel_desk(ctx)
    conv = await desk.load(conversation_id)
    if conv.handoff is None:
        raise DeskError(refusal("NOT_FOUND", "Esta conversa não tem passagem."))
    handoff_id = conv.handoff.handoff.id
    draft = str(form.get("text", ""))[:10_000]
    client_raw = form.get("client_id")
    client_id = _uuid(client_raw, "client_id") if client_raw else None
    try:
        message_id = await action(desk)
    except DeskError as exc:
        if exc.denied.status == status.HTTP_404_NOT_FOUND and not htmx:
            raise
        return await pane_response(
            ctx, handoff_id, partial=htmx, status_code=exc.denied.status, show=show,
            error=exc.denied.message, draft=draft, client_id=client_id,
        )  # fmt: skip
    failed = await _failed(desk, message_id)
    if not htmx:
        return redirect(
            f"/painel/passagens/{handoff_id}?show={show}&ok={'falhou' if failed else ok}"
        )
    return await pane_response(
        ctx, handoff_id, partial=True, status_code=status.HTTP_200_OK, show=show,
        notice=None if failed else NOTICES[ok], error=MSG_FAILED if failed else None,
    )  # fmt: skip


async def _failed(desk: Desk, message_id: uuid.UUID) -> bool:
    message, _, _ = await desk.message(message_id)
    return message.delivery_status == "failed"


@router.post("/conversas/{conversation_id}/mensagens")
async def send_text(request: Request, conversation_id: uuid.UUID, ctx: TenantCtx) -> Response:
    form = await verify_csrf(request)
    client_id = _uuid(form.get("client_id"), "client_id")
    text = str(form.get("text", ""))

    async def action(desk: Desk) -> uuid.UUID:
        return await desk.send_text(conversation_id, text, client_id)

    return await _act(request, ctx, conversation_id, form, action=action, ok="enviada")


@router.post("/conversas/{conversation_id}/imagem")
async def send_image(request: Request, conversation_id: uuid.UUID, ctx: TenantCtx) -> Response:
    """D101: imagem (multipart, campo `imagem`) com legenda opcional, pela mesma regra do app."""
    form = await verify_csrf(request)
    client_id = _uuid(form.get("client_id"), "client_id")
    upload = form.get("imagem")
    content = await read_capped(upload) if isinstance(upload, UploadFile) else b""
    caption = str(form.get("legenda", ""))[:2000]

    async def action(desk: Desk) -> uuid.UUID:
        return await desk.send_image(conversation_id, content, caption, client_id)

    return await _act(request, ctx, conversation_id, form, action=action, ok="imagem")


@router.get("/midias/{media_id}")
async def media_file(media_id: uuid.UUID, ctx: TenantCtx) -> Response:
    """D101: a imagem só por aqui (sessão + RLS + quem lê a conversa), sem cache nenhum."""
    found = await (await panel_desk(ctx)).media_file(media_id)
    if found.record.purged_at is not None:
        raise HTTPException(status.HTTP_410_GONE, media.PURGED_NOTICE)
    return image_response(found.content, found.record.mime_type)


@router.post("/conversas/{conversation_id}/modelo")
async def send_template(request: Request, conversation_id: uuid.UUID, ctx: TenantCtx) -> Response:
    form = await verify_csrf(request)
    client_id = _uuid(form.get("client_id"), "client_id")
    name = str(form.get("template", ""))[:64]

    async def action(desk: Desk) -> uuid.UUID:
        return await desk.send_template(conversation_id, name, client_id)

    return await _act(request, ctx, conversation_id, form, action=action, ok="modelo")


@router.post("/conversas/{conversation_id}/ficha")
async def send_card(request: Request, conversation_id: uuid.UUID, ctx: TenantCtx) -> Response:
    form = await verify_csrf(request)
    client_id = _uuid(form.get("client_id"), "client_id")
    code = str(form.get("property_code", "")).strip()[:20]
    if not code:
        raise DeskError(refusal("VALIDATION_ERROR", "Escolha o imóvel."))

    async def action(desk: Desk) -> uuid.UUID:
        return await desk.send_card(conversation_id, code, client_id)

    return await _act(request, ctx, conversation_id, form, action=action, ok="ficha")


@router.post("/passagens/{handoff_id}/reatribuir")
async def reassign(request: Request, handoff_id: uuid.UUID, ctx: ManagerCtx) -> Response:
    """Só o gestor (D098): passa a passagem para outra pessoa da equipe."""
    form = await verify_csrf(request)
    to_user = _uuid(form.get("user_id"), "pessoa")
    await (await panel_desk(ctx)).reassign(handoff_id, to_user)
    show = _show(str(form.get("show", "abertas")))
    return redirect(f"/painel/passagens/{handoff_id}?show={show}&ok=reatribuida")


# --- Tempo real ---------------------------------------------------------------------------------


def _listener(ctx: TenantContext) -> Listener:
    request = ctx.request
    cookie = request.cookies.get(SESSION_COOKIE)

    async def still_valid() -> bool:
        """Sessão do painel ainda ativa, na mesma imobiliária e (fora o suporte) na equipe."""
        session = await auth(request).get_session(cookie)
        if session is None or session.tenant_uuid != ctx.tenant_id:
            return False
        if session.is_operator:
            return True
        async with ctx.db() as db:
            member = await db.scalar(
                select(TenantMember.id).where(TenantMember.user_id == ctx.user_id)
            )
        return member is not None

    state = request.app.state.app_api
    return Listener(
        ctx.tenant_id, ctx.user_id, ctx.is_manager, db=ctx.db, still_valid=still_valid,
        disconnected=request.is_disconnected, ping_seconds=state.ping_seconds,
        ignore=frozenset({app_events.SESSION_REVOKED}),
    )  # fmt: skip


@router.get("/stream")
async def stream(request: Request, ctx: TenantCtx) -> StreamingResponse:
    """SSE do painel: mesmos eventos e filtro por papel do app. Dura no máximo 15 min; o
    navegador (EventSource) reconecta sozinho, com a sessão por cookie conferida de novo."""
    log.info("painel_stream_aberto")
    return StreamingResponse(
        events(_listener(ctx), request.app.state.redis,
               max_seconds=request.app.state.app_api.stream_seconds),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )  # fmt: skip
