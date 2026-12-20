"""Fila "Propostas / Lances pendentes" (D129, P-02 subfluxo de lance).

Corretores e gestores da imobiliária veem a Ficha da Proposta: imóvel, valor/condição citados pelo
cliente, trecho literal (mascarado), data e hora de Brasília e os selos "Fora do horário" e
"Intenção não vinculante". "Marcar como retornado" grava quem e quando (POST com CSRF, auditado).
O contato aparece só para o gestor ou para quem assumiu a passagem (D071/D100).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from app.domain import proposal
from app.web.common import redirect, render, verify_csrf
from app.web.context import TenantContext, TenantCtx
from app.workers.proposals import Viewer, mark_returned, queue

router = APIRouter(prefix="/painel")
NOTICES = {
    "retornado": "Proposta marcada como retornada.",
    "indisponivel": "Essa proposta já foi retornada ou não existe mais.",
}


def _viewer(ctx: TenantContext) -> Viewer:
    return Viewer(ctx.tenant_id, ctx.user_id, ctx.is_manager)


@router.get("/propostas", response_class=HTMLResponse)
async def proposals(
    request: Request, ctx: TenantCtx, mostrar: str | None = None, aviso: str | None = None
) -> Response:
    pending = mostrar != "retornadas"
    async with ctx.db() as session:
        items = await queue(session, _viewer(ctx), pending=pending)
    return render(
        request, "panel/propostas.html",
        {"items": items, "pending": pending, "notice": NOTICES.get(aviso or ""),
         "qualification": proposal.QUALIFICATION},
    )  # fmt: skip


@router.post("/propostas/{proposal_id}/retornado")
async def returned(request: Request, proposal_id: uuid.UUID, ctx: TenantCtx) -> Response:
    await verify_csrf(request)
    async with ctx.db() as session:
        changed = await mark_returned(session, _viewer(ctx), proposal_id, ctx.now())
    return redirect(f"/painel/propostas?aviso={'retornado' if changed else 'indisponivel'}")
