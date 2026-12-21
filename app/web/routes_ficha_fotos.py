"""Fotos da Ficha Web no painel (D137, PR-C1): **Painel → Divulgar imóveis → Fotos**.

- `GET /painel/imoveis/{ref}/fotos`: qualquer membro vê; só o gestor altera.
- `POST .../fotos` (multipart `foto` + `legenda`), `.../fotos/{id}/legenda`, `.../fotos/{id}/mover`
  (`passo` -1/+1) e `.../fotos/{id}/apagar`: só gestor (`ManagerCtx`), com CSRF.
- `GET .../fotos/arquivo/{hash}.jpg`: a miniatura para o painel, pela sessão + RLS, sem cache
  (funciona com a Ficha Web desligada, para o gestor preparar antes de ligar).

Só imóvel do catálogo aprovado em uso; imobiliária suspensa ou arquivada não altera fotos.
Erros voltam como código fechado (`?erro=`), com a mensagem pronta em `ficha_midia.ERROS`.
"""

from __future__ import annotations

import uuid
from typing import Final

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.adapters.ficha_storage import foto_key
from app.adapters.media_storage import MediaStorageError
from app.api.media_http import image_response, read_capped
from app.core.config import TIMEZONE
from app.core.logging import get_logger
from app.domain import ficha_midia, ficha_web
from app.domain.catalog import PropertyData
from app.domain.lifecycle import OUT_OF_SERVICE
from app.domain.media import MediaRejectedError
from app.domain.sharing import PublicListing, parse_ref
from app.models import Tenant
from app.web.common import redirect, render, verify_csrf
from app.web.context import ManagerCtx, TenantContext, TenantCtx
from app.web.routes_divulgacao import OUT_OF_SERVICE_MESSAGE
from app.workers.divulgacao import approved_listing
from app.workers.ficha_web import FichaFotos, FotoRecusadaError, fotos_do_imovel

router = APIRouter(prefix="/painel/imoveis")
log = get_logger(__name__)

AVISOS: Final = {
    "enviada": "Foto enviada.",
    "legenda": "Legenda salva.",
    "ordem": "Ordem das fotos atualizada.",
    "apagada": "Foto apagada.",
}
MODO_ROTULO: Final = {
    ficha_web.ModoFicha.OFF: (
        "A Ficha Web desta imobiliária ainda está desligada: as fotos ficam guardadas e "
        "aparecem no link curto quando a operação ligar a galeria."
    ),
    ficha_web.ModoFicha.GALERIA: "Ficha Web ligada: as fotos aparecem no link curto do imóvel.",
    ficha_web.ModoFicha.GALERIA_CHAT: (
        "Ficha Web ligada: as fotos aparecem no link curto do imóvel."
    ),
}


async def _imovel(ctx: TenantContext, ref: str) -> tuple[Tenant, PublicListing, PropertyData]:
    code = parse_ref(ref)
    if code is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    async with ctx.db() as session:
        tenant = await session.scalar(select(Tenant).where(Tenant.id == ctx.tenant_id))
        if tenant is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND)
        if tenant.status in OUT_OF_SERVICE:
            raise HTTPException(status.HTTP_403_FORBIDDEN, OUT_OF_SERVICE_MESSAGE)
        today = ctx.now().astimezone(TIMEZONE).date()
        found = await approved_listing(session, tenant, code, today)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    listing, prop, _store = found
    return tenant, listing, prop


def _volta(ref: str, *, ok: str | None = None, erro: str | None = None) -> Response:
    query = f"ok={ok}" if ok else f"erro={erro}"
    return redirect(f"/painel/imoveis/{ref}/fotos?{query}")


def _service(request: Request) -> FichaFotos:
    return FichaFotos(storage=request.app.state.ficha_fotos)


@router.get("/{ref}/fotos", response_class=HTMLResponse)
async def fotos(
    request: Request, ref: str, ctx: TenantCtx, ok: str | None = None, erro: str | None = None
) -> Response:
    tenant, listing, prop = await _imovel(ctx, ref)
    async with ctx.db() as session:
        rows = await fotos_do_imovel(session, ctx.tenant_id, prop.code)
    modo = ficha_web.parse(tenant.ficha_web)
    return render(
        request, "panel/ficha_fotos.html",
        {"l": listing, "fotos": rows, "max_fotos": ficha_midia.MAX_FOTOS,
         "cabe_mais": ficha_midia.cabe_mais(len(rows)), "pode_editar": ctx.is_manager,
         "modo": MODO_ROTULO[modo], "max_legenda": ficha_midia.MAX_LEGENDA,
         "notice": AVISOS.get(ok or ""), "error": ficha_midia.ERROS.get(erro or "")},
    )  # fmt: skip


