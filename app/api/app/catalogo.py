"""Catálogo, disponibilidade e bloqueios no app móvel (D098).

Leitura para toda a equipe; bloquear, desbloquear e confirmar datas só o gestor (no app).
Os bloqueios do app entram como os do painel (`source=panel`, `via=app` na trilha); planilha
e calendário externo só mudam na origem. A observação fica no bloqueio (não na trilha imutável).
"""

from __future__ import annotations

import calendar
import uuid
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any, Final

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app.api.app.context import AppContext, Ctx, ManagerCtx
from app.api.app.errors import ApiError
from app.api.app.views import iso
from app.core.audit import append_audit
from app.core.config import TIMEZONE
from app.domain.app_catalog import CatalogFilter, highlights, matches, price_label, type_label
from app.domain.lifecycle import OUT_OF_SERVICE
from app.domain.modality import Modality
from app.domain.render import render_brief
from app.domain.search import FRESHNESS_LIMIT
from app.models import Block, Property, Rate, Tenant
from app.models.enums import BlockSource

router = APIRouter()
MSG_END_AFTER_START: Final = "A saída precisa ser depois da entrada (a noite da saída fica livre)."
REMOVABLE: Final = frozenset({BlockSource.PANEL.value, BlockSource.REMINDER.value})
SOURCE_LABELS: Final = {
    "panel": "Bloqueio manual", "reminder": "Lembrete das 9h", "ical": "Calendário externo (iCal)",
    "spreadsheet": "Planilha", "google_sheet": "Planilha Google",
}  # fmt: skip


def _enabled(ctx: AppContext) -> list[Modality]:
    return [Modality(m) for m in ctx.tenant.modalities]


async def _catalog(ctx: AppContext) -> tuple[list[Property], dict[str, int]]:
    snapshot = ctx.tenant.active_snapshot_id
    if snapshot is None:
        return [], {}
    today = ctx.now().astimezone(TIMEZONE).date()
    async with ctx.db() as session:
        props = list(
            await session.scalars(
                select(Property).where(Property.snapshot_id == snapshot).order_by(Property.code)
            )
        )
        rows = await session.execute(
            select(Rate.property_code, func.min(Rate.daily_cents))
            .where(Rate.snapshot_id == snapshot, Rate.end_date > today)
            .group_by(Rate.property_code)
        )
        daily = {code: int(cents) for code, cents in rows.all()}
    return props, daily


def _summary(prop: Property, enabled: Sequence[Modality], daily: int | None) -> dict[str, Any]:
    data = prop.to_data()
    return {
        "code": prop.code, "title": prop.title, "neighborhood": prop.neighborhood,
        "type_label": type_label(data), "bedrooms": prop.bedrooms, "max_guests": prop.max_guests,
        "price_label": price_label(data, enabled, daily),
        "modalities": [m.value for m in data.modalities if m in enabled],
        "highlights": highlights(data),
        "address": prop.address, "postal_code": prop.postal_code,  # D101: só a equipe vê
    }  # fmt: skip


@router.get("/imoveis")
async def search(
    ctx: Ctx, q: str = Query("", max_length=100), bairro: str | None = Query(None, max_length=120),
    quartos_min: int | None = Query(None, ge=0, le=50),
    valor_max_centavos: int | None = Query(None, ge=0),
) -> dict[str, Any]:  # fmt: skip
    props, daily = await _catalog(ctx)
    enabled = _enabled(ctx)
    query = CatalogFilter(q, bairro or None, quartos_min, valor_max_centavos)
    items = [
        _summary(p, enabled, daily.get(p.code))
        for p in props
        if matches(p.to_data(), query, enabled, daily.get(p.code))
    ]
    hoods = sorted({p.neighborhood for p in props if p.neighborhood})
    return {"items": items, "neighborhoods": hoods}


async def _property(ctx: AppContext, code: str) -> tuple[Property, int | None]:
    props, daily = await _catalog(ctx)
    wanted = code.strip().upper()
    prop = next((p for p in props if p.code == wanted), None)
    if prop is None:
        raise ApiError("NOT_FOUND", f"Imóvel {wanted} não está na planilha aprovada.")
    return prop, daily.get(prop.code)


@router.get("/imoveis/{code}")
async def detail(ctx: Ctx, code: str) -> dict[str, Any]:
    prop, daily = await _property(ctx, code)
    enabled = _enabled(ctx)
    ficha = render_brief(prop.to_data(), enabled)
    return {
        **_summary(prop, enabled, daily),
        "ficha_lines": [line for line in ficha.splitlines() if line.strip()],
        "photos_url": prop.photos_url, "public_notes": prop.public_notes,
    }  # fmt: skip


def _month(raw: str) -> tuple[date, date]:
    try:
        year, month = (int(x) for x in raw.split("-"))
        first = date(year, month, 1)
    except ValueError as exc:
        raise ApiError("VALIDATION_ERROR", "Mês no formato AAAA-MM.") from exc
    return first, first + timedelta(days=calendar.monthrange(year, month)[1])


