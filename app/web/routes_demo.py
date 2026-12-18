"""Test-drive por link (D106): o visitante conversa com o assistente de uma imobiliária real.

Sem login de painel: o acesso é por link com token (`/demo/entrar/<token>`), criado e revogado
pelo operador em `/operador/demo`. O token vira um cookie de visita (`rd_demo`, até o link
vencer) e sai do endereço. Toda requisição confere o link no banco: revogar, vencer ou a
imobiliária sair de serviço (suspensa ou arquivada) fecha a conversa na hora.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, Response
from markupsafe import Markup, escape

from app.domain import demo_summary as ds
from app.domain import test_drive as td
from app.domain.chat_format import Kind, Piece, split_message
from app.web.auth import PanelSession
from app.web.common import local_time, redirect, render, templates, verify_csrf
from app.web.routes_operator import Operator
from app.workers.test_drive import SummaryView, TestDriveError, TestDriveService, Visit

router = APIRouter()
DEMO_COOKIE: Final = "rd_demo"
NOINDEX: Final = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"}


def whatsapp_text(text: str) -> Markup:
    """Texto da conversa como HTML seguro (D107): cada trecho de `split_message` é escapado;
    só os marcadores viram tags (negrito, itálico e link https que abre em outra aba)."""
    return Markup("").join(_piece_html(piece) for piece in split_message(text))


_PIECE_HTML: Final = {
    Kind.LINK: Markup('<a href="{0}" target="_blank" rel="noopener noreferrer">{0}</a>'),
    Kind.BOLD: Markup("<strong>{0}</strong>"),
    Kind.ITALIC: Markup("<em>{0}</em>"),
}


def _piece_html(piece: Piece) -> Markup:
    template = _PIECE_HTML.get(piece.kind)
    return template.format(piece.text) if template is not None else escape(piece.text)


templates.env.filters["whatsapp"] = whatsapp_text


def service(request: Request) -> TestDriveService:
    found: TestDriveService = request.app.state.test_drive
    return found


async def current_visit(request: Request) -> Visit:
    visit = await service(request).visit(request.cookies.get(DEMO_COOKIE))
    if visit is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "link vencido ou revogado")
    return visit


VisitDep = Annotated[Visit, Depends(current_visit)]


def _page(request: Request, name: str, context: dict[str, object], code: int = 200) -> Response:
    response = render(request, name, context, code)
    response.headers.update(NOINDEX)
    return response


@router.get("/demo/entrar/{token}")
async def enter(request: Request, token: str) -> Response:
    cookie = await service(request).open_link(token)
    visit = await service(request).visit(cookie) if cookie else None
    if cookie is None or visit is None:
        return _page(request, "demo/invalid.html", {}, status.HTTP_403_FORBIDDEN)
    left = int((visit.expires_at - datetime.now(UTC)).total_seconds())
    response = redirect("/demo")
    response.set_cookie(
        DEMO_COOKIE, cookie, httponly=True, secure=True, samesite="lax", path="/demo",
        max_age=max(left, 60),
    )  # fmt: skip
    response.headers.update(NOINDEX)
    return response


async def _context(
    request: Request, visit: Visit, error: str | None = None, *, oob: bool = True
) -> dict[str, object]:
    """`oob`: o fragmento leva junto o painel da Apresentação (troca fora da conversa)."""
    view = await service(request).view(visit)
    return {
        "visit": visit, "view": view, "error": error, "oob": oob,
        "handoff_notice": td.HANDOFF_NOTICE, "suggestions": td.SUGGESTIONS,
    }  # fmt: skip


@router.get("/demo", response_class=HTMLResponse)
async def conversation(request: Request) -> Response:
    visit = await service(request).visit(request.cookies.get(DEMO_COOKIE))
    if visit is None:
        return _page(request, "demo/invalid.html", {}, status.HTTP_403_FORBIDDEN)
    return _page(request, "demo/chat.html", await _context(request, visit, oob=False))


@router.get("/demo/conversa", response_class=HTMLResponse)
async def fragment(request: Request, visit: VisitDep) -> Response:
    """Fragmento atualizado pelo HTMX enquanto a página está aberta."""
    return _page(request, "demo/_conversa.html", await _context(request, visit))


@router.post("/demo/enviar")
async def send(request: Request, visit: VisitDep) -> Response:
    form = await verify_csrf(request)
    error = None
    try:
        await service(request).say(visit, str(form.get("text", "")))
    except TestDriveError as exc:
        error = str(exc)
    if not request.headers.get("hx-request"):
        return redirect("/demo")
    fresh = await service(request).visit(request.cookies.get(DEMO_COOKIE)) or visit
    return _page(request, "demo/_conversa.html", await _context(request, fresh, error))


@router.post("/demo/recomecar")
async def restart(request: Request, visit: VisitDep) -> Response:
    await verify_csrf(request)
    await service(request).restart(visit, request.cookies.get(DEMO_COOKIE) or "")
    return redirect("/demo")


# --- Operador: criar e revogar links ---------------------------------------------------


async def _links_page(
    request: Request, operator: PanelSession, extra: dict[str, object] | None = None,
    code: int = 200,
) -> Response:  # fmt: skip
    svc = service(request)
    context = {
        "links": await svc.links(operator.user_uuid),
        "tenants": await svc.tenants(operator.user_uuid),
        "validities": td.VALIDITIES,
        "default_validity": td.DEFAULT_VALIDITY,
        "modes": td.MODE_LABELS,
        "limits": (td.MIN_MESSAGES, td.DEFAULT_MESSAGES, td.MAX_MESSAGES),
        "fmt": local_time,
        **(extra or {}),
    }
    return render(request, "operator/demo_links.html", context, code)


@router.get("/operador/demo", response_class=HTMLResponse)
async def links_page(request: Request, operator: Operator) -> Response:
    return await _links_page(request, operator)


@router.post("/operador/demo")
async def create_link(request: Request, operator: Operator) -> Response:
    form = await verify_csrf(request)
    try:
        settings = td.parse_settings(
            str(form.get("label", "")), str(form.get("validity", "")),
            str(form.get("max_messages", "")), str(form.get("mode", "")),
        )  # fmt: skip
    except td.LinkError as exc:
        return await _links_page(request, operator, {"error": str(exc)}, 400)
    try:
        tenant_id = uuid.UUID(str(form.get("tenant_id", "")))
    except ValueError:
        return await _links_page(request, operator, {"error": "Escolha a imobiliária."}, 400)
    try:
        token, link = await service(request).create_link(operator.user_uuid, tenant_id, settings)
    except TestDriveError as exc:
        return await _links_page(request, operator, {"error": str(exc)}, 400)
    base = request.app.state.settings.public_base_url.rstrip("/")
    created: dict[str, object] = {"new_link": f"{base}/demo/entrar/{token}", "label": link.label}
    return await _links_page(request, operator, created)


@router.post("/operador/demo/{link_id}/revogar")
async def revoke_link(request: Request, link_id: uuid.UUID, operator: Operator) -> Response:
    await verify_csrf(request)
    try:
        result = await service(request).revoke(operator.user_uuid, link_id)
    except TestDriveError as exc:
        return await _links_page(request, operator, {"error": str(exc)}, 404)
    notice = (
        f"Link revogado: deixou de abrir. Apagadas as conversas de {result.contacts} "
        f"telefone(s) de visitante."
    )
    return await _links_page(request, operator, {"notice": notice})


# --- Operador: resumo executivo do link (D119) ------------------------------------------


async def _summary(request: Request, link_id: uuid.UUID, operator: PanelSession) -> SummaryView:
    try:
        return await service(request).summary(operator.user_uuid, link_id)
    except TestDriveError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link não encontrado.") from None


@router.get("/operador/demo/{link_id}/resumo", response_class=HTMLResponse)
async def summary_page(request: Request, link_id: uuid.UUID, operator: Operator) -> Response:
    view = await _summary(request, link_id, operator)
    context = {
        "view": view,
        "link_id": link_id,
        "status_label": td.STATUS_LABELS[view.status],
        "modes": td.MODE_LABELS,
        "origins": ds.ORIGIN_LABELS,
        "modality_labels": ds.MODALITY_LABELS,
        "refusal_labels": ds.REFUSAL_LABELS,
        "fmt": local_time,
        "parse": datetime.fromisoformat,
    }
    return render(request, "operator/demo_resumo.html", context)


@router.get("/operador/demo/{link_id}/resumo.json")
async def summary_json(request: Request, link_id: uuid.UUID, operator: Operator) -> Response:
    view = await _summary(request, link_id, operator)
    return JSONResponse(
        view.to_json(),
        headers={
            **NOINDEX,
            "Content-Disposition": f'attachment; filename="resumo-test-drive-{link_id}.json"',
        },
    )
