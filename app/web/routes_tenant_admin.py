"""Área do operador: cadastro e gestão das imobiliárias (D084).

Criar com convite ao gestor, reenviar ou trocar o convite, suspender e reativar com motivo
obrigatório e editar nome e modalidades. Exclusão definitiva fica fora (guarda legal da trilha e
dos backups). Tudo com o papel da aplicação; quem decide o que o banco aceita é o RLS.
"""

from __future__ import annotations

import uuid
from typing import Any, Final

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from app.adapters.whatsapp import Channel, GatewayError, WhatsAppGateway
from app.domain.modality import LABELS, ORDER, normalize
from app.domain.tenant_admin import NumberForm, clean_number
from app.web.common import local_time, redirect, render, verify_csrf
from app.web.routes_operator import STATUS_NAMES, Operator
from app.workers import tenant_admin
from app.workers.tenant_admin import AdminError, InviteResult

router = APIRouter(prefix="/operador/imobiliarias")
NOTICES: Final = {
    "dados": "Dados salvos.",
    "suspensa": "Imobiliária suspensa: o assistente parou de responder e o painel dela ficou "
    "só para consulta.",
    "reativada": "Imobiliária reativada.",
    "arquivada": "Imobiliária arquivada: saiu da lista de ativas e segue sem atender. "
    "Nada foi apagado.",
    "desarquivada": "Imobiliária desarquivada: voltou como suspensa. Reative quando quiser.",
    "numero": "Número desconectado. Para ligar outro, use “Vincular número” abaixo (ou Canais, "
    "pelo gestor).",
    "teste": "Marcação do número salva.",
    tenant_admin.LINKED: "Número vinculado. As mensagens que chegarem a ele já vão para esta "
    "imobiliária.",
    tenant_admin.MIGRATED: "Número trocado. O anterior deixou de receber mensagens por aqui; "
    "catálogo, equipe, conversas e agenda continuam.",
    tenant_admin.RENEWED: "Credencial do número atualizada.",
}


def _modalities(selected: list[str] | None = None) -> list[tuple[str, str, bool]]:
    chosen = set(normalize(selected or ()))
    return [(m.value, LABELS[m], m in chosen) for m in ORDER]


def _invite_notice(result: InviteResult, email: str) -> str:
    if result.email_known:
        return f"{email} já tinha conta: recebeu o aviso de acesso por e-mail."
    replaced = " O convite anterior, ainda não usado, foi cancelado." if result.replaced else ""
    return (
        f"Convite enviado para {email} (vale 72 horas). Se o e-mail não chegar, envie o link "
        f"abaixo por outro meio; ele não aparece de novo.{replaced}"
    )


@router.get("/nova", response_class=HTMLResponse)
async def new_form(request: Request, operator: Operator) -> Response:
    return render(request, "operator/tenant_new.html", {"modalities": _modalities()})


@router.post("", response_class=HTMLResponse)
async def create(request: Request, operator: Operator) -> Response:
    form = await verify_csrf(request)
    chosen = [str(v) for v in (await request.form()).getlist("modalities")]
    values = {k: str(form.get(k, "")) for k in ("name", "gestor_name", "gestor_email")}
    try:
        created = await tenant_admin.create(
            request.app.state.sessions, request.app.state.auth, operator.user_uuid,
            name=values["name"], gestor_email=values["gestor_email"],
            gestor_name=values["gestor_name"], modalities=chosen,
        )  # fmt: skip
    except AdminError as exc:
        return render(
            request, "operator/tenant_new.html",
            {"error": f"Não criei: {exc}.", "form": values, "modalities": _modalities(chosen)},
            status_code=400,
        )  # fmt: skip
    notice = f"Imobiliária criada. {_invite_notice(created.invite, values['gestor_email'])}"
    return await _detail_page(
        request, operator, created.tenant_id, notice=notice, invite_link=created.invite.link
    )


async def _detail_page(
    request: Request, operator: Operator, tenant_id: uuid.UUID, *, status_code: int = 200,
    **extra: Any,
) -> Response:  # fmt: skip
    try:
        info = await tenant_admin.detail(request.app.state.sessions, operator.user_uuid, tenant_id)
    except AdminError:
        return render(request, "error.html", {"heading": "Imobiliária não encontrada",
                                              "message": ""}, status_code=404)  # fmt: skip
    tenant = info.tenant
    extra.setdefault(
        "number",
        await tenant_admin.number(request.app.state.sessions, operator.user_uuid, tenant_id),
    )
    return render(
        request, "operator/tenant_detail.html",
        {"t": tenant, "gestores": info.gestores, "status_name": STATUS_NAMES.get(tenant.status),
         "suspended_at": local_time(tenant.suspended_at) if tenant.suspended_at else None,
         "archived_at": local_time(tenant.archived_at) if tenant.archived_at else None,
         "before": STATUS_NAMES.get(tenant.status_before_suspension or ""),
         "modalities": _modalities(list(tenant.modalities or [])), **extra},
        status_code=status_code,
    )  # fmt: skip


@router.get("/{tenant_id}", response_class=HTMLResponse)
async def detail(
    request: Request, operator: Operator, tenant_id: uuid.UUID, ok: str = ""
) -> Response:
    return await _detail_page(request, operator, tenant_id, notice=NOTICES.get(ok))


