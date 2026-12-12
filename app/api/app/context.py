"""Dependência das rotas autenticadas do app móvel (D098).

1. `Authorization: Bearer <JWT>` conferido (assinatura, emissor, público, validade).
2. Sessão do banco aberta com a imobiliária do claim `tid` (RLS; papel sem BYPASSRLS).
3. Família `sid` ainda ativa (revogação vale na hora, sem esperar o JWT vencer).
4. Pessoa ainda na equipe; o papel vem do banco, não do token.
5. Imobiliária suspensa ou arquivada: escrita recusada (`TENANT_OUT_OF_SERVICE`).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Final

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.app.errors import ApiError
from app.api.app.rate_limit import AppRateLimit
from app.api.app.sessions import AppSessionService
from app.core.app_tokens import AccessClaims, AppTokens, TokenError
from app.core.rls import tenant_session
from app.domain.lifecycle import OUT_OF_SERVICE
from app.models import AppUser, Tenant, TenantMember
from app.models.enums import MemberRole

READ_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS"})
ALWAYS_ALLOWED: Final = frozenset({"/api/v1/app/auth/logout"})
"""Sair funciona mesmo com a imobiliária fora de serviço."""


@dataclass
class AppState:
    """O que o app móvel usa do `app.state` (montado na subida)."""

    tokens: AppTokens
    sessions: AppSessionService
    clock: Callable[[], datetime]
    ping_seconds: float = 20.0
    """Intervalo do `: ping` do tempo real (testes encurtam)."""
    stream_seconds: float = 15 * 60
    """Duração máxima de uma conexão de tempo real (até a validade do access token)."""
    rate_limit: AppRateLimit | None = None
    """Balde de pedidos por sessão (`None` = desligado)."""


def app_state(request: Request) -> AppState:
    state: AppState = request.app.state.app_api
    return state


@dataclass
class AppContext:
    request: Request
    claims: AccessClaims
    member: TenantMember
    user: AppUser
    tenant: Tenant

    @property
    def tenant_id(self) -> uuid.UUID:
        return self.claims.tenant_id

    @property
    def user_id(self) -> uuid.UUID:
        return self.claims.user_id

    @property
    def role(self) -> str:
        return self.member.role

    @property
    def is_manager(self) -> bool:
        return self.member.role == MemberRole.GESTOR.value

    @property
    def state(self) -> AppState:
        return app_state(self.request)

    def now(self) -> datetime:
        return self.state.clock()

    @asynccontextmanager
    async def db(self) -> AsyncIterator[AsyncSession]:
        factory: async_sessionmaker[AsyncSession] = self.request.app.state.sessions
        async with tenant_session(factory, self.tenant_id, user_id=self.user_id) as session:
            yield session


def bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise ApiError("UNAUTHENTICATED")
    return token.strip()


async def authenticate(request: Request, token: str) -> AppContext:
    state = app_state(request)
    try:
        claims = state.tokens.verify_access(token)
    except TokenError as exc:
        raise ApiError(exc.code) from exc
    factory: async_sessionmaker[AsyncSession] = request.app.state.sessions
    async with tenant_session(factory, claims.tenant_id, user_id=claims.user_id) as session:
        if not await state.sessions.is_active(session, claims.sid):
            raise ApiError("SESSION_REVOKED")
        row = (
            await session.execute(
                select(TenantMember, AppUser, Tenant)
                .join(AppUser, AppUser.id == TenantMember.user_id)
                .join(Tenant, Tenant.id == TenantMember.tenant_id)
                .where(TenantMember.user_id == claims.user_id)
            )
        ).first()
    if row is None or not row[1].is_active:
        raise ApiError("SESSION_REVOKED")
    return AppContext(request, claims, row[0], row[1], row[2])


async def app_context(request: Request) -> AppContext:
    ctx = await authenticate(request, bearer(request))
    await _within_rate(ctx)
    writing = request.method not in READ_METHODS and request.url.path not in ALWAYS_ALLOWED
    if writing and ctx.tenant.status in OUT_OF_SERVICE:
        raise ApiError("TENANT_OUT_OF_SERVICE")
    return ctx


async def _within_rate(ctx: AppContext) -> None:
    limit = ctx.state.rate_limit
    if limit is None:
        return
    verdict = await limit.check(ctx.claims.sid, ctx.now())
    if not verdict.allowed:
        raise ApiError("RATE_LIMITED", retry_after=verdict.retry_after_seconds)


Ctx = Annotated[AppContext, Depends(app_context)]


async def manager_context(ctx: Ctx) -> AppContext:
    if not ctx.is_manager:
        raise ApiError("FORBIDDEN", "Só o gestor pode fazer isso.")
    return ctx


ManagerCtx = Annotated[AppContext, Depends(manager_context)]


def utcnow() -> datetime:
    return datetime.now(UTC)
