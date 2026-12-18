"""Dossiê LGPD & Governança (D120): HTML imprimível (A4) e JSON auditável.

- Gestor: `/painel/dossie-lgpd` e `.json`, só da imobiliária da sessão (`ManagerCtx` + RLS).
- Operador: `/operador/imobiliarias/<id>/dossie-lgpd` e `.json`, para reuniões pré-contrato e
  auditoria. A existência da imobiliária é conferida pela política de operador (0005); a
  leitura é uma `tenant_session` com o operador identificado, como qualquer requisição.

Mesma montagem (`app/domain/lgpd_dossier.py`) e mesmo template nas duas áreas.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Final

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy import select

from app.core.rls import global_session, tenant_session
from app.domain import lgpd_dossier as dossier
from app.models import Tenant
from app.web.common import render
from app.web.context import ManagerCtx
from app.web.routes_operator import Operator
from app.workers.lgpd_dossier import collect

router = APIRouter()
NO_STORE: Final = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"}
PANEL_BASE: Final = "/painel/dossie-lgpd"


def _now(request: Request) -> datetime:
    clock = getattr(request.app.state.auth, "clock", None)
    return clock() if clock else datetime.now(UTC)


async def _build(request: Request, tenant_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, Any]:
    now = _now(request)
    async with tenant_session(request.app.state.sessions, tenant_id, user_id=user_id) as session:
        facts = await collect(session, tenant_id, request.app.state.settings, now)
    if facts is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Imobiliária não encontrada.")
    return dossier.build_lgpd_dossier(facts, now)


def _html(request: Request, data: dict[str, Any], base: str, back: str) -> Response:
    response = render(
        request, "dossie_lgpd.html",
        {"d": data, "json_url": f"{base}.json", "back_url": back, "sections": data["secoes"]},
    )  # fmt: skip
    response.headers.update(NO_STORE)
    return response


def _json(data: dict[str, Any], tenant_id: uuid.UUID) -> Response:
    name = f"dossie-lgpd-{tenant_id}-{data['dossier_sha256'][:12]}.json"
    return JSONResponse(
        data, headers={**NO_STORE, "Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.get(PANEL_BASE, response_class=HTMLResponse)
async def panel_page(request: Request, ctx: ManagerCtx) -> Response:
    data = await _build(request, ctx.tenant_id, ctx.user_id)
    return _html(request, data, PANEL_BASE, "/painel/titular")


@router.get(f"{PANEL_BASE}.json")
async def panel_json(request: Request, ctx: ManagerCtx) -> Response:
    return _json(await _build(request, ctx.tenant_id, ctx.user_id), ctx.tenant_id)


async def _operator_build(
    request: Request, operator: Operator, tenant_id: uuid.UUID
) -> dict[str, Any]:
    async with global_session(request.app.state.sessions, user_id=operator.user_uuid) as session:
        found = await session.scalar(select(Tenant.id).where(Tenant.id == tenant_id))
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Imobiliária não encontrada.")
    return await _build(request, tenant_id, operator.user_uuid)


def _operator_base(tenant_id: uuid.UUID) -> str:
    return f"/operador/imobiliarias/{tenant_id}/dossie-lgpd"


@router.get("/operador/imobiliarias/{tenant_id}/dossie-lgpd", response_class=HTMLResponse)
async def operator_page(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    data = await _operator_build(request, operator, tenant_id)
    return _html(request, data, _operator_base(tenant_id), f"/operador/imobiliarias/{tenant_id}")


@router.get("/operador/imobiliarias/{tenant_id}/dossie-lgpd.json")
async def operator_json(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    return _json(await _operator_build(request, operator, tenant_id), tenant_id)
