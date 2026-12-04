"""Simulador comercial (área do operador): WhatsApp de um lado, o que o assistente anotou do outro.

Só para operador com sessão ativa (senha + autenticador). A imobiliária é a da sessão: o
operador entra nela como suporte, com motivo gravado na trilha (Risco-004), pela própria tela.
Só abre em imobiliária de demonstração, com número de teste ou sem número conectado
(`eligibility_problem`), e só fala com os telefones fictícios do simulador.

- `GET  /operador/simulador`          página (ou escolha da imobiliária)
- `POST /operador/simulador/entrar`   entra numa imobiliária como suporte e volta para cá
- `POST /operador/simulador/enviar`   mensagem do "cliente" → pipeline real → JSON do estado
- `GET  /operador/simulador/estado`   estado ao vivo (JSON) para o polling da tela
- `POST /operador/simulador/resetar`  apaga só a conversa daquele telefone de teste
- `POST /operador/simulador/assumir`  assume a passagem como corretor (mesmo serviço do painel)
"""

from __future__ import annotations

import uuid
from typing import Any, Final

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy import select

from app.core.rls import global_session
from app.domain.access import REASONS, parse_reason
from app.domain.simulation import PERSONAS, Persona, persona_by_phone, scenarios_for
from app.models import Tenant
from app.web.auth import AuthError, PanelSession
from app.web.common import SESSION_COOKIE, auth, redirect, render, static_url, verify_csrf
from app.web.routes_operator import Operator
from app.workers.handoffs import HandoffService, HandoffStateError
from app.workers.live_simulator import LiveSimulator, SimulatorError

router = APIRouter(prefix="/operador/simulador")
DEMO_REASON: Final = "demonstracao"


def simulator(request: Request) -> LiveSimulator:
    service: LiveSimulator = request.app.state.live_simulator
    return service


def _persona(phone: str | None) -> Persona:
    persona = persona_by_phone(phone)
    if persona is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Use um dos telefones de teste do simulador."
        )
    return persona


def _tenant_id(operator: PanelSession) -> uuid.UUID:
    if operator.tenant_uuid is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Escolha a imobiliária da demonstração.")
    return operator.tenant_uuid


def _error(exc: Exception, code: int = status.HTTP_409_CONFLICT) -> JSONResponse:
    return JSONResponse({"error": str(exc)}, status_code=code)


async def _state_json(request: Request, operator: PanelSession, persona: Persona) -> dict[str, Any]:
    state = await simulator(request).state(_tenant_id(operator), operator.user_uuid, persona)
    # Versão do JS que o servidor serve: aba aberta antes de uma atualização se recarrega sozinha.
    return {**state.as_json(), "asset": static_url("simulador.js")}


# --- Página -------------------------------------------------------------------------------


async def _choose_page(
    request: Request, operator: PanelSession, problem: str | None = None, code: int = 200
) -> Response:
    """Imobiliárias onde o simulador abre (demonstração primeiro) e quantas ficaram de fora."""
    async with global_session(request.app.state.sessions, user_id=operator.user_uuid) as session:
        tenants = list(
            await session.scalars(select(Tenant).order_by(Tenant.is_demo.desc(), Tenant.name))
        )
    service, eligible = simulator(request), []
    for tenant in tenants:
        info = await service.tenant_info(tenant.id, operator.user_uuid)
        if info.problem is None:
            eligible.append((tenant, info))
    context = {"eligible": eligible, "excluded": len(tenants) - len(eligible),
               "reasons": REASONS, "default_reason": DEMO_REASON, "problem": problem}  # fmt: skip
    return render(request, "operator/simulator_choose.html", context, code)


@router.get("", response_class=HTMLResponse)
async def page(request: Request, operator: Operator) -> Response:
    if operator.tenant_uuid is None:
        return await _choose_page(request, operator)
    info = await simulator(request).tenant_info(operator.tenant_uuid, operator.user_uuid)
    if info.problem:
        return await _choose_page(request, operator, info.problem, status.HTTP_409_CONFLICT)
    return render(
        request, "operator/simulator.html",
        {"tenant": info, "personas": PERSONAS, "scenarios": scenarios_for(info.modalities)},
    )  # fmt: skip


@router.post("/entrar")
async def enter(request: Request, operator: Operator) -> Response:
    """Entra como suporte (motivo obrigatório, gravado na trilha) e abre o simulador."""
    form = await verify_csrf(request)
    reason = parse_reason(str(form.get("motivo", "")), str(form.get("detalhe", "")))
    if reason is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Escolha o motivo do acesso de suporte.")
    try:
        tenant_id = uuid.UUID(str(form.get("tenant_id", "")))
        await auth(request).choose_tenant(
            request.cookies[SESSION_COOKIE], operator, tenant_id, reason
        )
    except (ValueError, KeyError, AuthError) as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Imobiliária não encontrada.") from exc
    return redirect("/operador/simulador")


# --- API da tela (JSON) ---------------------------------------------------------------------


@router.get("/estado")
async def state(
    request: Request, operator: Operator, phone: str = Query(..., max_length=20)
) -> Response:
    try:
        return JSONResponse(await _state_json(request, operator, _persona(phone)))
    except SimulatorError as exc:
        return _error(exc)


@router.post("/enviar")
async def send(request: Request, operator: Operator) -> Response:
    form = await verify_csrf(request)
    persona = _persona(str(form.get("phone", "")))
    service = simulator(request)
    try:
        await service.send(
            _tenant_id(operator), operator.user_uuid, persona, str(form.get("text", ""))
        )
        return JSONResponse(await _state_json(request, operator, persona))
    except SimulatorError as exc:
        return _error(exc, status.HTTP_400_BAD_REQUEST)


@router.post("/resetar")
async def reset(request: Request, operator: Operator) -> Response:
    form = await verify_csrf(request)
    persona = _persona(str(form.get("phone", "")))
    try:
        await simulator(request).reset(_tenant_id(operator), operator.user_uuid, persona)
        return JSONResponse(await _state_json(request, operator, persona))
    except SimulatorError as exc:
        return _error(exc)


@router.post("/assumir")
async def assume(request: Request, operator: Operator) -> Response:
    """O operador assume a passagem como corretor: o assistente para de responder esse cliente."""
    form = await verify_csrf(request)
    persona = _persona(str(form.get("phone", "")))
    handoffs: HandoffService = request.app.state.handoffs
    try:
        handoff_id = uuid.UUID(str(form.get("handoff_id", "")))
    except ValueError:
        return _error(SimulatorError("Passagem não encontrada."), status.HTTP_404_NOT_FOUND)
    try:
        await simulator(request).assume(
            _tenant_id(operator), operator.user_uuid, persona, handoff_id, handoffs
        )
    except (HandoffStateError, SimulatorError) as exc:
        return _error(exc)
    return JSONResponse(await _state_json(request, operator, persona))
