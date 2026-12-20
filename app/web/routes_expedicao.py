"""Fila "Expedição Correios" do painel (D130/D131).

Qualquer pessoa da equipe acompanha o envelope do Kit Físico; só a operação (papel `operador`,
em modo suporte, auditado) muda o estado: lote pronto, postado (código de rastreio no padrão
dos Correios + modalidade), entregue e as exceções. Prazo dos Correios nunca aparece como
promessa: o painel mostra estado e rastreio, com o aviso de que frete e prazo dependem do CEP.
"""

from __future__ import annotations

import uuid
from typing import Final

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response

from app.domain.expedicao import (
    AVISO_PRAZO,
    MODALIDADES,
    ROTULOS,
    TRANSICOES,
    StatusExpedicao,
    TransicaoInvalidaError,
)
from app.web.common import redirect, render, verify_csrf
from app.web.context import OPERATOR_ROLE, TenantContext, TenantCtx
from app.workers import expedicao
from app.workers.decision_ledger import DecisionLedgerWriter
from app.workers.kit_fisico import sincronizar_kit

router = APIRouter(prefix="/painel/expedicao")

AVISOS: Final = {"atualizada": "Expedição atualizada."}
ERROS: Final = {
    "transicao": "Essa mudança de etapa não é permitida para este envelope.",
    "rastreio": "Confira o código de rastreio (padrão dos Correios, ex.: duas letras, nove "
    "números e BR) e a modalidade de envio.",
    "operacao": "Só a operação do Assistente Certo, em modo suporte, muda a expedição.",
}


def _operacao(ctx: TenantContext) -> bool:
    return ctx.panel.is_operator and ctx.panel.role == OPERATOR_ROLE


@router.get("", response_class=HTMLResponse)
async def fila(
    request: Request, ctx: TenantCtx, todos: str | None = None, ok: str | None = None,
    erro: str | None = None,
) -> Response:  # fmt: skip
    async with ctx.db() as session:
        linhas = await expedicao.listar(session, abertos=not todos)
    return render(
        request, "panel/expedicao.html",
        {
            "linhas": linhas, "todos": bool(todos), "rotulos": ROTULOS,
            "transicoes": TRANSICOES, "modalidades": MODALIDADES, "aviso_prazo": AVISO_PRAZO,
            "operacao": _operacao(ctx), "notice": AVISOS.get(ok or ""),
            "error": ERROS.get(erro or ""),
        },
    )  # fmt: skip


@router.post("/{expedicao_id}")
async def mudar(request: Request, expedicao_id: uuid.UUID, ctx: TenantCtx) -> Response:
    form = await verify_csrf(request)
    if not _operacao(ctx):
        return redirect("/painel/expedicao?erro=operacao")
    novo = str(form.get("status", ""))[:30]
    state = request.app.state
    ledger = (
        DecisionLedgerWriter(state.sessions) if state.settings.decision_ledger_enabled else None
    )
    try:
        await expedicao.atualizar(
            state.sessions, tenant_id=ctx.tenant_id, user_id=ctx.user_id,
            expedicao_id=expedicao_id, novo=novo,
            rastreio=str(form.get("rastreio", ""))[:30] or None,
            modalidade=str(form.get("modalidade", ""))[:30] or None,
            motivo=str(form.get("motivo", ""))[:400] or None, now=ctx.now(), ledger=ledger,
            sync_kit=sincronizar_kit,
        )  # fmt: skip
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND) from exc
    except TransicaoInvalidaError:
        codigo = "rastreio" if novo == StatusExpedicao.POSTADO_CORREIOS else "transicao"
        return redirect(f"/painel/expedicao?erro={codigo}")
    return redirect("/painel/expedicao?ok=atualizada")
