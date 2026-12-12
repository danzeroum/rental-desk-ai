"""Painel do gestor: escolher imobiliária, início, pausa (RF19) e passagens (RF11, RF17)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import TIMEZONE
from app.domain import agenda as agenda_rules
from app.domain import visit_chat
from app.domain.access import parse_reason
from app.domain.handoff_card import (
    can_contact,
    can_set_outcome,
    channel_label,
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
from app.workers.conversation_desk import Actor, Desk, DeskError
from app.workers.handoff_views import counts, handoff_options, visible_to
from app.workers.handoffs import HandoffService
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
    """Contagem de cada aba (Abertas, Sem desfecho, Todas), só com o que a pessoa vê (D100)."""
    async with ctx.db() as session:
        totals = await counts(session, ctx)
    return {"abertas": totals["abertas"], "sem-desfecho": totals["sem_desfecho"],
            "todas": totals["todas"]}  # fmt: skip


async def panel_desk(ctx: TenantContext) -> Desk:
    """A mesa de conversa (D100) com a imobiliária lida agora: mesmas regras do app móvel."""
    async with ctx.db() as session:
        tenant = await session.get(Tenant, ctx.tenant_id)
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    actor = Actor(tenant, ctx.user_id, ctx.is_manager, via="panel")
    return Desk.from_state(ctx.request.app.state, actor, ctx.now())


async def _options(
    ctx: TenantContext, handoffs_: list[Handoff]
) -> dict[uuid.UUID, dict[str, str | None]]:
    """Opção escolhida de cada passagem (ver `handoff_options`)."""
    async with ctx.db() as session:
        return await handoff_options(session, ctx.tenant_id, handoffs_)


async def _handoff_rows(
    ctx: TenantContext, show: str, *, only: uuid.UUID | None = None, conflict: bool = False
) -> list[dict[str, Any]]:
    """`conflict`: quem chegou atrasado ao assumir vê o cartão atual (sem telefone) com o aviso,
    mesmo sendo de colega; fora disso, corretor só vê abertas e as dele (D100)."""
    query = (
        select(
            Handoff, Contact.phone_e164, AppUser.display_name, Contact.opted_out_at,
            Contact.channel, Contact.external_user_id, Contact.profile_name,
        )
        .join(Conversation, Conversation.id == Handoff.conversation_id)
        .join(Contact, Contact.id == Conversation.contact_id)
        .outerjoin(AppUser, AppUser.id == Handoff.assumed_by)
        .where(true() if conflict and only else visible_to(ctx))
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


async def paused_for(ctx: TenantContext) -> list[tuple[takeover.Paused, str]]:
    """Conversas em atendimento humano (D087): gestor vê todas; corretor, as que assumiu."""
    async with ctx.db() as session:
        paused = await takeover.paused_conversations(
            session, ctx.now(), ctx.user_id, manager=ctx.is_manager
        )
    return [(p, local_time(p.until, "%d/%m %H:%M")) for p in paused]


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
    return render(
        request, "panel/handoffs.html",
        {"rows": await _handoff_rows(ctx, show), "show": show, "outcomes": OUTCOME_LABELS,
         "ctx": ctx, "counts": await _filter_counts(ctx), "paused": await paused_for(ctx),
         "p": None,
         "notice": "Conversa devolvida ao assistente." if ok == "devolvida"
         else VISIT_NOTICES.get(aviso),
         "error": VISIT_ERRORS.get(erro)},
    )  # fmt: skip


@router.post("/passagens/{handoff_id}/assumir")
async def assume(request: Request, handoff_id: uuid.UUID, ctx: TenantCtx) -> Response:
    """Mesma regra do app (D100): atômico e com o silêncio do assistente pelo tempo escolhido
    pela imobiliária (D087). Sem JS: redireciona. Com HTMX (`HX-Request`): devolve o cartão já
    assumido (ou, se outra pessoa assumiu antes, o cartão atual com o aviso); vindo da conversa
    aberta (`onde=conversa`), devolve a conversa inteira."""
    form = await verify_csrf(request)
    htmx = "hx-request" in request.headers
    from_pane = form.get("onde") == "conversa"
    conflict = None
    try:
        await (await panel_desk(ctx)).assume(handoff_id)
    except DeskError as exc:
        if not htmx or exc.denied.code != "HANDOFF_ALREADY_ASSUMED":
            raise
        conflict = exc.denied.message
    if from_pane:
        from app.web.routes_conversa import assumed_pane  # noqa: PLC0415 - evita ciclo

        return await assumed_pane(ctx, handoff_id, conflict=conflict, partial=htmx)
    if not htmx:
        return redirect("/painel/passagens")
    rows = await _handoff_rows(ctx, "todas", only=handoff_id, conflict=conflict is not None)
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
    """D087: devolve ao assistente uma conversa em atendimento humano antes do prazo. Gestor,
    qualquer uma; corretor, só a que assumiu (as outras dão 403). Mesma regra do app (D100)."""
    form = await verify_csrf(request)
    await (await panel_desk(ctx)).resume(conversation_id)
    return redirect(safe_next(form.get("next"), "/painel/passagens?ok=devolvida"))


@router.post("/passagens/{handoff_id}/desfecho")
async def outcome(request: Request, handoff_id: uuid.UUID, ctx: TenantCtx) -> Response:
    """Gestor: qualquer passagem. Corretor: só a que ele assumiu (D071); outra → 403. Passagem
    aberta (409) ou já encerrada com Fechou/Perdeu (409): mesma regra do app (D100)."""
    form = await verify_csrf(request)
    try:
        value = HandoffOutcome(str(form.get("outcome", "")))
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Desfecho inválido.") from exc
    await (await panel_desk(ctx)).outcome(handoff_id, value)
    return redirect(safe_next(form.get("next"), "/painel/passagens?show=sem-desfecho"))
