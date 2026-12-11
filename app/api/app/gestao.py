"""Resultados, equipe, plantão e configurações no app móvel (D098).

Mesmas contas e regras do painel: métricas de `collect_period` (RF18/RF30), convite e remoção
de `workers.team`, pausa do assistente do `HandoffService` (RF19), horário validado por
`BusinessHours`. Remover alguém ou encerrar as sessões dele vale na hora (REST e tempo real).
"""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta
from typing import Any, Final

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.app.context import AppContext, Ctx, ManagerCtx
from app.api.app.errors import ApiError
from app.api.app.views import ctx_me, iso
from app.core import app_events
from app.core.audit import append_audit
from app.core.config import TIMEZONE
from app.domain.hours import BusinessHours, InvalidHoursError
from app.domain.render import br_date
from app.models import AppUser, Handoff, Tenant, TenantMember
from app.models.enums import DutyStatus, HandoffOutcome, HandoffStatus
from app.web.auth import AuthService
from app.workers import team
from app.workers.channels import telegram_status, web_status, whatsapp_status
from app.workers.handoffs import HandoffService
from app.workers.reports import collect_period

router = APIRouter()
PERIOD_DAYS: Final = {"hoje": 1, "7d": 7, "30d": 30}
NOT_IN_TEAM: Final = "Pessoa não encontrada na equipe."


# --- Resultados -----------------------------------------------------------------------------