async def _act(
    request: Request, operator: Operator, tenant_id: uuid.UUID, action: Any, ok: str
) -> Response:
    """Executa a ação; o aviso é `ok` ou a chave que a ação devolver."""
    try:
        result = await action()
    except AdminError as exc:
        return await _detail_page(
            request, operator, tenant_id, status_code=400, error=f"Não fiz: {exc}."
        )
    return redirect(f"/operador/imobiliarias/{tenant_id}?ok={result or ok}")


@router.post("/{tenant_id}/dados")
async def save_basic(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    form = await verify_csrf(request)
    chosen = [str(v) for v in (await request.form()).getlist("modalities")]

    async def action() -> None:
        await tenant_admin.update_basic(
            request.app.state.sessions, operator.user_uuid, tenant_id,
            name=str(form.get("name", "")), modalities=chosen,
        )  # fmt: skip

    return await _act(request, operator, tenant_id, action, "dados")


@router.post("/{tenant_id}/gestor", response_class=HTMLResponse)
async def invite(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    form = await verify_csrf(request)
    email = str(form.get("email", "")).strip()
    try:
        result = await tenant_admin.invite_gestor(
            request.app.state.sessions, request.app.state.auth, operator.user_uuid, tenant_id,
            email=email, name=str(form.get("name", "")),
        )  # fmt: skip
    except AdminError as exc:
        return await _detail_page(
            request, operator, tenant_id, status_code=400, error=f"Não convidei: {exc}."
        )
    return await _detail_page(
        request, operator, tenant_id, notice=_invite_notice(result, email.lower()),
        invite_link=result.link,
    )  # fmt: skip


@router.post("/{tenant_id}/suspender")
async def suspend(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    form = await verify_csrf(request)

    async def action() -> None:
        await tenant_admin.suspend(
            request.app.state.sessions, operator.user_uuid, tenant_id,
            reason=str(form.get("motivo", "")), now=request.app.state.auth.clock(),
        )  # fmt: skip

    return await _act(request, operator, tenant_id, action, "suspensa")


@router.post("/{tenant_id}/reativar")
async def reactivate(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    form = await verify_csrf(request)

    async def action() -> None:
        await tenant_admin.reactivate(
            request.app.state.sessions,
            operator.user_uuid,
            tenant_id,
            reason=str(form.get("motivo", "")),
        )

    return await _act(request, operator, tenant_id, action, "reativada")


@router.post("/{tenant_id}/arquivar")
async def archive(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    form = await verify_csrf(request)

    async def action() -> None:
        await tenant_admin.archive(
            request.app.state.sessions, operator.user_uuid, tenant_id,
            reason=str(form.get("motivo", "")), now=request.app.state.auth.clock(),
        )  # fmt: skip

    return await _act(request, operator, tenant_id, action, "arquivada")


@router.post("/{tenant_id}/desarquivar")
async def unarchive(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    form = await verify_csrf(request)

    async def action() -> None:
        await tenant_admin.unarchive(
            request.app.state.sessions, operator.user_uuid, tenant_id,
            reason=str(form.get("motivo", "")),
        )  # fmt: skip

    return await _act(request, operator, tenant_id, action, "desarquivada")


@router.post("/{tenant_id}/numero/teste")
async def flag_test_number(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    """D087: marca o número conectado como chip de teste do operador (ou desmarca)."""
    form = await verify_csrf(request)

    async def action() -> None:
        await tenant_admin.mark_test_number(
            request.app.state.sessions, operator.user_uuid, tenant_id,
            test=form.get("teste") == "on",
        )  # fmt: skip

    return await _act(request, operator, tenant_id, action, "teste")


async def _checked_quality(gateway: WhatsAppGateway, number: NumberForm) -> str:
    """Testa o ID e o token na Meta antes de gravar (mesma conferência da tela Canais)."""
    try:
        return await gateway.phone_quality(
            Channel(phone_number_id=number.phone_number_id, access_token=number.access_token)
        )
    except GatewayError as exc:
        detail = exc.status or "de rede"
        raise AdminError(
            f"a Meta recusou a conexão (erro {detail}); confira o ID do número e o token"
        ) from None


@router.post("/{tenant_id}/numero/vincular")
async def link_number(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    """D090: vincula o chip de teste (ou o número oficial) sem passar pela tela do gestor; com
    número já ligado, troca (migra) ou renova a credencial."""
    form = await verify_csrf(request)

    async def action() -> str:
        number = clean_number(
            phone_number_id=str(form.get("phone_number_id", "")),
            display_phone=str(form.get("display_phone", "")),
            waba_id=str(form.get("waba_id", "")),
            access_token=str(form.get("access_token", "")),
            test=form.get("teste") == "on",
        )
        quality = await _checked_quality(request.app.state.gateway, number)
        return await tenant_admin.link_number(
            request.app.state.sessions, request.app.state.keyring, operator.user_uuid, tenant_id,
            number, quality=quality,
        )  # fmt: skip

    return await _act(request, operator, tenant_id, action, tenant_admin.LINKED)


@router.post("/{tenant_id}/numero/desconectar")
async def disconnect_number(request: Request, operator: Operator, tenant_id: uuid.UUID) -> Response:
    """D087: fim do período de teste ou troca pelo número oficial (com a opção de suspender)."""
    form = await verify_csrf(request)

    async def action() -> None:
        await tenant_admin.disconnect_number(
            request.app.state.sessions, operator.user_uuid, tenant_id,
            reason=str(form.get("motivo", "")), suspend_after=form.get("suspender") == "on",
            now=request.app.state.auth.clock(),
        )  # fmt: skip

    return await _act(request, operator, tenant_id, action, "numero")