def _can_edit(ctx: AppContext) -> bool:
    return ctx.is_manager and ctx.tenant.status not in OUT_OF_SERVICE


def _block_json(ctx: AppContext, block: Block) -> dict[str, Any]:
    return {
        "id": str(block.id), "start_date": block.start_date.isoformat(),
        "end_date": block.end_date.isoformat(),
        "source_label": SOURCE_LABELS.get(block.source, "Outro"), "note": block.note,
        "can_remove": _can_edit(ctx) and block.source in REMOVABLE,
    }  # fmt: skip


@router.get("/imoveis/{code}/disponibilidade")
async def availability(
    ctx: Ctx, code: str, mes: str = Query(..., pattern=r"^\d{4}-\d{2}$")
) -> dict[str, Any]:
    prop, _ = await _property(ctx, code)
    first, after = _month(mes)
    async with ctx.db() as session:
        blocks = list(
            await session.scalars(
                select(Block)
                .where(Block.property_code == prop.code, Block.start_date < after,
                       Block.end_date > first)
                .order_by(Block.start_date)
            )
        )  # fmt: skip
    days = []
    day = first
    while day < after:
        blocked = any(b.start_date <= day < b.end_date for b in blocks)
        days.append({"date": day.isoformat(), "status": "blocked" if blocked else "free"})
        day += timedelta(days=1)
    updated = ctx.tenant.availability_updated_at
    return {
        "code": prop.code, "month": mes, "days": days,
        "blocks": [_block_json(ctx, b) for b in blocks],
        "stale": updated is None or ctx.now() - updated > FRESHNESS_LIMIT,
        "updated_at": iso(updated), "can_block": _can_edit(ctx),
    }  # fmt: skip


class BlockIn(BaseModel):
    start_date: date
    end_date: date
    note: str | None = Field(default=None, max_length=200)


@router.post("/imoveis/{code}/bloqueios", status_code=status.HTTP_201_CREATED)
async def create_block(ctx: ManagerCtx, code: str, body: BlockIn) -> dict[str, Any]:
    if body.end_date <= body.start_date:
        raise ApiError("VALIDATION_ERROR", MSG_END_AFTER_START)
    prop, _ = await _property(ctx, code)
    note = (body.note or "").strip() or None
    async with ctx.db() as session:
        clash = await session.scalar(
            select(Block.id).where(
                Block.property_code == prop.code, Block.start_date < body.end_date,
                Block.end_date > body.start_date,
            ).limit(1)
        )  # fmt: skip
        if clash is not None:
            raise ApiError("CONFLICT", "Já existe bloqueio nessas datas.")
        block = Block(
            tenant_id=ctx.tenant_id, property_code=prop.code, start_date=body.start_date,
            end_date=body.end_date, source=BlockSource.PANEL, created_by=ctx.user_id, note=note,
        )  # fmt: skip
        session.add(block)
        await session.flush()
        await append_audit(
            session, tenant_id=ctx.tenant_id, event_type="block_added",
            payload={"block_id": str(block.id), "codigo": prop.code,
                     "entrada": body.start_date.isoformat(), "saida": body.end_date.isoformat(),
                     "user_id": str(ctx.user_id), "via": "app",
                     "at": ctx.now().isoformat()},
        )  # fmt: skip
        return _block_json(ctx, block)


@router.delete("/bloqueios/{block_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_block(ctx: ManagerCtx, block_id: uuid.UUID) -> Response:
    async with ctx.db() as session:
        block = await session.get(Block, block_id)
        if block is None:
            raise ApiError("NOT_FOUND", "Bloqueio não encontrado nesta imobiliária.")
        if block.source not in REMOVABLE:
            raise ApiError(
                "CONFLICT", "Este bloqueio vem da planilha ou do calendário; altere na origem."
            )
        await session.execute(delete(Block).where(Block.id == block_id))
        await append_audit(
            session, tenant_id=ctx.tenant_id, event_type="block_removed",
            payload={"block_id": str(block_id), "codigo": block.property_code,
                     "user_id": str(ctx.user_id), "via": "app", "at": ctx.now().isoformat()},
        )  # fmt: skip
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/datas/confirmar", status_code=status.HTTP_204_NO_CONTENT)
async def confirm_dates(ctx: ManagerCtx) -> Response:
    """RF16: "as datas estão certas" — renova a validade de 24 h (RF13)."""
    async with ctx.db() as session:
        tenant = await session.get(Tenant, ctx.tenant_id, with_for_update=True)
        if tenant is None:  # pragma: no cover - a dependência já carregou
            raise ApiError("NOT_FOUND")
        tenant.availability_updated_at = ctx.now()
        await append_audit(
            session, tenant_id=ctx.tenant_id, event_type="availability_confirmed",
            payload={"user_id": str(ctx.user_id), "via": "app", "at": ctx.now().isoformat()},
        )  # fmt: skip
    return Response(status_code=status.HTTP_204_NO_CONTENT)
