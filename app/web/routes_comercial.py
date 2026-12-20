"""Caixa de Interessados do Tenant Zero (D130): funil enxuto, Takeover e janela de 24 h.

Só existe para a imobiliária em `tenant_mode = comercial_saas`; nas demais as rotas respondem
404. Toda leitura e todo ato passam por `PainelComercial`, sob `tenant_session` (RLS) com a
imobiliária da sessão; os POSTs conferem CSRF. Mensagens de volta só por códigos fechados.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable
from typing import Final

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response

from app.domain.comercial.funil import FILTROS
from app.domain.comercial.funil import filtro as escolher_filtro
from app.models import Tenant
from app.models.comercial import ORIGENS, InteressadoStatus
from app.web.common import redirect, render, verify_csrf
from app.web.context import TenantContext, TenantCtx
from app.workers.comercial import (
    MENSAGENS_PAINEL,
    PainelComercial,
    PainelError,
    carregar_catalogo,
    is_comercial,
)
from app.workers.decision_ledger import DecisionLedgerWriter

router = APIRouter(prefix="/painel/interessados")

AVISOS: Final = {
    "assumida": "Conversa assumida: o assistente fica em silêncio por 24 h nesta conversa.",
    "devolvida": "Conversa devolvida ao assistente.",
    "enviada": "Mensagem enviada. O assistente fica em silêncio por 24 h nesta conversa.",
    "salva": "Ficha atualizada.",
}
FILTRO_ROTULOS: Final = {
    "pendentes": "Pendentes",
    "em_atendimento": "Em atendimento",
    "test_drive": "Test-drive",
    "fechados": "Fechados/Encerrados",
}
STATUS_ROTULOS: Final = {
    InteressadoStatus.PENDENTE.value: "Pendente",
    InteressadoStatus.EM_ATENDIMENTO.value: "Em atendimento",
    InteressadoStatus.TEST_DRIVE.value: "Test-drive",
    InteressadoStatus.FECHADO.value: "Fechado",
    InteressadoStatus.ENCERRADO.value: "Encerrado",
}
ORIGEM_ROTULOS: Final = {
    "landing": "Página de vendas",
    "indicacao": "Indicação",
    "grupo_social": "Grupo ou rede social",
    "prospeccao_direta": "Prospecção direta",
    "outro": "Outro",
}
PERFIL_ROTULOS: Final = {
    "A": "Catálogo em site/XML",
    "B": "Operação manual e redes",
    "indefinido": "Perfil a confirmar",
}
DOR_ROTULOS: Final = {
    "fora_do_horario": "Mensagens fora do horário",
    "demora_na_resposta": "Demora na resposta",
    "volume_de_mensagens": "Volume de mensagens",
    "curiosos_sem_qualificacao": "Curiosos sem qualificação",
    "catalogo_desatualizado": "Catálogo desatualizado",
}
PORTE_ROTULOS: Final = {
    "pequena": "Carteira pequena",
    "media": "Carteira média",
    "grande": "Carteira grande",
}
COBRANCA_ROTULOS: Final = {
    "pendente": "Link de pagamento aguardando",
    "pago": "Pagamento confirmado",
    "expirado": "Link expirado",
    "cancelado": "Cobrança cancelada",
}
ROTULOS: Final = {
    "filtros": FILTRO_ROTULOS, "status": STATUS_ROTULOS, "origem": ORIGEM_ROTULOS,
    "perfil": PERFIL_ROTULOS, "dor": DOR_ROTULOS, "porte": PORTE_ROTULOS,
    "cobranca": COBRANCA_ROTULOS,
}  # fmt: skip


async def _painel(ctx: TenantContext) -> PainelComercial:
    """A caixa só existe para o Tenant Zero; para as demais imobiliárias, 404."""
    async with ctx.db() as session:
        tenant = await session.get(Tenant, ctx.tenant_id)
    if not is_comercial(tenant):
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    assert tenant is not None  # garantido por is_comercial  # noqa: S101
    state = ctx.request.app.state
    ledger = (
        DecisionLedgerWriter(state.sessions) if state.settings.decision_ledger_enabled else None
    )
    return PainelComercial(
        sessions=state.sessions, gateway=state.gateway, keyring=state.keyring, tenant=tenant,
        user_id=ctx.user_id, now=ctx.now(), ledger=ledger,
        telegram=getattr(state, "telegram", None),
    )  # fmt: skip


def _planos() -> dict[str, str]:
    return {p.tier.value: p.nome for p in carregar_catalogo().kit_fisico_politica.planos}


def _avisos(ok: str | None, erro: str | None) -> dict[str, str | None]:
    return {
        "notice": AVISOS.get(ok or ""),
        "error": MENSAGENS_PAINEL.get(erro or ""),
    }


@router.get("", response_class=HTMLResponse)
async def lista(
    request: Request, ctx: TenantCtx, filtro: str | None = None, ok: str | None = None,
    erro: str | None = None,
) -> Response:  # fmt: skip
    escolhido = escolher_filtro(filtro)
    painel = await _painel(ctx)
    cards, numeros = await painel.listar(escolhido)
    contagens = await painel.contagens()
    return render(
        request, "panel/interessados.html",
        {
            "cards": cards, "funil": numeros, "filtro": escolhido, "filtros": list(FILTROS),
            "contagens": contagens, "r": ROTULOS, **_avisos(ok, erro),
        },
    )  # fmt: skip


@router.get("/{ficha_id}", response_class=HTMLResponse)
async def ficha(
    request: Request, ficha_id: uuid.UUID, ctx: TenantCtx, ok: str | None = None,
    erro: str | None = None,
) -> Response:  # fmt: skip
    dados = await (await _painel(ctx)).ficha(ficha_id)
    if dados is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return render(
        request, "panel/interessado.html",
        {
            "f": dados, "c": dados.card, "r": ROTULOS, "origens": ORIGENS,
            "status_opcoes": list(STATUS_ROTULOS), "planos": _planos(), **_avisos(ok, erro),
        },
    )  # fmt: skip


def _volta(ficha_id: uuid.UUID, *, ok: str | None = None, erro: str | None = None) -> Response:
    sufixo = f"?ok={ok}" if ok else f"?erro={erro}"
    return redirect(f"/painel/interessados/{ficha_id}{sufixo}")


async def _ato(ficha_id: uuid.UUID, ok: str, acao: Awaitable[object]) -> Response:
    try:
        await acao
    except PainelError as exc:
        return _volta(ficha_id, erro=exc.codigo)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND) from exc
    return _volta(ficha_id, ok=ok)


@router.post("/{ficha_id}/assumir")
async def assumir(request: Request, ficha_id: uuid.UUID, ctx: TenantCtx) -> Response:
    await verify_csrf(request)
    return await _ato(ficha_id, "assumida", (await _painel(ctx)).assumir(ficha_id))


@router.post("/{ficha_id}/devolver")
async def devolver(request: Request, ficha_id: uuid.UUID, ctx: TenantCtx) -> Response:
    await verify_csrf(request)
    return await _ato(ficha_id, "devolvida", (await _painel(ctx)).devolver(ficha_id))


@router.post("/{ficha_id}/responder")
async def responder(request: Request, ficha_id: uuid.UUID, ctx: TenantCtx) -> Response:
    form = await verify_csrf(request)
    texto = str(form.get("texto", ""))[:10_000]
    return await _ato(ficha_id, "enviada", (await _painel(ctx)).responder(ficha_id, texto))


@router.post("/{ficha_id}/ficha")
async def editar(request: Request, ficha_id: uuid.UUID, ctx: TenantCtx) -> Response:
    form = await verify_csrf(request)
    origem = str(form.get("origem", "")).strip() or None
    situacao = str(form.get("status", "")).strip() or None
    painel = await _painel(ctx)
    return await _ato(ficha_id, "salva", painel.editar(ficha_id, origem=origem, status=situacao))
