"""Atlas BPM do operador (D134): `/operador/bpm` e as exportações, só para o dono da plataforma.

Mesmo portão de todo `/operador` (`Operator`): anônimo → 303 `/login`; gestor ou corretor de
imobiliária → 403. O inventário é estático (gerado do repositório por `make atlas`); o Pulso é
lido na hora, só com contagens agregadas (`app/workers/atlas_pulso.py`), sem dado pessoal.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Final

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from app.domain import custos
from app.web import atlas
from app.web.routes_operator import Operator
from app.workers.atlas_pulso import coletar

router = APIRouter(prefix="/operador/bpm")
NO_STORE: Final = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"}
ARQUIVO_HTML: Final = "atlas-bpm-assistente-certo.html"


def _now(request: Request) -> datetime:
    clock = getattr(request.app.state.auth, "clock", None)
    return clock() if clock else datetime.now(UTC)


async def pulso(request: Request, operator: Operator) -> dict[str, Any]:
    state = request.app.state
    return await coletar(
        sessions=state.sessions, engine=state.db_engine, redis=state.redis,
        git_sha=state.settings.app_git_sha, probe_seconds=state.settings.health_timeout_seconds,
        preco_configurado=custos.preco(
            state.settings.llm_preco_brl_por_mtok_entrada,
            state.settings.llm_preco_brl_por_mtok_saida,
        ) is not None,
        now=_now(request), user_id=operator.user_uuid,
    )  # fmt: skip


def _anexo(nome: str) -> dict[str, str]:
    return {**NO_STORE, "Content-Disposition": f'attachment; filename="{nome}"'}


@router.get("", response_class=HTMLResponse)
async def atlas_page(request: Request, operator: Operator) -> Response:
    corpo = atlas.pagina(
        atlas.carregar(), pulso=await pulso(request, operator),
        versao_app=request.app.state.settings.app_git_sha,
    )  # fmt: skip
    return HTMLResponse(corpo, headers=NO_STORE)


@router.get("/pulso.json")
async def pulso_json(request: Request, operator: Operator) -> Response:
    return JSONResponse(await pulso(request, operator), headers=NO_STORE)


@router.get("/atlas.json")
async def atlas_json(request: Request, operator: Operator) -> Response:
    return JSONResponse(atlas.carregar(), headers=_anexo("atlas-bpm-assistente-certo.json"))


@router.get("/atlas.md")
async def atlas_md(request: Request, operator: Operator) -> Response:
    return Response(
        atlas.markdown(atlas.carregar()), media_type="text/markdown; charset=utf-8",
        headers=_anexo("atlas-bpm-assistente-certo.md"),
    )  # fmt: skip


@router.get(f"/{ARQUIVO_HTML}")
async def atlas_offline(request: Request, operator: Operator) -> Response:
    """HTML único para abrir offline; leva o Pulso do momento (só agregados)."""
    settings = request.app.state.settings
    corpo = atlas.pagina_offline(
        atlas.carregar(), pulso=await pulso(request, operator), versao_app=settings.app_git_sha,
        base_url=str(settings.public_base_url),
    )  # fmt: skip
    return HTMLResponse(corpo, headers=_anexo(ARQUIVO_HTML))
