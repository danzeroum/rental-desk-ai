"""Agenda de visitas no painel (D085 etapa 4, D089).

- `GET  /painel/agenda`                         visitas dos próximos dias, Google Agenda e
                                                (gestor) configurações da agenda
- `POST /painel/visitas/{id}/confirmar`         confirma o pré-agendamento (mesmo serviço do "1")
- `POST /painel/visitas/{id}/recusar`           recusa o horário; o cliente recebe novas opções
- `POST /painel/agenda/configuracoes`           (gestor) liga a agenda e ajusta os padrões
- `POST /painel/agenda/google/conectar`         corretor: vai para a autorização do Google
- `GET  /painel/agenda/google/retorno`          volta do Google (state de uso único, 10 min)
- `POST /painel/agenda/google/desconectar`      corretor (a própria) ou gestor (qualquer)

Tokens nunca chegam ao navegador nem ao log; o `state` do OAuth fica no Redis preso à
imobiliária e ao usuário que pediu, e só vale uma vez.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import timedelta
from typing import Any, Final
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import append_audit
from app.core.logging import get_logger
from app.domain import agenda as rules
from app.domain import visit_chat
from app.domain.calendar_sync import STATUS_LABELS, CalendarStatus
from app.domain.catalog import PropertyData, maps_query
from app.models import Booking, Handoff, Property, Resource, Tenant, TenantMember
from app.web.common import local_time, redirect, render, safe_next, verify_csrf
from app.web.context import ManagerCtx, TenantContext, TenantCtx
from app.workers.agenda import AgendaError, sync_resources
from app.workers.calendar_sync import CalendarConnectError, CalendarSync
from app.workers.visits import VisitOutcome, VisitService

log = get_logger(__name__)
router = APIRouter(prefix="/painel")

MAPS_URL: Final = "https://www.google.com/maps/search/?api=1&query="
STATE_PREFIX: Final = "rd:gcal:state:"
STATE_SECONDS: Final = 600
CALLBACK_PATH: Final = "/painel/agenda/google/retorno"
SHOW_DAYS: Final = 14
FIELDS: Final = (
    # (chave em agenda_config, rótulo, mínimo, máximo, unidade)
    ("duration_minutes", "Duração da visita", 15, 480, "min"),
    ("step_minutes", "Intervalo entre horários", 5, 240, "min"),
    ("buffer_minutes", "Folga de deslocamento", 0, 240, "min"),
    ("min_notice_minutes", "Antecedência mínima", 0, 10080, "min"),
    ("horizon_days", "Oferecer até", 1, 60, "dias"),
    ("hold_minutes", "Validade do pré-agendamento", 10, 10080, "min"),
    ("max_reoffers", "Novas ofertas após recusa", 0, rules.MAX_REOFFERS, "vezes"),
)
NOTICES: Final = {
    "confirmada": "Visita confirmada. O cliente recebeu a confirmação.",
    "confirmada-sem-aviso": (
        "Visita confirmada, mas o cliente não pôde ser avisado por mensagem automática (fora da "
        "janela de 24 h do WhatsApp, assistente pausado ou canal indisponível). Avise o cliente."
    ),
    "reoferta": "Horário recusado. O cliente recebeu novas opções de horário.",
    "equipe": (
        "Horário recusado. Não há nova oferta automática (limite atingido, sem horário livre ou "
        "fora da janela de mensagem): combine o horário direto com o cliente."
    ),
    "config": "Configurações da agenda salvas.",
    "google": "Google Agenda conectado. Os seus compromissos passam a bloquear horários.",
    "google-saiu": "Google Agenda desconectado. Vale só a agenda interna.",
}
ERRORS: Final = {
    "reservado": "Esse horário não está mais reservado; ofereça outro ao cliente.",
    "vencido": "O pré-agendamento venceu; ofereça outro horário ao cliente.",
    "compromisso": (
        "Você tem outro compromisso nesse horário; recuse para o cliente receber outra opção."
    ),
    "liberado": "Esse horário já não está reservado.",
    "indisponivel": "O Google Agenda ainda não está disponível neste servidor.",
    "state": "Link de conexão vencido. Tente conectar de novo.",
    "cancelado": "Conexão cancelada no Google.",
    "recusado": "O Google recusou a autorização; tente de novo.",
    "sem-resposta": "O Google não respondeu; tente de novo.",
    "permissao": (
        "Faltou permitir o acesso à agenda; conecte de novo e marque as duas permissões."
    ),
    "falha": "Não foi possível concluir. Atualize a página e tente de novo.",
    **{
        f"config-{key}": f"{label}: use um número de {low} a {high}."
        for key, label, low, high, _unit in FIELDS
    },
}


def error_key(message: str) -> str:
    """Mensagem do serviço → chave da URL (o painel só mostra textos conhecidos)."""
    wanted = message.strip().rstrip(".").lower()
    for key, text in ERRORS.items():
        if text.rstrip(".").lower() == wanted:
            return key
    return "falha"


def _visits(request: Request) -> VisitService:
    service: VisitService = request.app.state.visits
    return service


def _sync(request: Request) -> CalendarSync:
    service: CalendarSync = request.app.state.agenda_sync
    return service


def _outcome_key(outcome: VisitOutcome) -> str:
    if outcome.reoffered:
        return "reoferta"
    if outcome.escalated:
        return "equipe"
    return "confirmada" if outcome.client_notified else "confirmada-sem-aviso"


async def _my_resource(session: AsyncSession, ctx: TenantContext) -> Resource | None:
    await sync_resources(session, ctx.tenant_id)
    return await session.scalar(
        select(Resource).join(TenantMember, TenantMember.id == Resource.member_id)
        .where(TenantMember.user_id == ctx.user_id, Resource.active.is_(True))
    )  # fmt: skip


async def can_act(session: AsyncSession, ctx: TenantContext, booking_id: uuid.UUID) -> bool:
    """Gestor: qualquer visita. Corretor: a dele, a que avisamos a ele ou a que ele assumiu."""
    if ctx.is_manager:
        return True
    found = await session.scalar(
        select(Booking.id)
        .outerjoin(Handoff, Handoff.id == Booking.handoff_id)
        .join(Resource, Resource.id == Booking.resource_id)
        .outerjoin(TenantMember, TenantMember.id == Resource.member_id)
        .where(Booking.id == booking_id, or_(
            TenantMember.user_id == ctx.user_id, Handoff.assigned_to == ctx.user_id,
            Handoff.assumed_by == ctx.user_id,
        ))
    )  # fmt: skip
    return found is not None


# --- Página ---------------------------------------------------------------------------------


async def _visit_rows(session: AsyncSession, ctx: TenantContext) -> list[dict[str, Any]]:
    now = ctx.now()
    query = (
        select(Booking, Resource.name, TenantMember.user_id)
        .join(Resource, Resource.id == Booking.resource_id)
        .outerjoin(TenantMember, TenantMember.id == Resource.member_id)
        .where(
            Booking.status.in_(rules.ACTIVE_STATUSES),
            Booking.ends_at > now, Booking.starts_at < now + timedelta(days=SHOW_DAYS),
        )
        .order_by(Booking.starts_at)
    )  # fmt: skip
    rows = []
    found = (await session.execute(query)).all()
    props = await _properties(session, ctx, {b.property_code for b, *_ in found if b.property_code})
    for booking, broker, owner in found:
        hold = booking.status == rules.HOLD and (
            booking.hold_expires_at is None or booking.hold_expires_at > now
        )
        if booking.status == rules.HOLD and not hold:
            continue  # vencido: o job de expiração tira da agenda
        if (
            not ctx.is_manager
            and owner != ctx.user_id
            and not await can_act(session, ctx, booking.id)
        ):
            continue
        prop = props.get(booking.property_code or "")
        query_text = maps_query(prop) if prop else None
        rows.append({
            "id": booking.id, "when": visit_chat.long_label(booking.starts_at),
            "property": booking.property_code or "—", "broker": broker,
            "address": ", ".join(x for x in (prop.address, prop.postal_code) if x)
            if prop else None,
            "maps_url": MAPS_URL + quote(query_text, safe="") if query_text else None,
            "hold": hold, "google": booking.external_event_id is not None,
            "expires": local_time(booking.hold_expires_at, "%d/%m %H:%M") if hold else None,
            "handoff": booking.handoff_id,
        })  # fmt: skip
    return rows


async def _properties(
    session: AsyncSession, ctx: TenantContext, codes: set[str]
) -> dict[str, PropertyData]:
    """Imóveis das visitas no catálogo ativo (D101: endereço só para a equipe e o mapa)."""
    if not codes:
        return {}
    snapshot_id = await session.scalar(
        select(Tenant.active_snapshot_id).where(Tenant.id == ctx.tenant_id)
    )
    if snapshot_id is None:
        return {}
    rows = await session.scalars(
        select(Property).where(Property.snapshot_id == snapshot_id, Property.code.in_(codes))
    )
    return {p.code: p.to_data() for p in rows}


@router.get("/agenda", response_class=HTMLResponse)
async def agenda_page(
    request: Request, ctx: TenantCtx, aviso: str = "", erro: str = ""
) -> Response:
    sync = _sync(request)
    async with ctx.db() as session:
        tenant = await session.get(Tenant, ctx.tenant_id)
        mine = await _my_resource(session, ctx)
        visits = await _visit_rows(session, ctx)
    config = (tenant.agenda_config if tenant else None) or {}
    settings = rules.Settings.from_json(config)
    statuses = await sync.statuses(ctx.tenant_id)
    own = next((s for s in statuses if mine and s.resource_id == mine.id), None)
    values = {
        "duration_minutes": int(settings.duration.total_seconds() // 60),
        "step_minutes": int(settings.step.total_seconds() // 60),
        "buffer_minutes": int(settings.buffer.total_seconds() // 60),
        "min_notice_minutes": int(settings.min_notice.total_seconds() // 60),
        "horizon_days": settings.horizon_days,
        "hold_minutes": int(settings.hold_for.total_seconds() // 60),
        "max_reoffers": settings.max_reoffers,
    }
    return render(request, "panel/agenda.html", {
        "ctx": ctx, "visits": visits, "enabled": bool(config.get("enabled")),
        "fields": [(key, label, low, high, unit, values[key]) for key, label, low, high, unit
                   in FIELDS],
        "own": own, "own_label": STATUS_LABELS[own.status] if own else None,
        "is_broker": mine is not None, "google_available": sync.available,
        "brokers": [(s, STATUS_LABELS[s.status], local_time(s.last_ok_at, "%d/%m %H:%M")
                     if s.last_ok_at else None) for s in statuses],
        "statuses": CalendarStatus,
        "notice": NOTICES.get(aviso), "error": ERRORS.get(erro),
    })  # fmt: skip


# --- Confirmar e recusar ----------------------------------------------------------------------


async def _act(request: Request, ctx: TenantContext, booking_id: uuid.UUID, action: str) -> str:
    form = await verify_csrf(request)
    back = safe_next(form.get("next"), "/painel/agenda")
    async with ctx.db() as session:
        allowed = await can_act(session, ctx, booking_id)
    if not allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Essa visita é de outro corretor.")
    service = _visits(request)
    try:
        if action == "confirmar":
            outcome = await service.confirm(ctx.tenant_id, booking_id, ctx.user_id, via="panel")
        else:
            outcome = await service.decline(ctx.tenant_id, booking_id, ctx.user_id, via="panel")
    except AgendaError as exc:
        return _with(back, "erro", error_key(str(exc)))
    return _with(back, "aviso", _outcome_key(outcome))


def _with(url: str, key: str, value: str) -> str:
    return f"{url}{'&' if '?' in url else '?'}{key}={quote(value)}"


@router.post("/visitas/{booking_id}/confirmar")
async def confirm_visit(request: Request, booking_id: uuid.UUID, ctx: TenantCtx) -> Response:
    return redirect(await _act(request, ctx, booking_id, "confirmar"))


@router.post("/visitas/{booking_id}/recusar")
async def decline_visit(request: Request, booking_id: uuid.UUID, ctx: TenantCtx) -> Response:
    return redirect(await _act(request, ctx, booking_id, "recusar"))


# --- Configurações (gestor) ---------------------------------------------------------------------


@router.post("/agenda/configuracoes")
async def save_config(request: Request, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    data: dict[str, Any] = {"enabled": form.get("enabled") == "1"}
    for key, _label, low, high, _unit in FIELDS:
        raw = str(form.get(key, "")).strip()
        if not raw.isdigit() or not low <= int(raw) <= high:
            return redirect(f"/painel/agenda?erro=config-{key}")
        data[key] = int(raw)
    async with ctx.db() as session:
        await session.execute(
            update(Tenant).where(Tenant.id == ctx.tenant_id).values(agenda_config=data)
        )
        await append_audit(
            session, tenant_id=ctx.tenant_id, event_type="agenda_config_changed",
            payload={"user_id": str(ctx.user_id), **data},
        )  # fmt: skip
    return redirect("/painel/agenda?aviso=config")


# --- Google Agenda ------------------------------------------------------------------------------


def _callback_url(request: Request) -> str:
    return str(request.app.state.settings.public_base_url).rstrip("/") + CALLBACK_PATH


@router.post("/agenda/google/conectar")
async def google_connect(request: Request, ctx: TenantCtx) -> Response:
    await verify_csrf(request)
    sync = _sync(request)
    if not sync.available or sync.api is None:
        return redirect("/painel/agenda?erro=indisponivel")
    async with ctx.db() as session:
        mine = await _my_resource(session, ctx)
    if mine is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Só corretor conecta a própria agenda.")
    state = secrets.token_urlsafe(32)
    await request.app.state.redis.set(
        STATE_PREFIX + state, json.dumps({
            "tenant": str(ctx.tenant_id), "user": str(ctx.user_id), "resource": str(mine.id),
        }), ex=STATE_SECONDS,
    )  # fmt: skip
    return redirect(sync.api.authorize_url(state=state, redirect_uri=_callback_url(request)))


@router.get("/agenda/google/retorno")
async def google_callback(
    request: Request, ctx: TenantCtx, state: str = "", code: str = "", error: str = ""
) -> Response:
    raw = await request.app.state.redis.getdel(STATE_PREFIX + state) if state else None
    data = json.loads(raw) if raw else None
    if not data or data.get("tenant") != str(ctx.tenant_id) or data.get("user") != str(ctx.user_id):
        log.warning("oauth_google_state_invalido")
        return redirect("/painel/agenda?erro=state")
    if error or not code:
        return redirect("/painel/agenda?erro=cancelado")
    try:
        await _sync(request).connect(
            ctx.tenant_id, uuid.UUID(data["resource"]), code=code,
            redirect_uri=_callback_url(request), user_id=ctx.user_id,
        )  # fmt: skip
    except CalendarConnectError as exc:
        return redirect(f"/painel/agenda?erro={error_key(str(exc))}")
    return redirect("/painel/agenda?aviso=google")


@router.post("/agenda/google/desconectar")
async def google_disconnect(request: Request, ctx: TenantCtx) -> Response:
    form = await verify_csrf(request)
    try:
        resource_id = uuid.UUID(str(form.get("resource", "")))
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Corretor inválido.") from exc
    async with ctx.db() as session:
        mine = await _my_resource(session, ctx)
    if not ctx.is_manager and (mine is None or mine.id != resource_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Só o gestor desconecta outro corretor.")
    await _sync(request).disconnect(ctx.tenant_id, resource_id, user_id=ctx.user_id)
    return redirect("/painel/agenda?aviso=google-saiu")