def _minutes(waits: list[float]) -> int | None:
    return int(sum(waits) / len(waits) // 60) if waits else None


def _team_metrics(rows: list[tuple[Handoff, str]]) -> list[dict[str, Any]]:
    by_user: dict[uuid.UUID, dict[str, Any]] = {}
    for handoff, name in rows:
        if handoff.assumed_by is None:
            continue
        item = by_user.setdefault(handoff.assumed_by, {
            "user": {"id": str(handoff.assumed_by), "name": name}, "handoffs": 0, "won": 0,
            "lost": 0, "_waits": [],
        })  # fmt: skip
        item["handoffs"] += 1
        item["won"] += handoff.outcome == HandoffOutcome.WON
        item["lost"] += handoff.outcome == HandoffOutcome.LOST
        if handoff.assumed_at:
            item["_waits"].append((handoff.assumed_at - handoff.created_at).total_seconds())
    team_rows = []
    for item in by_user.values():
        waits = item.pop("_waits")
        team_rows.append({**item, "avg_response_minutes": _minutes(waits)})
    return sorted(team_rows, key=lambda r: (-r["won"], r["user"]["name"]))


@router.get("/resultados")
async def results(
    ctx: Ctx, periodo: str = Query("7d", pattern="^(hoje|7d|30d)$")
) -> dict[str, Any]:
    days = PERIOD_DAYS[periodo]
    today = ctx.now().astimezone(TIMEZONE).date()
    first = today - timedelta(days=days - 1)
    start = datetime.combine(first, time.min, TIMEZONE)
    end = datetime.combine(today + timedelta(days=1), time.min, TIMEZONE)
    async with ctx.db() as session:
        tenant = await _tenant(session, ctx)
        data = await collect_period(session, tenant, (first, today + timedelta(days=1)))
        rows = [
            (h, name or "Equipe")
            for h, name in (await session.execute(
                select(Handoff, AppUser.display_name)
                .outerjoin(AppUser, AppUser.id == Handoff.assumed_by)
                .where(Handoff.created_at >= start, Handoff.created_at < end)
            )).all()
        ]  # fmt: skip
        open_now = await session.scalar(
            select(func.count()).select_from(Handoff).where(Handoff.status == HandoffStatus.OPEN)
        )
    scoped = rows if ctx.is_manager else [r for r in rows if r[0].assumed_by == ctx.user_id]
    handoffs = [h for h, _ in scoped]
    waits = [(h.assumed_at - h.created_at).total_seconds() for h in handoffs if h.assumed_at]
    return {
        "scope": "tenant" if ctx.is_manager else "me",
        "range_label": f"Hoje, {br_date(today)}" if days == 1
        else f"{br_date(first)} a {br_date(today)}",
        "contacts": data.metrics.contacts if ctx.is_manager else 0,
        "handoffs": len(handoffs),
        "open_handoffs": int(open_now or 0) if ctx.is_manager else 0,
        "won": sum(h.outcome == HandoffOutcome.WON for h in handoffs),
        "lost": sum(h.outcome == HandoffOutcome.LOST for h in handoffs),
        "pending": sum(
            h.status == HandoffStatus.ASSUMED
            and h.outcome not in {HandoffOutcome.WON, HandoffOutcome.LOST}
            for h in handoffs
        ),
        "avg_wait_minutes": _minutes(waits),
        "offered_value_cents": data.metrics.offered_value_cents if ctx.is_manager else None,
        "team": _team_metrics(rows) if ctx.is_manager else [],
    }  # fmt: skip


# --- Equipe ---------------------------------------------------------------------------------


def _member_json(ctx: AppContext, member: TenantMember, user: AppUser) -> dict[str, Any]:
    return {
        "id": str(user.id), "name": user.display_name, "email": user.email, "role": member.role,
        "duty_status": member.duty_status, "active": user.is_active and bool(user.password_hash),
        "pending_invite": not user.password_hash, "is_me": user.id == ctx.user_id,
    }  # fmt: skip


async def _members(ctx: AppContext, only: uuid.UUID | None = None) -> list[dict[str, Any]]:
    query = select(TenantMember, AppUser).join(AppUser, AppUser.id == TenantMember.user_id)
    if only is not None:
        query = query.where(TenantMember.user_id == only)
    async with ctx.db() as session:
        rows = (await session.execute(query.order_by(AppUser.display_name))).all()
    return [_member_json(ctx, m, u) for m, u in rows]


@router.get("/equipe")
async def team_list(ctx: ManagerCtx) -> list[dict[str, Any]]:
    return await _members(ctx)


class InviteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    role: str = Field(pattern="^(gestor|corretor)$")


def _auth(ctx: AppContext) -> AuthService:
    service: AuthService = ctx.request.app.state.auth
    return service


@router.post("/equipe", status_code=status.HTTP_201_CREATED)
async def invite(ctx: ManagerCtx, body: InviteIn) -> dict[str, Any]:
    try:
        user = await team.invite(
            ctx.request.app.state.sessions, _auth(ctx), tenant_id=ctx.tenant_id,
            tenant_name=ctx.tenant.name, by=ctx.user_id, name=body.name, email=body.email,
            role=body.role,
        )  # fmt: skip
    except team.TeamError as exc:
        raise ApiError(exc.code, str(exc)) from exc
    return (await _members(ctx, user.id))[0]


@router.delete("/equipe/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(ctx: ManagerCtx, user_id: uuid.UUID) -> Response:
    try:
        async with ctx.db() as session:
            await team.remove(
                session, tenant_id=ctx.tenant_id, user_id=user_id, by=ctx.user_id, now=ctx.now()
            )
            await ctx.state.sessions.revoke_user(
                session, ctx.tenant_id, user_id, by=ctx.user_id, devices=True
            )
    except team.TeamError as exc:
        raise ApiError(exc.code, str(exc)) from exc
    await _auth(ctx).end_all_sessions(user_id)  # painel também (igual à remoção pelo painel)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _require_member(ctx: AppContext, user_id: uuid.UUID) -> None:
    if not await _members(ctx, user_id):
        raise ApiError("NOT_FOUND", NOT_IN_TEAM)


@router.post("/equipe/{user_id}/sessoes/revogar", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_sessions(ctx: ManagerCtx, user_id: uuid.UUID) -> Response:
    await _require_member(ctx, user_id)
    async with ctx.db() as session:
        await ctx.state.sessions.revoke_user(
            session, ctx.tenant_id, user_id, by=ctx.user_id, devices=False
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class DutyIn(BaseModel):
    status: DutyStatus


async def _set_duty(ctx: AppContext, user_id: uuid.UUID, value: DutyStatus) -> None:
    async with ctx.db() as session:
        result = await session.execute(
            update(TenantMember)
            .where(TenantMember.user_id == user_id)
            .values(duty_status=value.value)
            .returning(TenantMember.id)
        )
        if result.first() is None:
            raise ApiError("NOT_FOUND", NOT_IN_TEAM)
        await append_audit(
            session, tenant_id=ctx.tenant_id, event_type="duty_status_changed",
            payload={"user_id": str(user_id), "status": value.value, "by": str(ctx.user_id),
                     "via": "app"},
        )  # fmt: skip


@router.put("/equipe/{user_id}/plantao")
async def member_duty(ctx: ManagerCtx, user_id: uuid.UUID, body: DutyIn) -> dict[str, Any]:
    await _set_duty(ctx, user_id, body.status)
    return (await _members(ctx, user_id))[0]


@router.put("/me/plantao")
async def my_duty(ctx: Ctx, body: DutyIn) -> dict[str, Any]:
    await _set_duty(ctx, ctx.user_id, body.status)
    ctx.member.duty_status = body.status.value
    return ctx_me(ctx)


# --- Configurações --------------------------------------------------------------------------


def _health(enabled: bool, ready: bool, detail_ok: str, detail_warn: str) -> tuple[str, str]:
    if not enabled:
        return "off", "Desativado"
    return ("ok", detail_ok) if ready else ("warning", detail_warn)


async def _tenant(session: AsyncSession, ctx: AppContext) -> Tenant:
    """Imobiliária fresca (a do contexto pode estar desatualizada após uma escrita)."""
    tenant = await session.get(Tenant, ctx.tenant_id)
    if tenant is None:  # pragma: no cover - a dependência acabou de carregá-la
        raise ApiError("NOT_FOUND")
    return tenant


async def _settings(ctx: AppContext) -> dict[str, Any]:
    async with ctx.db() as session:
        tenant = await _tenant(session, ctx)
        wa = await whatsapp_status(session)
        tg = await telegram_status(session)
        web = await web_status(session)
    channels = []
    level, detail = _health(wa.enabled, wa.display_phone is not None, "Número conectado",
                            "Número de WhatsApp não conectado")  # fmt: skip
    channels.append(
        {
            "channel": "whatsapp",
            "enabled": wa.enabled,
            "health": level,
            "detail": detail,
            "last_inbound_at": None,
            "last_outbound_at": None,
        }
    )
    level, detail = _health(tg.enabled, tg.has_token and tg.registered, "Bot ativo", tg.state)
    channels.append(
        {
            "channel": "telegram",
            "enabled": tg.enabled,
            "health": level,
            "detail": detail,
            "last_inbound_at": iso(tg.last_inbound_at),
            "last_outbound_at": iso(tg.last_outbound_at),
        }
    )
    level, detail = _health(web.enabled, web.ready, "Chat do site ativo",
                            "Configure o endereço do site no painel")  # fmt: skip
    channels.append(
        {
            "channel": "web",
            "enabled": web.enabled,
            "health": level,
            "detail": detail,
            "last_inbound_at": iso(web.last_inbound_at),
            "last_outbound_at": iso(web.last_outbound_at),
        }
    )
    hours = BusinessHours.from_json(tenant.broker_hours or None).to_json()
    return {
        "assistant_paused": tenant.paused_at is not None,
        "assistant_name": tenant.assistant_name,
        "broker_hours": {str(d): hours.get(str(d), []) for d in range(7)},
        "human_takeover_minutes": tenant.human_takeover_minutes,
        "channels": channels,
    }


@router.get("/configuracoes")
async def settings(ctx: ManagerCtx) -> dict[str, Any]:
    return await _settings(ctx)


class PauseIn(BaseModel):
    paused: bool


@router.post("/assistente/pausa")
async def pause(ctx: ManagerCtx, body: PauseIn) -> dict[str, Any]:
    service: HandoffService = ctx.request.app.state.handoffs
    await service.set_paused(ctx.tenant_id, paused=body.paused, user_id=ctx.user_id)
    await app_events.publish_now(app_events.AppEvent(
        ctx.tenant_id, app_events.TENANT_STATUS,
        {"status": ctx.tenant.status, "assistant_paused": body.paused},
    ))  # fmt: skip
    return await _settings(ctx)


class HoursIn(BaseModel):
    broker_hours: dict[str, list[list[str]]]


@router.put("/configuracoes/horario")
async def save_hours(ctx: ManagerCtx, body: HoursIn) -> dict[str, Any]:
    if not any(body.broker_hours.values()):  # vazio voltaria ao horário padrão: recusa
        raise ApiError("VALIDATION_ERROR", "Informe pelo menos um turno na semana.")
    try:
        hours = BusinessHours.from_json(body.broker_hours).to_json()
    except InvalidHoursError as exc:
        raise ApiError(
            "VALIDATION_ERROR", "Horário inválido: use HH:MM e o fim depois do início."
        ) from exc
    async with ctx.db() as session:
        await session.execute(
            update(Tenant).where(Tenant.id == ctx.tenant_id).values(broker_hours=hours)
        )
        await append_audit(
            session, tenant_id=ctx.tenant_id, event_type="settings_changed",
            payload={"user_id": str(ctx.user_id), "broker_hours": hours, "via": "app"},
        )  # fmt: skip
    return await _settings(ctx)
