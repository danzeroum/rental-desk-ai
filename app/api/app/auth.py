"""Login do app móvel em três etapas (D098), sessões e aparelhos de push.

1. `POST /auth/login`: senha com as mesmas travas do painel (5 erros → 15 min, limite por IP).
   Operador não entra no app (`OPERATOR_NOT_ALLOWED`). Devolve `mfa_token` (5 min).
2. `POST /auth/totp`: código do autenticador (mesma conferência do painel, sem reuso do passo).
   Uma imobiliária → tokens; várias → `choice_token` (5 min) e a lista.
3. `POST /auth/escolher`: vínculo conferido de novo antes de abrir a sessão.

Nada de senha, código ou token nos logs; a trilha (`audit_log`) guarda só ids.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app.api.app.context import AppContext, AppState, Ctx, app_state, authenticate, bearer
from app.api.app.errors import ApiError
from app.api.app.sessions import Opened
from app.api.app.views import ctx_me
from app.core.app_tokens import TokenError
from app.core.audit import append_audit
from app.core.logging import get_logger
from app.core.security import hash_token
from app.models import AppDevice
from app.models.enums import DevicePlatform
from app.web.auth import AuthError, AuthService, LockedError
from app.workers.app_push import device_context

log = get_logger(__name__)
router = APIRouter()


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class TotpIn(BaseModel):
    mfa_token: str = Field(min_length=10, max_length=2048)
    code: str = Field(min_length=6, max_length=8)


class ChoiceIn(BaseModel):
    choice_token: str = Field(min_length=10, max_length=2048)
    tenant_id: uuid.UUID


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=256)


class LogoutIn(BaseModel):
    refresh_token: str | None = Field(default=None, max_length=256)


class DeviceTokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=4096)


class DeviceIn(DeviceTokenIn):
    platform: DevicePlatform


def _auth(request: Request) -> AuthService:
    service: AuthService = request.app.state.auth
    return service


def _ip(request: Request) -> str:
    return request.client.host if request.client else "desconhecido"


async def _token_pair(request: Request, state: AppState, opened: Opened) -> dict[str, Any]:
    access, expires_in = state.tokens.access(
        user_id=opened.user_id, tenant_id=opened.tenant_id, role=opened.role, sid=opened.family_id
    )
    ctx = await authenticate(request, access)
    return {
        "access_token": access, "refresh_token": opened.refresh_token,
        "expires_in": expires_in, "session": ctx_me(ctx),
    }  # fmt: skip


async def _open(request: Request, tenant_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, Any]:
    state = app_state(request)
    member = next(
        (m for m in await _auth(request).memberships(user_id) if m.tenant_id == tenant_id), None
    )
    if member is None:
        raise ApiError("FORBIDDEN", "Você não tem acesso a essa imobiliária.")
    opened = await state.sessions.open(
        tenant_id, user_id, member.role, request.headers.get("user-agent")
    )
    log.info("app_login", tenant_id=str(tenant_id))
    return await _token_pair(request, state, opened)


@router.post("/auth/login")
async def login(request: Request, body: LoginIn) -> dict[str, Any]:
    try:
        user = await _auth(request).verify_password_login(body.email, body.password, _ip(request))
    except LockedError as exc:
        raise ApiError("ACCOUNT_LOCKED", str(exc)) from exc
    except AuthError as exc:
        raise ApiError("INVALID_CREDENTIALS") from exc
    if user.is_operator:
        raise ApiError("OPERATOR_NOT_ALLOWED")
    if user.totp_secret_enc is None:
        raise ApiError(
            "FORBIDDEN", "Ative o autenticador no painel web antes de usar o app (Segurança)."
        )
    return {"mfa_token": app_state(request).tokens.mfa(user.id)}


@router.post("/auth/totp")
async def totp(request: Request, body: TotpIn) -> dict[str, Any]:
    state = app_state(request)
    try:
        user_id = state.tokens.verify_mfa(body.mfa_token)
    except TokenError as exc:
        raise ApiError(exc.code) from exc
    try:
        await _auth(request).verify_user_totp(user_id, body.code.strip())
    except LockedError as exc:
        raise ApiError("ACCOUNT_LOCKED", str(exc)) from exc
    except AuthError as exc:
        raise ApiError("INVALID_TOTP") from exc
    memberships = await _auth(request).memberships(user_id)
    if not memberships:
        raise ApiError("NO_TENANT")
    if len(memberships) == 1:
        return await _open(request, memberships[0].tenant_id, user_id)
    names = await _auth(request).tenant_names([m.tenant_id for m in memberships], user_id)
    return {
        "tenant_choice_required": True,
        "choice_token": state.tokens.choice(user_id),
        "tenants": [
            {"id": str(m.tenant_id), "name": names.get(m.tenant_id, ""), "role": m.role}
            for m in sorted(memberships, key=lambda m: names.get(m.tenant_id, ""))
        ],
    }


@router.post("/auth/escolher")
async def choose(request: Request, body: ChoiceIn) -> dict[str, Any]:
    try:
        user_id = app_state(request).tokens.verify_choice(body.choice_token)
    except TokenError as exc:
        raise ApiError(exc.code) from exc
    return await _open(request, body.tenant_id, user_id)


@router.post("/auth/refresh")
async def refresh(request: Request, body: RefreshIn) -> dict[str, Any]:
    state = app_state(request)
    try:
        opened = await state.sessions.rotate(body.refresh_token)
    except TokenError as exc:
        raise ApiError(exc.code) from exc
    return await _token_pair(request, state, opened)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, body: LogoutIn | None = None) -> Response:
    """Revoga a família desta sessão. Com o access token vencido, vale o refresh do corpo."""
    state = app_state(request)
    try:
        ctx: AppContext | None = await authenticate(request, bearer(request))
    except ApiError:
        ctx = None
    if ctx is not None:
        await state.sessions.logout(ctx.tenant_id, ctx.user_id, ctx.claims.sid)
    elif body is not None and body.refresh_token:
        await state.sessions.logout_refresh(body.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auth/me")
async def me(ctx: Ctx) -> dict[str, Any]:
    return ctx_me(ctx)


# --- Aparelhos (push) -----------------------------------------------------------------------


@router.post("/devices", status_code=status.HTTP_204_NO_CONTENT)
async def register_device(ctx: Ctx, body: DeviceIn) -> Response:
    keyring = ctx.request.app.state.keyring
    token_hash = hash_token(body.token)
    async with ctx.db() as session:
        device = await session.scalar(select(AppDevice).where(AppDevice.token_hash == token_hash))
        if device is None:
            session.add(AppDevice(
                tenant_id=ctx.tenant_id, user_id=ctx.user_id, platform=body.platform.value,
                token_hash=token_hash, last_seen_at=ctx.now(),
                token_cipher=keyring.encrypt(body.token, context=device_context(ctx.tenant_id)),
            ))  # fmt: skip
            await append_audit(
                session, tenant_id=ctx.tenant_id, event_type="app_device_registered",
                payload={"user_id": str(ctx.user_id), "platform": body.platform.value},
            )  # fmt: skip
        else:  # aparelho trocou de dono (outra pessoa entrou nele): fica com quem entrou agora
            device.user_id, device.platform = ctx.user_id, body.platform.value
            device.last_seen_at = ctx.now()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/devices", status_code=status.HTTP_204_NO_CONTENT)
async def unregister_device(ctx: Ctx, body: DeviceTokenIn) -> Response:
    """Logout do app: o token vai no corpo, não no caminho (não aparece em log de acesso)."""
    await _forget_device(ctx, body.token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/devices/{token}", status_code=status.HTTP_204_NO_CONTENT)
async def unregister_device_by_path(ctx: Ctx, token: str) -> Response:
    """Forma antiga (Fase 0), mantida para versões do app já instaladas."""
    await _forget_device(ctx, token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _forget_device(ctx: AppContext, token: str) -> None:
    async with ctx.db() as session:
        removed = await session.scalar(
            delete(AppDevice)
            .where(AppDevice.token_hash == hash_token(token), AppDevice.user_id == ctx.user_id)
            .returning(AppDevice.platform)
        )
        if removed is not None:
            await append_audit(
                session, tenant_id=ctx.tenant_id, event_type="app_device_removed",
                payload={"user_id": str(ctx.user_id), "platform": removed},
            )  # fmt: skip
