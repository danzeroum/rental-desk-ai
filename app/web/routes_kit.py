"""Tela "Meu Kit Físico" do painel (D131): cota do plano, seleção, sede, trava, avulso e pareamento.

Leitura para toda a equipe; seleção, sede, confirmação, lote avulso e pareamento só para o gestor
(ou a operação em modo suporte). Os arquivos da gráfica (lote em PDF vetorial e romaneio A4) só
para a operação, auditados. Tudo sob RLS da imobiliária da sessão; POSTs com CSRF e mensagens de
volta por códigos fechados.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable
from datetime import date
from typing import Final

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response

from app.core.config import TIMEZONE
from app.domain.expedicao import AVISO_PRAZO, MODALIDADES
from app.domain.expedicao import ROTULOS as ROTULOS_ENVELOPE
from app.domain.kit_pedido import (
    CAMPOS_SEDE,
    LINHA_DO_TEMPO,
    ROTULOS,
    PedidoKitError,
    etapa_na_linha,
)
from app.models import Tenant
from app.web.common import redirect, render, verify_csrf
from app.web.context import OPERATOR_ROLE, ManagerCtx, TenantContext, TenantCtx
from app.workers.comercial import carregar_catalogo
from app.workers.decision_ledger import DecisionLedgerWriter
from app.workers.kit_fisico import MENSAGENS, PainelKit, gerar_arquivo, tela

router = APIRouter(prefix="/painel/kit")

AVISOS: Final = {
    "marcado": "Seleção atualizada.",
    "sede": "Endereço da sede salvo.",
    "confirmado": "Pedido confirmado: a seleção está travada e o lote segue para a gráfica.",
    "avulso": "Lote avulso pedido: ele segue para a gráfica depois da confirmação do pagamento.",
    "pareado": "Adesivo vinculado ao imóvel.",
}
ARQUIVOS: Final = frozenset({"lote", "romaneio"})


def _operacao(ctx: TenantContext) -> bool:
    return ctx.panel.is_operator and ctx.panel.role == OPERATOR_ROLE


def _hoje(ctx: TenantContext) -> date:
    return ctx.now().astimezone(TIMEZONE).date()


def _ledger(request: Request) -> DecisionLedgerWriter | None:
    state = request.app.state
    return DecisionLedgerWriter(state.sessions) if state.settings.decision_ledger_enabled else None


def _painel(request: Request, ctx: TenantContext) -> PainelKit:
    return PainelKit(
        sessions=request.app.state.sessions, tenant_id=ctx.tenant_id, user_id=ctx.user_id,
        now=ctx.now(), ledger=_ledger(request),
    )  # fmt: skip


@router.get("", response_class=HTMLResponse)
async def pagina(
    request: Request, ctx: TenantCtx, ok: str | None = None, erro: str | None = None
) -> Response:
    async with ctx.db() as session:
        tenant = await session.get(Tenant, ctx.tenant_id)
        if tenant is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND)
        dados = await tela(session, tenant, carregar_catalogo())
    politica = carregar_catalogo().kit_fisico_politica
    return render(
        request, "panel/kit.html",
        {
            "t": dados, "rotulos": ROTULOS, "linha": LINHA_DO_TEMPO, "etapa": etapa_na_linha,
            "envelope": ROTULOS_ENVELOPE, "modalidades": MODALIDADES, "aviso_prazo": AVISO_PRAZO,
            "campos_sede": CAMPOS_SEDE, "gestor": ctx.is_manager, "operacao": _operacao(ctx),
            "lotes_avulsos": politica.lotes_avulsos, "sem_plano": MENSAGENS["sem_plano"],
            "notice": AVISOS.get(ok or ""), "error": MENSAGENS.get(erro or ""),
        },
    )  # fmt: skip


async def _ato(acao: Awaitable[object], ok: str) -> Response:
    try:
        await acao
    except PedidoKitError as exc:
        return redirect(f"/painel/kit?erro={exc.codigo}")
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND) from exc
    return redirect(f"/painel/kit?ok={ok}")


@router.post("/{pedido_id}/marcar")
async def marcar(request: Request, pedido_id: uuid.UUID, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    incluir = str(form.get("acao", "")) == "incluir"
    ref = str(form.get("ref", ""))[:40]
    return await _ato(_painel(request, ctx).marcar(pedido_id, ref, incluir=incluir), "marcado")


@router.post("/{pedido_id}/sede")
async def sede(request: Request, pedido_id: uuid.UUID, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    dados = {k: str(form.get(k, ""))[:200] for k in (*CAMPOS_SEDE, "complemento")}
    return await _ato(_painel(request, ctx).salvar_sede(pedido_id, dados), "sede")


@router.post("/{pedido_id}/confirmar")
async def confirmar(request: Request, pedido_id: uuid.UUID, ctx: ManagerCtx) -> Response:
    await verify_csrf(request)
    return await _ato(_painel(request, ctx).confirmar(pedido_id), "confirmado")


@router.post("/avulso")
async def avulso(request: Request, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    try:
        quantidade = int(str(form.get("quantidade", "0")))
    except ValueError:
        quantidade = 0
    painel = _painel(request, ctx)
    return await _ato(painel.pedir_avulso(quantidade, carregar_catalogo()), "avulso")


@router.post("/parear")
async def parear(request: Request, ctx: ManagerCtx) -> Response:
    form = await verify_csrf(request)
    codigo, ref = str(form.get("codigo", ""))[:12], str(form.get("ref", ""))[:40]
    return await _ato(_painel(request, ctx).parear(codigo, ref), "pareado")


@router.get("/{pedido_id}/arquivo/{tipo}")
async def arquivo(request: Request, pedido_id: uuid.UUID, tipo: str, ctx: TenantCtx) -> Response:
    """Lote em PDF vetorial ou romaneio A4: só a operação (vai para a gráfica), auditado."""
    if not _operacao(ctx):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Só a operação gera os arquivos da gráfica.")
    if tipo not in ARQUIVOS:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    origin = str(request.app.state.settings.public_base_url).rstrip("/")
    try:
        feito = await gerar_arquivo(
            request.app.state.sessions, tenant_id=ctx.tenant_id, user_id=ctx.user_id,
            pedido_id=pedido_id, tipo=tipo, origin=origin, now=ctx.now(), today=_hoje(ctx),
            ledger=_ledger(request),
        )  # fmt: skip
    except PedidoKitError as exc:
        return redirect(f"/painel/kit?erro={exc.codigo}")
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND) from exc
    return Response(
        feito.conteudo, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{feito.nome}"',
                 "Cache-Control": "no-store"},
    )  # fmt: skip