@router.post("/{ref}/fotos")
async def enviar(request: Request, ref: str, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    _tenant, listing, prop = await _imovel(ctx, ref)
    upload = form.get("foto")
    content = await read_capped(upload) if isinstance(upload, UploadFile) else b""
    if not content:
        return _volta(listing.ref, erro="vazia")
    legenda = str(form.get("legenda", ""))[: ficha_midia.MAX_LEGENDA * 2]
    try:
        async with ctx.db() as session:
            await _service(request).adicionar(
                session, tenant_id=ctx.tenant_id, prop=prop, content=content, legenda=legenda,
                user_id=ctx.user_id,
            )  # fmt: skip
    except FotoRecusadaError as exc:
        return _volta(listing.ref, erro=exc.codigo)
    except MediaRejectedError as exc:
        return _volta(listing.ref, erro=ficha_midia.CODIGO_MEDIA.get(exc.code, "tipo"))
    except MediaStorageError as exc:
        log.warning("ficha_foto_disco", error_type=type(exc).__name__)
        return _volta(listing.ref, erro="disco")
    return _volta(listing.ref, ok="enviada")


@router.post("/{ref}/fotos/{foto_id}/legenda")
async def legendar(request: Request, ref: str, foto_id: uuid.UUID, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    _tenant, listing, prop = await _imovel(ctx, ref)
    legenda = str(form.get("legenda", ""))[: ficha_midia.MAX_LEGENDA * 2]
    try:
        async with ctx.db() as session:
            await _service(request).legendar(
                session, tenant_id=ctx.tenant_id, prop=prop, foto_id=foto_id, legenda=legenda,
                user_id=ctx.user_id,
            )  # fmt: skip
    except FotoRecusadaError as exc:
        return _volta(listing.ref, erro=exc.codigo)
    return _volta(listing.ref, ok="legenda")


@router.post("/{ref}/fotos/{foto_id}/mover")
async def mover(request: Request, ref: str, foto_id: uuid.UUID, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    _tenant, listing, prop = await _imovel(ctx, ref)
    passo = -1 if str(form.get("passo", "")) == "-1" else 1
    async with ctx.db() as session:
        await _service(request).mover(
            session, tenant_id=ctx.tenant_id, code=prop.code, foto_id=foto_id, passo=passo,
            user_id=ctx.user_id,
        )  # fmt: skip
    return _volta(listing.ref, ok="ordem")


@router.post("/{ref}/fotos/{foto_id}/apagar")
async def apagar(request: Request, ref: str, foto_id: uuid.UUID, ctx: ManagerCtx) -> Response:
    await verify_csrf(request)
    _tenant, listing, prop = await _imovel(ctx, ref)
    try:
        async with ctx.db() as session:
            await _service(request).apagar(
                session, tenant_id=ctx.tenant_id, code=prop.code, foto_id=foto_id,
                user_id=ctx.user_id,
            )  # fmt: skip
    except FotoRecusadaError as exc:
        return _volta(listing.ref, erro=exc.codigo)
    except MediaStorageError as exc:  # a linha já saiu; o arquivo órfão não é público
        log.warning("ficha_foto_disco", error_type=type(exc).__name__)
    return _volta(listing.ref, ok="apagada")


@router.get("/{ref}/fotos/arquivo/{nome}")
async def miniatura(request: Request, ref: str, nome: str, ctx: TenantCtx) -> Response:
    parsed = ficha_midia.nome_valido(nome)
    code = parse_ref(ref)
    if parsed is None or code is None or parsed[1] != "jpg":
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    hash_, ext = parsed
    async with ctx.db() as session:
        rows = await fotos_do_imovel(session, ctx.tenant_id, code)
    if not any(r.jpg_hash == hash_ for r in rows):
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    try:
        content = await request.app.state.ficha_fotos.load(
            ctx.tenant_id, foto_key(ctx.tenant_id, hash_, ext)
        )
    except MediaStorageError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND) from exc
    return image_response(content, ficha_midia.MIME[ext])
