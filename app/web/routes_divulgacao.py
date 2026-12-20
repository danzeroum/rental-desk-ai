"""Central "Divulgar este imóvel" no painel (D129, P-05/P-06): kit por imóvel aprovado, placa A4
e Ficha Oficial A4 com QR Code gerado no servidor (segno, sem API externa).

Qualquer membro da imobiliária (gestor ou corretor) usa; tudo sob RLS da imobiliária da sessão.
Imobiliária suspensa ou arquivada não gera material novo: o link impresso cairia no 404.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import TIMEZONE
from app.core.security import qr_svg
from app.domain import divulgacao
from app.domain.catalog import PropertyData
from app.domain.lifecycle import OUT_OF_SERVICE
from app.domain.render import br_date
from app.domain.sharing import PublicListing, parse_ref
from app.models import Tenant
from app.web.common import render
from app.web.context import TenantContext, TenantCtx
from app.workers.divulgacao import agency, approved_listing, kit_page

router = APIRouter(prefix="/painel")
FICHA_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: https:; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)
OUT_OF_SERVICE_MESSAGE = (
    "Imobiliária suspensa ou arquivada: o link curto fica fora do ar e não há material novo "
    "de divulgação. Fale com o suporte."
)


def _today(ctx: TenantContext) -> date:
    return ctx.now().astimezone(TIMEZONE).date()


def _origin(request: Request) -> str:
    return str(request.app.state.settings.public_base_url).rstrip("/")


async def _tenant(ctx: TenantContext, session: AsyncSession) -> Tenant:
    tenant = await session.scalar(select(Tenant).where(Tenant.id == ctx.tenant_id))
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if tenant.status in OUT_OF_SERVICE:
        raise HTTPException(status.HTTP_403_FORBIDDEN, OUT_OF_SERVICE_MESSAGE)
    return tenant


@router.get("/imoveis", response_class=HTMLResponse)
async def kit_list(
    request: Request, ctx: TenantCtx, q: str | None = None, pagina: int = 1
) -> Response:
    async with ctx.db() as session:
        tenant = await session.scalar(select(Tenant).where(Tenant.id == ctx.tenant_id))
        if tenant is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND)
        blocked = tenant.status in OUT_OF_SERVICE
        data = (
            None
            if blocked
            else await kit_page(
                session, tenant, _origin(request), query=q, page=pagina, today=_today(ctx)
            )
        )
    return render(
        request, "panel/divulgar.html",
        {"data": data, "q": (q or "").strip()[:60], "blocked": blocked,
         "blocked_message": OUT_OF_SERVICE_MESSAGE},
    )  # fmt: skip


async def _printable(
    request: Request, ctx: TenantContext, ref: str
) -> tuple[PublicListing, PropertyData, divulgacao.Agency]:
    code = parse_ref(ref)
    if code is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    async with ctx.db() as session:
        tenant = await _tenant(ctx, session)
        found = await approved_listing(session, tenant, code, _today(ctx))
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    listing, prop, store = found
    return listing, prop, agency(store, _origin(request))


@router.get("/imoveis/{ref}/placa", response_class=HTMLResponse)
async def placa(request: Request, ref: str, ctx: TenantCtx) -> Response:
    listing, prop, owner = await _printable(request, ctx, ref)
    data = divulgacao.placa(listing, owner)
    if divulgacao.leaks_private_any(data, prop):
        raise HTTPException(status.HTTP_409_CONFLICT, divulgacao.LEAK_MESSAGE)
    return render(request, "panel/placa_a4.html", {"p": data, "qr": qr_svg(data.qr_target)})


@router.get("/imoveis/{ref}/ficha", response_class=HTMLResponse)
async def ficha(request: Request, ref: str, ctx: TenantCtx) -> Response:
    listing, prop, owner = await _printable(request, ctx, ref)
    data = divulgacao.ficha(listing, owner)
    if divulgacao.leaks_private_any(data, prop):
        raise HTTPException(status.HTTP_409_CONFLICT, divulgacao.LEAK_MESSAGE)
    response = render(
        request, "panel/ficha_a4.html",
        {"f": data, "qr": qr_svg(data.qr_target), "gerada": br_date(_today(ctx))},
    )  # fmt: skip
    if data.image:  # a foto do cadastro é `https://` de fora: só ela entra além do próprio site
        response.headers["Content-Security-Policy"] = FICHA_CSP
    return response
