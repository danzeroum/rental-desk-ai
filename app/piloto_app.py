"""Conferência da camada do app móvel (D098, D099) no `make check-piloto`.

Variáveis do app (só presença, nunca o valor), push, migração 0024 com FORCE RLS, a rota
`/api/v1/app/auth/me` respondendo 401 no envelope do contrato, Redis pub/sub de ida e volta e,
à parte (`python -m app.piloto caddy -`), o Caddyfile em uso com `flush_interval -1` no SSE.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from typing import Final

import httpx2
from redis.asyncio import Redis
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.adapters.factory import build_push
from app.adapters.push import PushConfigError
from app.core.config import PushProvider, Settings
from app.core.db import create_engine
from app.core.redis import create_redis
from app.piloto_base import Check, fail, ok, warn

REQUIRED_ENV: Final = ("APP_JWT_SECRET", "APP_JWT_ISSUER", "PUSH_PROVIDER")
APP_TABLES: Final = ("app_session", "app_device")
STREAM_PATH: Final = "/api/v1/app/stream"
PANEL_STREAM_PATH: Final = "/painel/stream"
STREAM_PATHS: Final = (STREAM_PATH, PANEL_STREAM_PATH)
"""Tempo real (SSE) do app (D098) e do painel (D100): os dois precisam sair sem buffer."""
ME_PATH: Final = "/api/v1/app/auth/me"
DEFAULT_APP_URL: Final = "http://app:8000"
UNAUTHORIZED: Final = 401
PUBSUB_TRIES: Final = 3

_COMMENT = re.compile(r"(^|\s)#.*$", re.MULTILINE)


def _handle(path: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:handle|route|handle_path)\s+" + re.escape(path) + r"\s*\{")


_FLUSH = re.compile(r"\bflush_interval\s+-1\b")
_ENCODE = re.compile(r"^\s*encode\b(.*)$", re.MULTILINE)
_NOT_PATH = re.compile(r"@(\w+)\s+not\s+path\s+(.+?)\s*$", re.MULTILINE)


# --- Configuração ------------------------------------------------------------------------------


def check_app_env(environ: Mapping[str, str]) -> list[Check]:
    """Só diz se a variável está preenchida: o valor nunca vai para a saída."""
    missing = [name for name in REQUIRED_ENV if not environ.get(name, "").strip()]
    if missing:
        return [fail("variáveis do app", f"vazias: {', '.join(missing)} (deploy/gen-env.sh .env)")]
    return [ok("variáveis do app", f"{', '.join(REQUIRED_ENV)} definidas")]


async def check_push(settings: Settings) -> Check:
    if settings.push_provider is not PushProvider.FCM:
        return warn(
            "push", "PUSH_PROVIDER=fake: o celular não toca; o app aberto recebe pelo tempo real"
        )
    try:
        sender = build_push(settings)
    except PushConfigError as exc:
        return fail("push", str(exc))
    await sender.aclose()
    return ok("push", f"FCM do projeto {settings.fcm_project_id}, conta de serviço legível")


# --- Banco -------------------------------------------------------------------------------------


async def check_app_tables(engine: AsyncEngine) -> list[Check]:
    """Papel da aplicação: tabelas da 0024 com RLS forçado e o papel sem BYPASSRLS."""
    query = text(
        "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = current_schema() AND c.relname IN :names"
    ).bindparams(bindparam("names", expanding=True))
    async with engine.connect() as connection:
        rows = (await connection.execute(query, {"names": list(APP_TABLES)})).all()
        bypass = await connection.scalar(
            text("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user")
        )
    found = {name: (rls, forced) for name, rls, forced in rows}
    if missing := [name for name in APP_TABLES if name not in found]:
        return [fail("migração 0024", f"faltam {', '.join(missing)}: rode `make migrate`")]
    weak = [name for name, (rls, forced) in found.items() if not (rls and forced)]
    checks = [
        fail("RLS do app", f"sem FORCE RLS: {', '.join(weak)}")
        if weak else ok("RLS do app", f"{', '.join(APP_TABLES)} com FORCE RLS"),
    ]  # fmt: skip
    if bypass:
        checks.append(
            fail("papel da aplicação", "tem BYPASSRLS: proibido no caminho de requisição")
        )
    return [ok("migração 0024", "app_session e app_device existem"), *checks]


# --- HTTP e Redis ------------------------------------------------------------------------------


async def check_app_route(base_url: str, client: httpx2.AsyncClient | None = None) -> Check:
    """Sem token, `/auth/me` responde 401 `UNAUTHENTICATED` no envelope do contrato."""
    url = base_url.rstrip("/") + ME_PATH
    http = client or httpx2.AsyncClient(timeout=httpx2.Timeout(5.0, connect=3.0))
    try:
        response = await http.get(url)
    except httpx2.HTTPError as exc:
        return fail("API do app", f"{ME_PATH} sem resposta em {base_url} ({type(exc).__name__})")
    finally:
        if client is None:
            await http.aclose()
    try:
        error = response.json().get("error") or {}
    except ValueError:
        error = {}
    if response.status_code == UNAUTHORIZED and error.get("code") == "UNAUTHENTICATED":
        return ok("API do app", f"{ME_PATH} → 401 UNAUTHENTICATED no envelope")
    return fail(
        "API do app",
        f"{ME_PATH} respondeu {response.status_code} {error.get('code') or 'sem envelope'}; "
        "esperado 401 UNAUTHENTICATED",
    )


async def check_pubsub(redis: Redis) -> Check:
    """Ida e volta num canal só desta conferência (o do app é `app:events:<tenant>`)."""
    channel = f"piloto:pubsub:{uuid.uuid4().hex}"
    pubsub = redis.pubsub()
    try:
        await pubsub.subscribe(channel)
        receivers = await redis.publish(channel, "ping")
        message = None
        for _ in range(PUBSUB_TRIES):
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message is not None:
                break
    except Exception as exc:
        return fail("Redis pub/sub", f"{type(exc).__name__}: sem tempo real entre processos")
    finally:
        await pubsub.aclose()  # type: ignore[no-untyped-call]
    if receivers < 1 or message is None:
        return fail("Redis pub/sub", "mensagem publicada não chegou ao assinante")
    return ok("Redis pub/sub", "publica e recebe (tempo real entre web, worker e scheduler)")


# --- Caddy -------------------------------------------------------------------------------------


def _block(source: str, opener: re.Pattern[str]) -> str | None:
    match = opener.search(source)
    if match is None:
        return None
    depth, start = 1, match.end()
    for index in range(start, len(source)):
        depth += {"{": 1, "}": -1}.get(source[index], 0)
        if depth == 0:
            return source[start:index]
    return None


def _flush_check(source: str, path: str) -> Check:
    block = _block(source, _handle(path))
    if block is None:
        return fail("Caddy SSE", f"sem `handle {path}`: o tempo real fica preso no proxy")
    if _FLUSH.search(block) is None:
        return fail("Caddy SSE", f"`handle {path}` sem `flush_interval -1`")
    return ok("Caddy SSE", f"{path} com flush_interval -1")


def check_caddyfile(content: str) -> list[Check]:
    """Uma conferência por rota de tempo real (app e painel) e uma para a compressão."""
    source = _COMMENT.sub(r"\1", content)
    flushes = [_flush_check(source, path) for path in STREAM_PATHS]
    excluded = {
        m.group(1)
        for m in _NOT_PATH.finditer(source)
        if set(STREAM_PATHS) <= set(m.group(2).split())
    }
    encodes = [m.group(1).split() for m in _ENCODE.finditer(source)]
    compressed = [args for args in encodes if not (args and args[0].lstrip("@") in excluded)]
    paths = " e ".join(STREAM_PATHS)
    compress = (
        warn("Caddy compressão", f"`encode` também comprime {paths}: o SSE pode atrasar")
        if compressed else ok("Caddy compressão", f"{paths} fora da compressão")
    )  # fmt: skip
    return [*flushes, compress]


# --- Tudo junto (contêiner do scheduler) --------------------------------------------------------


async def check_app_layer(
    settings: Settings, environ: Mapping[str, str], app_url: str = DEFAULT_APP_URL
) -> list[Check]:
    engine = create_engine(settings)
    redis = create_redis(settings)
    try:
        try:
            tables = await check_app_tables(engine)
        except Exception as exc:
            tables = [fail("migração 0024", f"{type(exc).__name__}: banco sem resposta")]
        return [
            *check_app_env(environ), await check_push(settings), *tables,
            await check_app_route(app_url), await check_pubsub(redis),
        ]  # fmt: skip
    finally:
        await redis.aclose()
        await engine.dispose()
