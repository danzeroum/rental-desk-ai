"""Acesso síncrono ao banco de teste para preparar dados entre jornadas.

Dois detalhes de infra importam aqui:
1. Toda sessão usa `scoped_session_factory` — é ela que instala a classe de sessão que
   aplica o escopo de tenant (`app.current_tenant_id`) na transação; sem isso o RLS
   recusa qualquer escrita do papel da aplicação.
2. Todo acesso roda numa thread dedicada com laço novo — funciona tanto de teste
   síncrono quanto assíncrono (pytest-asyncio), sem encravar.
"""

from __future__ import annotations

import asyncio
import inspect
import threading
import uuid
from collections.abc import Callable
from typing import Any, cast

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.db import async_url
from app.core.rls import global_session, scoped_session_factory, tenant_session
from app.core.security import hash_password
from app.models import AppUser

from .runtime import PASSWORD, TEST_DATABASE_OPS_URL, TEST_DATABASE_URL, TEST_REDIS_URL


def _rodar_em_laudo_novo(coro: Any) -> Any:
    """Roda uma corrotina num laço novo, dentro de uma thread; devolve ou re-raisa."""
    caixa: list[Any] = []

    async def _envoltorio() -> None:
        try:
            caixa.append(await coro)
        except BaseException as exc:
            caixa.append(exc)

    def _disparar() -> None:
        asyncio.run(_envoltorio())

    linha = threading.Thread(target=_disparar)
    linha.start()
    linha.join()
    if not caixa:
        raise RuntimeError("a thread não devolveu resultado")
    resultado = caixa[0]
    if isinstance(resultado, BaseException):
        raise resultado
    return resultado


def _com_sessoes(url: str, fn: Callable[[async_sessionmaker[AsyncSession]], Any]) -> Any:
    """Roda `fn` com um session-maker scoping-real (RLS ativo) e descarta o motor."""

    async def _coro() -> Any:
        engine = create_async_engine(async_url(url), poolclass=NullPool)
        try:
            feito = fn(scoped_session_factory(engine))
            if inspect.isawaitable(feito):
                feito = await feito
            return feito
        finally:
            await engine.dispose()

    return _rodar_em_laudo_novo(_coro())


def with_ops(fn: Callable[[async_sessionmaker[AsyncSession]], Any]) -> Any:
    """Com sessões do papel de operação (criação de imobiliárias)."""
    return _com_sessoes(TEST_DATABASE_OPS_URL, fn)


def with_app(fn: Callable[[async_sessionmaker[AsyncSession]], Any]) -> Any:
    """Com sessões do papel da aplicação (RLS ativo)."""
    return _com_sessoes(TEST_DATABASE_URL, fn)


def with_tenant(
    tenant_id: uuid.UUID,
    user_id: uuid.UUID | None,
    fn: Callable[[AsyncSession], Any],
) -> Any:
    """Dentro de uma sessão scoping de imobiliária (tenant real)."""

    async def _coro() -> Any:
        engine = create_async_engine(async_url(TEST_DATABASE_URL), poolclass=NullPool)
        try:
            maker = scoped_session_factory(engine)
            async with tenant_session(maker, tenant_id, user_id=user_id) as session:
                feito = fn(session)
                if inspect.isawaitable(feito):
                    feito = await feito
                return feito
        finally:
            await engine.dispose()

    return _rodar_em_laudo_novo(_coro())


async def ensure_user_coro(
    maker: async_sessionmaker[AsyncSession],
    email: str,
    password: str = PASSWORD,
    operator: bool = False,
) -> uuid.UUID:
    """Cria (ou reaproveita) um usuário com senha; idempotente entre rodadas."""
    async with global_session(maker) as session:
        found = await session.scalar(select(AppUser).where(AppUser.email == email))
        if found is not None:
            if operator and not found.is_operator:
                found.is_operator = True
                await session.flush()
            return found.id
        user = AppUser(
            id=uuid.uuid4(),
            email=email,
            display_name="Operador E2E" if operator else "Pessoa de Teste E2E",
            password_hash=hash_password(password),
            is_operator=operator,
        )
        session.add(user)
        await session.flush()
        return user.id


def ensure_user(email: str, password: str = PASSWORD, *, operator: bool = False) -> uuid.UUID:
    return cast(
        uuid.UUID,
        with_app(lambda maker: ensure_user_coro(maker, email, password, operator)),
    )


def reset_redis() -> None:
    """Zera o Redis de teste entre jornadas (nunca toca produção)."""

    async def _flush() -> None:
        redis = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
        try:
            await redis.flushdb()
        finally:
            await redis.aclose()

    _rodar_em_laudo_novo(_flush())
