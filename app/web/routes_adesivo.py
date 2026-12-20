"""Página pública do adesivo do Kit Físico: `GET /a/{slug}/{código}` (D131).

Adesivo pareado → redirect para a Tela-Ponte do imóvel (`/i/{slug}/{ref}?src=placa`), que aplica
o DMN-04 completo (ativo, retirado com similares ou 404). Adesivo sem par → página mínima com o
WhatsApp do atendimento (fallback). Código malformado ou não emitido pela imobiliária, slug
inexistente ou imobiliária fora de serviço → o mesmo 404 da Tela-Ponte. Mesmo limite por IP e
mesmos cabeçalhos públicos.
"""

from __future__ import annotations

import re
from typing import Final

from fastapi import APIRouter, Request, status
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.rls import tenant_session
from app.domain import sharing
from app.domain.lifecycle import OUT_OF_SERVICE
from app.models import Tenant
from app.web.common import templates
from app.web.routes_share import PUBLIC_HEADERS, _not_found, _rate_limited
from app.workers.kit_fisico import adesivo_publico
from app.workers.sharing import Storefront, storefront, tenant_by_slug

router = APIRouter()
CODIGO: Final = re.compile(r"^[A-Z0-9]{6}-\d{3}$")


async def _localizar(
    sessions: async_sessionmaker[AsyncSession], slug: str, codigo: str
) -> tuple[Storefront, str | None]:
    """Vitrine da imobiliária e REF pareada (ou `None`); `LookupError` → o 404 público."""
    if not CODIGO.fullmatch(codigo) or len(slug) > 60:  # noqa: PLR2004 - coluna `tenant.slug`
        raise LookupError(codigo)
    tenant_id = await tenant_by_slug(sessions, slug)
    if tenant_id is None:
        raise LookupError(slug)
    async with tenant_session(sessions, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        if tenant is None or tenant.status in OUT_OF_SERVICE:
            raise LookupError(slug)
        ref = await adesivo_publico(session, codigo)
        return await storefront(session, tenant), ref


@router.get("/a/{slug}/{codigo}")
async def adesivo(request: Request, slug: str, codigo: str) -> Response:
    if (limited := await _rate_limited(request)) is not None:
        return limited
    codigo = codigo.strip().upper()
    try:
        store, ref = await _localizar(request.app.state.sessions, slug, codigo)
    except LookupError:
        return _not_found()
    if ref is not None:
        destino = f"/i/{store.slug}/{ref}?src={sharing.Source.PLACA.value}"
        return RedirectResponse(destino, status.HTTP_303_SEE_OTHER, headers=PUBLIC_HEADERS)
    whatsapp = sharing.whatsapp_url(store.whatsapp, codigo) if store.whatsapp else None
    response = templates.TemplateResponse(
        request, "public/adesivo.html",
        {"store": store, "codigo": codigo, "whatsapp": whatsapp, "notice": sharing.SUBJECT_NOTICE},
    )  # fmt: skip
    response.headers.update(PUBLIC_HEADERS)
    return response
