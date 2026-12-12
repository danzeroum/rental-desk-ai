"""Agenda de visitas no app móvel (D098): lista do dia/semana, confirmar e recusar.

Confirmar e recusar usam o `VisitService` do painel (mesma regra, mesmo aviso ao cliente).
Corretor vê só as visitas dele; gestor escolhe entre as dele e as de todos.
"""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta
from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.app.context import AppContext, Ctx
from app.api.app.errors import ApiError
from app.api.app.views import iso
from app.core.config import TIMEZONE
from app.domain import agenda as agenda_rules
from app.domain.catalog import maps_query
from app.models import AppUser, Booking, Contact, Conversation, Property, Resource, TenantMember
from app.workers.agenda import AgendaError
from app.workers.visits import VisitService

router = APIRouter()
VISIT_DAYS = {"hoje": 1, "semana": 7}


def _status(booking: Booking, now: datetime) -> str:
    expired_hold = (
        booking.status == agenda_rules.HOLD
        and booking.hold_expires_at is not None
        and booking.hold_expires_at <= now
    )
    return agenda_rules.EXPIRED if expired_hold else booking.status


async def _visits(ctx: AppContext, *, start: datetime, end: datetime | None = None,
                  only: uuid.UUID | None = None, mine: bool) -> list[dict[str, Any]]:  # fmt: skip
    query = (
        select(Booking, TenantMember.user_id, Resource.name, AppUser.display_name,
               Contact.profile_name)
        .join(Resource, Resource.id == Booking.resource_id)
        .outerjoin(TenantMember, TenantMember.id == Resource.member_id)
        .outerjoin(AppUser, AppUser.id == TenantMember.user_id)
        .outerjoin(Conversation, Conversation.id == Booking.conversation_id)
        .outerjoin(Contact, Contact.id == Conversation.contact_id)
        .order_by(Booking.starts_at)
    )  # fmt: skip
    if only is not None:
        query = query.where(Booking.id == only)
    else:
        query = query.where(Booking.starts_at >= start, Booking.starts_at < (end or start))
    if mine:
        query = query.where(TenantMember.user_id == ctx.user_id)
    async with ctx.db() as session:
        rows = (await session.execute(query)).all()
        codes = {b.property_code for b, *_ in rows if b.property_code}
        props: dict[str, Property] = {}
        if codes and ctx.tenant.active_snapshot_id:
            props = {
                p.code: p
                for p in await session.scalars(
                    select(Property).where(
                        Property.snapshot_id == ctx.tenant.active_snapshot_id,
                        Property.code.in_(codes),
                    )
                )
            }
    now = ctx.now()
    out = []
    for booking, owner, resource_name, owner_name, guest in rows:
        prop = props.get(booking.property_code or "")
        status = _status(booking, now)
        out.append({
            "id": str(booking.id), "starts_at": iso(booking.starts_at),
            "ends_at": iso(booking.ends_at), "status": status,
            "broker": {"id": str(owner) if owner else "", "name": owner_name or resource_name},
            "property_code": booking.property_code,
            "property_title": prop.title if prop else None,
            "neighborhood": prop.neighborhood if prop else None,
            "maps_query": maps_query(prop.to_data()) if prop else None,
            "address": prop.address if prop else None,
            "postal_code": prop.postal_code if prop else None,
            "hold_expires_at": iso(booking.hold_expires_at),
            "conversation_id": str(booking.conversation_id) if booking.conversation_id else None,
            "handoff_id": str(booking.handoff_id) if booking.handoff_id else None,
            "guest_name": guest,
            "can_act": status == agenda_rules.HOLD and (ctx.is_manager or owner == ctx.user_id),
        })  # fmt: skip
    return out


@router.get("/visitas")
async def list_visits(
    ctx: Ctx, periodo: str = Query("hoje", pattern="^(hoje|semana)$"),
    escopo: str = Query("minhas", pattern="^(minhas|todas)$"),
) -> list[dict[str, Any]]:  # fmt: skip
    today = ctx.now().astimezone(TIMEZONE).date()
    start = datetime.combine(today, time.min, TIMEZONE)
    end = start + timedelta(days=VISIT_DAYS[periodo])
    mine = escopo == "minhas" or not ctx.is_manager
    return await _visits(ctx, start=start, end=end, mine=mine)


async def _one(ctx: AppContext, visit_id: uuid.UUID) -> dict[str, Any]:
    found = await _visits(ctx, start=ctx.now(), only=visit_id, mine=not ctx.is_manager)
    if not found:
        raise ApiError("NOT_FOUND", "Visita não encontrada nesta imobiliária.")
    return found[0]


def _service(ctx: AppContext) -> VisitService:
    service: VisitService = ctx.request.app.state.visits
    return service


async def _act(ctx: AppContext, visit_id: uuid.UUID, *, confirm: bool) -> dict[str, Any]:
    visit = await _one(ctx, visit_id)
    if not visit["can_act"]:
        raise ApiError("CONFLICT", "Esta visita não está mais esperando confirmação.")
    service = _service(ctx)
    action = service.confirm if confirm else service.decline
    try:
        await action(ctx.tenant_id, visit_id, ctx.user_id, via="app")
    except AgendaError as exc:
        raise ApiError("CONFLICT", str(exc)) from exc
    return await _one(ctx, visit_id)


@router.post("/visitas/{visit_id}/confirmar")
async def confirm(ctx: Ctx, visit_id: uuid.UUID) -> dict[str, Any]:
    return await _act(ctx, visit_id, confirm=True)


@router.post("/visitas/{visit_id}/recusar")
async def decline(ctx: Ctx, visit_id: uuid.UUID) -> dict[str, Any]:
    return await _act(ctx, visit_id, confirm=False)
