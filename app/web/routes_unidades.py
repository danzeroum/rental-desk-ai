"""Painel "Unidades e parceiros" (D135): QR `unidade_quarto` e curadoria de parceiros locais.

Leitura para toda a equipe; criar, editar e desligar só o gestor (ou a operação em suporte). Tudo
sob RLS da imobiliária da sessão; POSTs com CSRF e mensagens de volta por códigos fechados. Wi-Fi,
check-out, regras e recepção mudam na hora, **sem reimprimir o QR** (o token não muda). Senha de
fechadura, porta, portão, cadeado ou cofre é recusada antes de gravar (`uq.CamposPublicos`).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.exc import IntegrityError

from app.core.config import TIMEZONE
from app.core.security import qr_svg
from app.domain import curadoria
from app.domain import dmn07_frescor as dmn07
from app.domain import resumo_quarto as resumo_dominio
from app.domain import unidade_quarto as uq
from app.domain.report import week_before
from app.models import Tenant
from app.web.common import redirect, render, verify_csrf
from app.web.context import ManagerCtx, TenantContext, TenantCtx
from app.workers import resumo_quarto
from app.workers import unidade_quarto as wu
from app.workers.calendars import FeedError, describe

router = APIRouter(prefix="/painel/unidades")
Form = dict[str, Any]

AVISOS: Final = {
    "criada": "Unidade criada. Imprima o QR e preencha o Wi-Fi e as regras.",
    "salva": "Unidade atualizada. O QR impresso continua valendo.",
    "parceiro": "Parceiro salvo.",
}
ERROS: Final = {
    **uq.ERROS,
    "nome_invalido": "Dê um nome interno de 2 a 60 caracteres (ex.: Suíte 3).",
    "ref_invalida": "Código do imóvel inválido.",
    "ref_em_uso": "Já existe uma unidade ativa para esse código de imóvel.",
    "faixa_invertida": "A faixa de preço mínima não pode passar da máxima.",
    "whatsapp_invalido": "WhatsApp do parceiro: DDD + número (10 a 13 dígitos).",
    "parceiro_invalido": "Confira o nome (2 a 80 caracteres), a faixa e as tags do parceiro.",
    "parceiros_demais": f"Limite de {curadoria.MAX_PARCEIROS} parceiros por hospedagem.",
    "nome_em_uso": "Já existe um parceiro ativo com esse nome.",
    "modo_sem_linha": "O modo “linha do turismo” ainda não está ligado nesta instalação.",
    "ical_invalido": "Link iCal: cole o endereço completo do calendário (começa com https://).",
}


def _url_publica(request: Request, slug: str, token: str) -> str:
    base = request.app.state.settings.public_base_url.rstrip("/")
    return f"{base}/a/{slug}/{token}"


@router.get("", response_class=HTMLResponse)
async def pagina(
    request: Request, ctx: TenantCtx, ok: str | None = None, erro: str | None = None
) -> Response:
    keyring = request.app.state.keyring
    async with ctx.db() as session:
        tenant = await session.get(Tenant, ctx.tenant_id)
        if tenant is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND)
        unidades = await wu.listar_unidades(session, keyring, ctx.tenant_id)
        parceiros = await wu.listar_parceiros(session, ctx.tenant_id)
        semana = week_before(ctx.now().astimezone(TIMEZONE).date())
        quarto = await resumo_quarto.contagem(session, semana)
    return render(
        request, "panel/unidades.html",
        {
            "unidades": unidades, "parceiros": parceiros, "slug": tenant.slug,
            "url": lambda token: _url_publica(request, tenant.slug, token),
            "tags": curadoria.TAG_ROTULO, "gestor": ctx.is_manager, "agora": ctx.now(),
            "modos": _modos(request),
            "semana": f"{semana[0]:%d/%m} a {semana[1] - timedelta(days=1):%d/%m}",
            "resumo": resumo_dominio.linhas(quarto) if quarto is not None else None,
            "fresco": lambda p: dmn07.fresco(p.last_freshness_at, ctx.now()),
            "max_regras": uq.MAX_REGRAS,
            "notice": AVISOS.get(ok or ""), "error": ERROS.get(erro or ""),
        },
    )  # fmt: skip


async def _ato(acao: Awaitable[object], ok: str) -> Response:
    try:
        await acao
    except wu.UnidadeError as exc:
        return redirect(f"/painel/unidades?erro={exc.codigo}")
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND) from exc
    return redirect(f"/painel/unidades?ok={ok}")


async def _criar(ctx: TenantContext, form: Form) -> None:
    try:
        async with ctx.db() as session:
            await wu.criar_unidade(
                session, ctx.tenant_id, str(form.get("nome", ""))[:80],
                str(form.get("ref", ""))[:40] or None,
            )  # fmt: skip
    except IntegrityError as exc:
        raise wu.UnidadeError("ref_em_uso") from exc


@router.post("")
async def criar(request: Request, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    return await _ato(_criar(ctx, form), "criada")


def _dados_unidade(form: Form) -> dict[str, Any]:
    regras = [str(r)[: uq.MAX_REGRA + 1] for r in str(form.get("regras", "")).splitlines()]
    return {
        "wifi_ssid": str(form.get("wifi_ssid", ""))[:40],
        "wifi_senha": str(form.get("wifi_senha", ""))[:80],
        "checkout": str(form.get("checkout", ""))[:8],
        "regras": regras[: uq.MAX_REGRAS + 1],
        "telefone_recepcao": str(form.get("telefone_recepcao", ""))[:24],
    }


async def _salvar(request: Request, ctx: TenantContext, unidade_id: uuid.UUID, form: Form) -> None:
    campos = wu.validar_campos(_dados_unidade(form))
    async with ctx.db() as session:
        await wu.atualizar_unidade(
            session, request.app.state.keyring, ctx.tenant_id, unidade_id, campos,
            ativo=form.get("ativo") == "1",
        )  # fmt: skip


@router.post("/{unidade_id:uuid}")
async def salvar(request: Request, unidade_id: uuid.UUID, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    return await _ato(_salvar(request, ctx, unidade_id, form), "salva")


@router.get("/{unidade_id:uuid}/qr", response_class=HTMLResponse)
async def qr(request: Request, unidade_id: uuid.UUID, ctx: TenantCtx) -> Response:
    """Folha para imprimir o QR da unidade (sem marca do Assistente Certo, D133)."""
    keyring = request.app.state.keyring
    async with ctx.db() as session:
        tenant = await session.get(Tenant, ctx.tenant_id)
        unidades = await wu.listar_unidades(session, keyring, ctx.tenant_id)
    alvo = next((u for u in unidades if u.id == unidade_id), None)
    if tenant is None or alvo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    url = _url_publica(request, tenant.slug, alvo.token)
    return render(
        request, "panel/unidade_qr.html",
        {"hospedagem": tenant.name, "unidade": alvo, "qr": qr_svg(url)},
    )  # fmt: skip


def _centavos(form: Form, campo: str) -> int:
    """Reais digitados ("1.250,50" ou "1250.50") → centavos int; inválido → -1 (recusado)."""
    bruto = str(form.get(campo, "")).strip() or "0"
    if "," in bruto:
        bruto = bruto.replace(".", "").replace(",", ".")
    try:
        return int((Decimal(bruto) * 100).to_integral_value())
    except InvalidOperation:
        return -1


def _inteiro(form: Form, campo: str, padrao: int) -> int:
    bruto = str(form.get(campo, "")).strip()
    return int(bruto) if bruto.isdigit() else padrao


def _linha_turismo(request: Request) -> str:
    return str(request.app.state.settings.atribuicao_turismo_whatsapp)


def _modos(request: Request) -> dict[curadoria.ModoPassagem, str]:
    """`painel_takeover` só aparece quando a linha do turismo está configurada (D136)."""
    return {
        modo: rotulo for modo, rotulo in curadoria.MODO_ROTULO.items()
        if modo is curadoria.ModoPassagem.WHATSAPP_EXTERNO or _linha_turismo(request)
    }  # fmt: skip


def _ical(form: Form) -> wu.IcalParceiro | None:
    if form.get("ical_remover") == "1":
        return wu.IcalParceiro(remover=True)
    url = str(form.get("ical_url", "")).strip()[:500]
    if not url:
        return None
    try:
        _, dica = describe(url)
    except FeedError as exc:
        raise wu.UnidadeError("ical_invalido") from exc
    return wu.IcalParceiro(url=url, dica=dica)


def _dados_parceiro(form: Form) -> dict[str, Any]:
    return {
        "nome": str(form.get("nome", ""))[:100],
        "descricao": str(form.get("descricao", ""))[:240],
        "condicao": str(form.get("condicao", ""))[:160],
        "tags": [t.value for t in curadoria.Tag if form.get(f"tag_{t.value}") == "1"],
        "faixa_min_cents": _centavos(form, "faixa_min"),
        "faixa_max_cents": _centavos(form, "faixa_max"),
        "whatsapp": str(form.get("whatsapp", ""))[:24],
        "ordem": _inteiro(form, "ordem", 0),
        "sla_miss_threshold": _inteiro(form, "sla", curadoria.SLA_PADRAO),
        "handoff_mode": str(form.get("handoff_mode", "")).strip()
        or curadoria.ModoPassagem.WHATSAPP_EXTERNO.value,
    }


async def _parceiro(
    request: Request, ctx: TenantContext, vinculo_id: uuid.UUID | None, form: Form
) -> None:
    dados = wu.validar_parceiro(_dados_parceiro(form))
    if dados.handoff_mode not in _modos(request):
        raise wu.UnidadeError("modo_sem_linha")
    ical = _ical(form)
    try:
        async with ctx.db() as session:
            await wu.salvar_parceiro(
                session, ctx.tenant_id, dados, vinculo_id,
                active=vinculo_id is None or form.get("active") == "1",
                retomar=form.get("retomar") == "1", keyring=request.app.state.keyring,
                ical=ical,
            )  # fmt: skip
    except IntegrityError as exc:
        raise wu.UnidadeError("nome_em_uso") from exc


@router.post("/parceiros")
async def novo_parceiro(request: Request, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    return await _ato(_parceiro(request, ctx, None, form), "parceiro")


@router.post("/parceiros/{vinculo_id:uuid}")
async def editar_parceiro(request: Request, vinculo_id: uuid.UUID, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    return await _ato(_parceiro(request, ctx, vinculo_id, form), "parceiro")
