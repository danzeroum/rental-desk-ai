"""Painel do gestor: escolher imobiliária, início, pausa (RF19) e passagens (RF11, RF17)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import TIMEZONE
from app.domain import agenda as agenda_rules
from app.domain import visit_chat
from app.domain.access import parse_reason
from app.domain.handoff_card import (
    can_contact,
    can_set_outcome,
    channel_label,
    option_estimate,
    wa_link,
    waiting_label,
    waiting_long,
)
from app.domain.notices import reason_label, summary_text
from app.domain.para_resolver import FilaItem, hoje_por_extenso, montar_fila
from app.domain.report import WeeklyMetrics
from app.domain.simulation import is_simulated_phone
from app.models import (
    AppUser,
    Booking,
    Contact,
    Conversation,
    DataSnapshot,
    Handoff,
    Property,
    Resource,
    SearchResult,
    Tenant,
    TenantMember,
)
from app.models.enums import HandoffOutcome, HandoffStatus
from app.web.auth import AuthError, MissingReasonError
from app.web.common import (
    SESSION_COOKIE,
    auth,
    local_time,
    redirect,
    render,
    safe_next,
    verify_csrf,
)
from app.web.context import ActivePanel, ManagerCtx, TenantContext, TenantCtx
from app.web.nav import load_pendencias
from app.web.routes_agenda import ERRORS as VISIT_ERRORS
from app.web.routes_agenda import NOTICES as VISIT_NOTICES
from app.web.routes_auth import entry_for
from app.workers import takeover
from app.workers.channels import (
    TelegramStatus,
    WebStatus,
    WhatsAppStatus,
    guest_label,
    telegram_status,
    web_status,
    whatsapp_status,
)
from app.workers.handoffs import HandoffPermissionError, HandoffService, HandoffStateError
from app.workers.reports import collect_period

router = APIRouter(prefix="/painel")
OUTCOME_LABELS: Final = {
    HandoffOutcome.WON.value: "Fechou",
    HandoffOutcome.LOST.value: "Perdeu",
    HandoffOutcome.PENDING.value: "Pendente",
}
STATUS_LABELS: Final = {"open": "Aguardando", "assumed": "Assumida", "closed": "Encerrada"}
HANDOFF_PAGE: Final = 50


def handoffs(request: Request) -> HandoffService:
    service: HandoffService = request.app.state.handoffs
    return service


def local(moment: datetime | None) -> str:
    return local_time(moment, "%d/%m %H:%M")


# --- Escolher imobiliária --------------------------------------------------------------


@router.get("/escolher", response_class=HTMLResponse)
async def choose_page(request: Request, panel: ActivePanel) -> Response:
    service = auth(request)
    memberships = await service.memberships(panel.user_uuid)
    names = await service.tenant_names([m.tenant_id for m in memberships], panel.user_uuid)
    options = sorted(
        (
            {"id": m.tenant_id, "name": names.get(m.tenant_id, "?"), "role": m.role}
            for m in memberships
        ),
        key=lambda o: str(o["name"]),
    )
    if not options and panel.is_operator:
        return redirect("/operador")
    return render(request, "panel/choose.html", {"options": options})


@router.post("/escolher")
async def choose(request: Request, panel: ActivePanel) -> Response:
    form = await verify_csrf(request)
    reason = parse_reason(str(form.get("motivo", "")), str(form.get("detalhe", "")))
    try:
        tenant_id = uuid.UUID(str(form.get("tenant_id", "")))
        await auth(request).choose_tenant(request.cookies[SESSION_COOKIE], panel, tenant_id, reason)
    except MissingReasonError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except (ValueError, AuthError) as exc:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Você não tem acesso a essa imobiliária."
        ) from exc
    return redirect(entry_for(panel.role))


# --- Menu (celular) ----------------------------------------------------------------------


@router.get("/menu", response_class=HTMLResponse)
async def menu_page(request: Request, ctx: TenantCtx) -> Response:
    """O menu lateral inteiro como página (D072): é o "Menu" da barra inferior no celular."""
    return render(request, "panel/menu.html", {"ctx": ctx})


# --- Início -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Overview:
    tenant: Tenant
    fila: list[FilaItem]
    catalogo: dict[str, Any] | None
    """Versão no ar: número, casas e data de aprovação (None sem versão aprovada)."""
    semana: WeeklyMetrics | None
    canais: list[dict[str, str]]


def _channels(
    whatsapp: WhatsAppStatus, telegram: TelegramStatus, web: WebStatus | None = None
) -> list[dict[str, str]]:
    """Selos do cartão Canais, com o mesmo critério da tela de canais."""
    selos = []
    if whatsapp.display_phone and whatsapp.enabled:
        selos.append({"nivel": "ok", "texto": "WhatsApp ativo"})
    if telegram.enabled:
        ok = telegram.registered
        selos.append({"nivel": "ok" if ok else "erro",
                      "texto": "Telegram conectado" if ok else "Telegram parado"})  # fmt: skip
    if web is not None and web.ready:
        selos.append({"nivel": "ok", "texto": "Chat do site ativo"})
    return selos


async def _catalog(session: AsyncSession, tenant: Tenant) -> dict[str, Any] | None:
    if tenant.active_snapshot_id is None:
        return None
    active = await session.get(DataSnapshot, tenant.active_snapshot_id)
    if active is None:
        return None
    houses = await session.scalar(
        select(func.count()).select_from(Property).where(Property.snapshot_id == active.id)
    )
    return {"versao": active.version, "casas": int(houses or 0),
            "desde": local_time(active.approved_at, "%d/%m")}  # fmt: skip


async def _overview(ctx: TenantContext) -> Overview:
    """Início: fila "Para resolver" (D073) e, para o gestor, a situação geral."""
    now = ctx.now()
    async with ctx.db() as session:
        tenant = await session.get(Tenant, ctx.tenant_id)
        if tenant is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND)
        fila = montar_fila(await load_pendencias(session, tenant, now), now, gestor=ctx.is_manager)
        if not ctx.is_manager:
            return Overview(tenant, fila, None, None, [])
        today = now.astimezone(TIMEZONE).date()
        week = await collect_period(
            session, tenant, (today - timedelta(days=6), today + timedelta(days=1))
        )
        channels = _channels(
            await whatsapp_status(session), await telegram_status(session),
            await web_status(session),
        )  # fmt: skip
        return Overview(tenant, fila, await _catalog(session, tenant), week.metrics, channels)


@router.get("", response_class=HTMLResponse)
async def home(request: Request, ctx: TenantCtx) -> Response:
    overview = await _overview(ctx)
    return render(
        request, "panel/home.html",
        {"o": overview, "hoje": hoje_por_extenso(ctx.now()), "ctx": ctx},
    )  # fmt: skip


@router.post("/pausa")
async def pause(request: Request, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    paused = form.get("action") == "pausar"
    await handoffs(request).set_paused(ctx.tenant_id, paused=paused, user_id=ctx.user_id)
    return redirect("/painel")


# --- Passagens ----------------------------------------------------------------------------


FILTERS: Final = {"abertas", "sem-desfecho", "todas"}


def _filter(query: Any, show: str) -> Any:
    if show == "abertas":
        return query.where(Handoff.status != HandoffStatus.CLOSED)
    if show == "sem-desfecho":
        return query.where(Handoff.status == HandoffStatus.ASSUMED, Handoff.outcome.is_(None))
    return query


async def _filter_counts(ctx: TenantContext) -> dict[str, int]:
    """Contagem no segmentado (Abertas, Sem desfecho)."""
    async with ctx.db() as session:
        counts = {}
        for show in ("abertas", "sem-desfecho"):
            total = await session.scalar(_filter(select(func.count()).select_from(Handoff), show))
            counts[show] = int(total or 0)
    return counts


async def _options(
    ctx: TenantContext, handoffs_: list[Handoff]
) -> dict[uuid.UUID, dict[str, str | None]]:
    """Opção escolhida de cada passagem: título do catálogo aprovado e o valor que a busca
    mostrou ao cliente (`search_result`). Sem busca com o imóvel, só código e título."""
    chosen = {
        h.id: h.summary.get("casa_escolhida") for h in handoffs_ if h.summary.get("casa_escolhida")
    }
    if not chosen:
        return {}
    conversations = {h.conversation_id for h in handoffs_ if h.id in chosen}
    async with ctx.db() as session:
        tenant = await session.get(Tenant, ctx.tenant_id)
        titles: dict[str, str] = {}
        if tenant is not None and tenant.active_snapshot_id is not None:
            result = await session.execute(
                select(Property.code, Property.title).where(
                    Property.snapshot_id == tenant.active_snapshot_id,
                    Property.code.in_(set(chosen.values())),
                )
            )
            titles = dict(result.all())
        searches = list(
            await session.scalars(
                select(SearchResult)
                .where(SearchResult.conversation_id.in_(conversations))
                .order_by(SearchResult.created_at.desc())
            )
        )
    found = {}
    for h in handoffs_:
        code = chosen.get(h.id)
        if not code:
            continue
        row = next(
            (r for s in searches if s.conversation_id == h.conversation_id
             for r in s.results if isinstance(r, dict) and r.get("code") == code),
            None,
        )  # fmt: skip
        found[h.id] = {
            "code": code, "title": titles.get(code),
            "estimate_label": option_estimate(h.summary.get("pedido") or {}, row),
        }  # fmt: skip
    return found


async def _handoff_rows(
    ctx: TenantContext, show: str, *, only: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    query = (
        select(
            Handoff, Contact.phone_e164, AppUser.display_name, Contact.opted_out_at,
            Contact.channel, Contact.external_user_id, Contact.profile_name,
        )
        .join(Conversation, Conversation.id == Handoff.conversation_id)
        .join(Contact, Contact.id == Conversation.contact_id)
        .outerjoin(AppUser, AppUser.id == Handoff.assumed_by)
        .order_by(Handoff.created_at.desc())
        .limit(HANDOFF_PAGE)
    )  # fmt: skip
    query = query.where(Handoff.id == only) if only else _filter(query, show)
    async with ctx.db() as session:
        rows = (await session.execute(query)).all()
    options = await _options(ctx, [row[0] for row in rows])
    now = auth(ctx.request).clock()
    visits = await _visits(ctx, [row[0] for row in rows], now)
    return [
        {
            **_card(
                ctx,
                h,
                now,
                options.get(h.id),
                phone=phone,
                assumed_name=name,
                opted_out=opted_out,
                channel=channel,
                chat=chat,
                profile_name=profile_name,
            ),
            "visit": visits.get(h.id),
        }
        for h, phone, name, opted_out, channel, chat, profile_name in rows
    ]


async def _visits(
    ctx: TenantContext, handoffs_: list[Handoff], now: datetime
) -> dict[uuid.UUID, dict[str, Any]]:
    """Visita ligada a cada passagem (D085 etapa 4): horário e, no pré-agendamento ainda válido,
    os botões "Confirmar visita" e "Outro horário" para o gestor ou o corretor da visita."""
    ids = [h.id for h in handoffs_]
    if not ids:
        return {}
    async with ctx.db() as session:
        rows = (await session.execute(
            select(Booking, TenantMember.user_id)
            .join(Resource, Resource.id == Booking.resource_id)
            .outerjoin(TenantMember, TenantMember.id == Resource.member_id)
            .where(Booking.handoff_id.in_(ids), Booking.status.in_(agenda_rules.ACTIVE_STATUSES))
            .order_by(Booking.created_at)
        )).all()  # fmt: skip
    by_id = {h.id: h for h in handoffs_}
    found: dict[uuid.UUID, dict[str, Any]] = {}
    for booking, owner in rows:
        h = by_id[booking.handoff_id] if booking.handoff_id else None
        if h is None:
            continue
        hold = booking.status == agenda_rules.HOLD and (
            booking.hold_expires_at is None or booking.hold_expires_at > now
        )
        if booking.status == agenda_rules.HOLD and not hold:
            continue
        mine = ctx.user_id in {owner, h.assigned_to, h.assumed_by}
        found[h.id] = {
            "id": booking.id, "when": visit_chat.long_label(booking.starts_at), "hold": hold,
            "can_act": hold and (ctx.is_manager or mine),
            "google": booking.external_event_id is not None,
        }  # fmt: skip
    return found


def _card(
    ctx: TenantContext,
    h: Handoff,
    now: datetime,
    option: dict[str, str | None] | None,
    *,
    phone: str | None,
    assumed_name: str | None,
    opted_out: datetime | None,
    channel: str,
    chat: str | None,
    profile_name: str | None,
) -> dict[str, Any]:
    """Dados do cartão (D071). Contato e WhatsApp só para o gestor ou quem assumiu."""
    mine = h.assumed_by == ctx.user_id
    contact_ok = can_contact(is_manager=ctx.is_manager, assumed_by_me=mine)
    simulated = is_simulated_phone(phone)
    whatsapp = channel == "whatsapp" and not simulated and h.status != HandoffStatus.OPEN
    # D083: cliente do site/Telegram que deixou contato: o corretor fala com ele por esse número.
    callback_link = h.callback_phone is not None and h.status != HandoffStatus.OPEN
    guest = guest_label(channel, phone, chat) or "(apagado a pedido)"
    if h.callback_phone:
        guest = f"{guest} · retorno: {h.callback_phone}"
    return {
        "id": h.id,
        "created": local(h.created_at),
        "reason": reason_label(h.reason),
        "summary": summary_text(h.summary),
        "status": h.status,
        "status_label": STATUS_LABELS.get(h.status, h.status),
        "guest_name": profile_name or "Cliente",
        "guest": guest if contact_ok else None,
        "assumed_by": assumed_name,
        "assumed_by_me": mine,
        "assumed": local_time(h.assumed_at, "%H:%M") if h.assumed_at else None,
        "outcome": OUTCOME_LABELS.get(h.outcome or "", None),
        "opted_out": opted_out is not None,
        "guest_notice_blocked": h.status == HandoffStatus.OPEN
        and h.guest_notice_blocked_at is not None,
        "waiting_label": waiting_label(h.created_at, now),
        "waiting_long": waiting_long(h.created_at, now),
        "channel_label": channel_label(channel, simulated=simulated),
        "wa_link": (wa_link(h.callback_phone) if callback_link else wa_link(phone))
        if (whatsapp or callback_link) and contact_ok
        else None,
        "can_set_outcome": can_set_outcome(
            status=h.status, is_manager=ctx.is_manager, assumed_by_me=mine
        ),
        "option": option,
    }


@router.get("/passagens", response_class=HTMLResponse)
async def handoff_list(
    request: Request,
    ctx: TenantCtx,
    show: str = "abertas",
    ok: str = "",
    *,
    aviso: str = "",
    erro: str = "",
) -> Response:
    show = show if show in FILTERS else "abertas"
    rows = await _handoff_rows(ctx, show)
    async with ctx.db() as session:
        paused = await takeover.paused_conversations(
            session, ctx.now(), ctx.user_id, manager=ctx.is_manager
        )
    return render(
        request, "panel/handoffs.html",
        {"rows": rows, "show": show, "outcomes": OUTCOME_LABELS, "ctx": ctx,
         "counts": await _filter_counts(ctx),
         "paused": [(p, local_time(p.until, "%d/%m %H:%M")) for p in paused],
         "notice": "Conversa devolvida ao assistente." if ok == "devolvida"
         else VISIT_NOTICES.get(aviso),
         "error": VISIT_ERRORS.get(erro)},
    )  # fmt: skip


@router.post("/passagens/{handoff_id}/assumir")
async def assume(request: Request, handoff_id: uuid.UUID, ctx: TenantCtx) -> Response:
    """Sem JS: redireciona para a lista (como sempre). Com HTMX (`HX-Request`): devolve só o
    cartão, já assumido — ou, se outra pessoa assumiu antes, o cartão atual com o aviso."""
    await verify_csrf(request)
    conflict = None
    try:
        await handoffs(request).assume(ctx.tenant_id, handoff_id, ctx.user_id, via="panel")
    except HandoffStateError as exc:
        if not request.headers.get("hx-request"):
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        conflict = str(exc)
    if not request.headers.get("hx-request"):
        return redirect("/painel/passagens")
    rows = await _handoff_rows(ctx, "todas", only=handoff_id)
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Passagem não encontrada.")
    return render(
        request, "panel/_handoff_card.html",
        {"r": rows[0], "show": "abertas", "outcomes": OUTCOME_LABELS, "conflict": conflict},
    )  # fmt: skip


@router.post("/conversas/{conversation_id}/devolver")
async def resume_assistant(
    request: Request, conversation_id: uuid.UUID, ctx: TenantCtx
) -> Response:
    """D087: devolve ao assistente uma conversa em atendimento humano antes do prazo."""
    await verify_csrf(request)
    try:
        async with ctx.db() as session:
            await takeover.resume(
                session, ctx.tenant_id, conversation_id, user_id=ctx.user_id,
                manager=ctx.is_manager, now=ctx.now(),
            )  # fmt: skip
    except takeover.TakeoverPermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    return redirect("/painel/passagens?ok=devolvida")


@router.post("/passagens/{handoff_id}/desfecho")
async def outcome(request: Request, handoff_id: uuid.UUID, ctx: TenantCtx) -> Response:
    """Gestor: qualquer passagem. Corretor: só a que ele assumiu (D071); outra → 403."""
    form = await verify_csrf(request)
    try:
        value = HandoffOutcome(str(form.get("outcome", "")))
        await handoffs(request).record_outcome(
            ctx.tenant_id, handoff_id, value, ctx.user_id, as_manager=ctx.is_manager
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Desfecho inválido.") from exc
    except HandoffPermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except HandoffStateError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return redirect(safe_next(form.get("next"), "/painel/passagens?show=sem-desfecho"))
