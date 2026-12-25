"""Conferência antes do piloto (D090): configuração, banco, marca e prontidão da imobiliária.

    python -m app.piloto conferir [--slug rita-imoveis]   # no contêiner do scheduler
    python -m app.piloto migracoes                         # no contêiner `migrate` (papel dono)
    python -m app.piloto estatico                          # só arquivos: marca, textos, contraste
    python -m app.piloto caddy -                           # Caddyfile em uso, pela entrada padrão

`conferir` inclui a camada do app móvel (`app.piloto_app`): variáveis, push, migração 0024 com
FORCE RLS, `/api/v1/app/auth/me` em 401 no envelope (`--app-url`, padrão http://app:8000) e
Redis pub/sub.

Cada item sai como OK, AVISO ou FALHA; qualquer FALHA devolve código 1. As conferências de
arquivo não abrem conexão; as de banco usam o papel da aplicação (com RLS), menos a de migrações,
que precisa do papel dono porque `alembic_version` é fechada aos papéis de execução.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from alembic.config import Config
from alembic.script import ScriptDirectory
from defusedxml import ElementTree  # type: ignore[import-untyped]
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Environment, Settings
from app.core.db import async_url, create_engine
from app.core.redis import create_redis
from app.core.rls import scoped_session_factory, tenant_session
from app.demo import existing_tenant
from app.models import Tenant, TenantMember, WhatsAppAccount
from app.models.enums import TenantStatus
from app.piloto_app import DEFAULT_APP_URL, check_app_layer, check_caddyfile
from app.piloto_base import Check, Level, fail, ok, warn

__all__ = ["Check", "Level", "conferir", "fail", "main", "ok", "warn"]

APP = Path(__file__).resolve().parent
ROOT = APP.parent
MARCA = APP / "web" / "static" / "marca"
PAINEL_CSS = APP / "web" / "static" / "painel.css"
SELF = Path(__file__).resolve()

# Nomes que o produto já teve. "rental-desk-ai" (com hífen) é o nome técnico do repositório,
# da imagem e do banco, e não aparece ao cliente; o que não pode sair é a marca antiga.
OLD_BRAND = re.compile(r"balc[aã]o\s+certo|rental\s+desk\b", re.IGNORECASE)
OLD_FOOTER = "assistentecerto.com · um produto BuildToValue"
TEXT_SUFFIXES = frozenset({".html", ".py", ".css", ".js", ".svg", ".txt", ".md", ".j2"})

MARCA_REQUIRED = (
    "favicon.svg", "favicon.ico", "favicon-16.png", "favicon-32.png", "favicon-48.png",
    "apple-touch-icon.png", "icone-192.png", "icone-512.png", "icone-512-maskable.png",
    "og-image.png", "simbolo-16px.svg", "simbolo-16px-escuro.svg", "simbolo-claro.svg",
    "simbolo-escuro.svg", "logo-horizontal-claro.svg", "logo-horizontal-escuro.svg",
    "marca.html", "marca-guia.css",
)  # fmt: skip
MAGIC = {".png": b"\x89PNG\r\n\x1a\n", ".ico": b"\x00\x00\x01\x00"}
INLINE_CODE = re.compile(r"<style|<script|\sstyle=|\son[a-z]+=", re.IGNORECASE)

# Contorno de campo e controle (D088, paleta Farol na D096): valores aprovados no WCAG 1.4.11.
BORDA_FORTE = {"claro": "#827c72", "escuro": "#6c7891"}
TEXT_PAIRS = (  # (texto, fundo): 4,5:1 (WCAG 1.4.3)
    ("texto", "fundo"), ("texto", "cartao"), ("suave", "fundo"), ("suave", "cartao"),
    ("suave", "superficie-2"), ("texto", "superficie-2"), ("acento-contraste", "acento"),
    ("acento-texto", "fundo"), ("acento-texto", "acento-suave"), ("erro-contraste", "erro"),
    ("ok", "ok-suave"), ("alerta", "alerta-suave"), ("erro", "erro-suave"),
)  # fmt: skip
UI_PAIRS = (  # (contorno ou indicador, fundo): 3:1 (WCAG 1.4.11)
    ("borda-forte", "fundo"), ("borda-forte", "cartao"), ("borda-forte", "superficie-2"),
    ("foco", "fundo"), ("foco", "cartao"),
)  # fmt: skip
_VAR = re.compile(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{3,6}\b|var\(--[a-z0-9-]+\))")
DARK = "@media (prefers-color-scheme: dark)"
SHORT_HEX = 3
SRGB_KNEE = 0.03928  # fórmula de luminância relativa do WCAG 2.1


# --- Cores e contraste -----------------------------------------------------------------------


def _tokens(block: str) -> dict[str, str]:
    return dict(_VAR.findall(block))


def _resolve(tokens: dict[str, str]) -> dict[str, str]:
    """`--cartao: var(--superficie)` vira a cor da superfície."""
    resolved = dict(tokens)
    for _ in range(5):
        resolved = {k: resolved.get(v[6:-1], v) if v.startswith("var(") else v
                    for k, v in resolved.items()}  # fmt: skip
    return resolved


def css_themes(css: str) -> dict[str, dict[str, str]]:
    """Tokens do tema claro (`:root`) e do escuro (claro + o bloco `prefers-color-scheme`)."""
    light_block, _, rest = css.partition(DARK)
    dark_block = rest.split("}", 2)[0]
    light = _tokens(light_block)
    return {"claro": _resolve(light), "escuro": _resolve({**light, **_tokens(dark_block)})}


def _luminance(color: str) -> float:
    value = color.lstrip("#")
    if len(value) == SHORT_HEX:
        value = "".join(c * 2 for c in value)
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= SRGB_KNEE else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def check_contrast(css: str) -> list[Check]:
    problems: list[str] = []
    themes = css_themes(css)
    for theme, tokens in themes.items():
        if tokens.get("borda-forte", "").lower() != BORDA_FORTE[theme]:
            problems.append(f"{theme}: --borda-forte devia ser {BORDA_FORTE[theme]}")
        for pairs, minimum in ((TEXT_PAIRS, 4.5), (UI_PAIRS, 3.0)):
            for fg, bg in pairs:
                ratio = contrast(tokens[fg], tokens[bg])
                if ratio < minimum:
                    problems.append(f"{theme}: --{fg} sobre --{bg} = {ratio:.2f}:1")
    if problems:
        return [fail("contraste WCAG AA (painel.css)", "; ".join(problems))]
    return [ok("contraste WCAG AA (painel.css)", "claro e escuro; --borda-forte #827c72/#6c7891")]


# --- Marca e textos --------------------------------------------------------------------------


def _text_files(base: Path) -> Iterable[Path]:
    for path in sorted(base.rglob("*")):
        if path.suffix not in TEXT_SUFFIXES or "__pycache__" in path.parts:
            continue
        if path.is_file() and path.resolve() != SELF:  # este módulo cita os nomes antigos
            yield path


def check_old_brand(base: Path = APP) -> list[Check]:
    hits: list[str] = []
    for path in _text_files(base):
        content = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(content.splitlines(), start=1):
            if OLD_BRAND.search(line) or OLD_FOOTER in line:
                hits.append(f"{path.relative_to(base.parent)}:{number}")
    if hits:
        return [fail("marca antiga fora do produto", ", ".join(hits[:10]))]
    return [ok("marca antiga fora do produto", "sem Balcão Certo, Rental Desk nem rodapé antigo")]


def _asset_problem(path: Path) -> str | None:
    if not path.is_file() or path.stat().st_size == 0:
        return "ausente ou vazio"
    magic = MAGIC.get(path.suffix)
    if magic is not None and not path.read_bytes().startswith(magic):
        return f"não é {path.suffix[1:].upper()}"
    if path.suffix in {".svg", ".html"}:
        return _markup_problem(path)
    return None


def _markup_problem(path: Path) -> str | None:
    content = path.read_text(encoding="utf-8")
    if INLINE_CODE.search(content):
        return "estilo ou script embutido (a CSP bloqueia)"
    if path.suffix != ".svg":
        return None
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError:
        return "SVG malformado"
    return None if root.tag.endswith("svg") else "não é SVG"


def check_marca(base: Path = MARCA) -> list[Check]:
    names = sorted({*MARCA_REQUIRED, *(p.name for p in base.glob("*.svg"))})
    problems = [f"{name}: {why}" for name in names if (why := _asset_problem(base / name))]
    if problems:
        return [fail("ativos da marca v3", "; ".join(problems))]
    return [ok("ativos da marca v3", f"{len(names)} arquivos íntegros")]


def static_checks() -> list[Check]:
    css = PAINEL_CSS.read_text(encoding="utf-8")
    return [*check_old_brand(), *check_marca(), *check_contrast(css)]


# --- Configuração ----------------------------------------------------------------------------


def check_settings(settings: Settings) -> list[Check]:
    checks = [ok("configuração carregada", f"ENV={settings.env.value}")]
    if settings.env is not Environment.PRODUCTION:
        checks.append(warn("ENV", "piloto com cliente real roda em ENV=production"))
    if not settings.whatsapp_echo_mute:
        checks.append(warn(
            "WHATSAPP_ECHO_MUTE", "desligado: a resposta do corretor pelo app não pausa o "
            "assistente; ligue só depois de verificar a coexistência (runbook)",
        ))  # fmt: skip
    if not settings.google_oauth_client_id:
        checks.append(warn("Google Agenda", "GOOGLE_OAUTH_* vazios: só a agenda interna"))
    else:
        checks.append(ok("Google Agenda", "cliente OAuth configurado"))
    checks.append(ok("PUBLIC_BASE_URL", settings.public_base_url))
    return checks


def _reason(error: Mapping[str, Any]) -> str:
    """`Field required` sozinho não diz o quê: prefixa o nome da variável de ambiente."""
    names = [str(part).upper() for part in error.get("loc", ())]
    message = str(error.get("msg", "")).removeprefix("Value error, ")
    return f"{'.'.join(names)}: {message}" if names else message


def load_settings() -> tuple[Settings | None, list[Check]]:
    try:
        settings = Settings()  # valores vêm do ambiente
    except ValidationError as exc:
        reasons = "; ".join(_reason(error) for error in exc.errors())
        return None, [fail("configuração carregada", reasons)]
    return settings, check_settings(settings)


# --- Banco, Redis e migrações ----------------------------------------------------------------


async def _probe(name: str, probe: Callable[[], Awaitable[object]], detail: str) -> Check:
    try:
        await probe()
    except Exception as exc:
        return fail(name, f"{type(exc).__name__}: sem resposta")
    return ok(name, detail)


async def check_services(settings: Settings) -> list[Check]:
    engine = create_engine(settings)
    redis = create_redis(settings)

    async def database() -> None:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    try:
        return [
            await _probe("Postgres", database, "papel da aplicação conecta"),
            await _probe("Redis", redis.ping, "responde"),
        ]
    finally:
        await redis.aclose()
        await engine.dispose()


def migration_heads() -> set[str]:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return set(ScriptDirectory.from_config(config).get_heads())


async def applied_revisions(url: str) -> set[str]:
    engine = create_async_engine(async_url(url), poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(text("SELECT version_num FROM alembic_version"))
            return {row[0] for row in rows}
    finally:
        await engine.dispose()


def compare_migrations(applied: set[str], heads: set[str]) -> Check:
    if applied == heads:
        return ok("migrações", f"banco na última versão ({', '.join(sorted(heads))})")
    return fail(
        "migrações",
        f"banco em {', '.join(sorted(applied)) or 'nenhuma'}, código em "
        f"{', '.join(sorted(heads))}: rode `make migrate`",
    )


async def check_migrations(url: str | None) -> list[Check]:
    if not url:
        return [fail("migrações", "defina DATABASE_MIGRATION_URL (papel dono)")]
    try:
        applied = await applied_revisions(url)
    except Exception as exc:
        return [fail("migrações", f"{type(exc).__name__}: banco sem resposta")]
    return [compare_migrations(applied, migration_heads())]


# --- Imobiliária do piloto -------------------------------------------------------------------


async def _tenant_checks(session: AsyncSession, tenant_id: uuid.UUID) -> list[Check]:
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        return [fail("imobiliária", "não encontrada")]
    checks = [_status_check(tenant)]
    account = await session.scalar(select(WhatsAppAccount))
    checks.append(_number_check(account))
    if tenant.active_snapshot_id is None:
        checks.append(fail("catálogo", "nenhuma planilha aprovada"))
    else:
        checks.append(ok("catálogo", "planilha aprovada em uso"))
    brokers = await session.scalar(
        select(func.count())
        .select_from(TenantMember)
        .where(TenantMember.whatsapp_phone.is_not(None))
    )
    if brokers:
        checks.append(ok("equipe", f"{brokers} pessoa(s) com WhatsApp para receber passagens"))
    else:
        checks.append(fail("equipe", "ninguém com WhatsApp cadastrado para receber passagens"))
    return checks


def _status_check(tenant: Tenant) -> Check:
    if tenant.status == TenantStatus.SUSPENDED.value:
        return fail("situação", "suspensa")
    if tenant.status == TenantStatus.ARCHIVED.value:
        return fail("situação", "arquivada")
    if tenant.paused_at is not None:
        return warn("situação", f"{tenant.status}, com o assistente pausado")
    if tenant.status == TenantStatus.ONBOARDING.value:
        return warn("situação", "em implantação: o assistente não responde; inicie o modo sombra "
                    "(painel > Implantação > Situação e modo sombra) antes de testar")  # fmt: skip
    if tenant.status == TenantStatus.SHADOW.value:
        return ok("situação", "modo sombra (grava a resposta, não envia)")
    return ok("situação", tenant.status)


def _number_check(account: WhatsAppAccount | None) -> Check:
    if account is None or account.access_token_enc is None:
        return fail("número de WhatsApp", "nenhum número vinculado (Operador > Imobiliária)")
    if not account.is_test_number:
        return warn("número de WhatsApp", "vinculado, mas não marcado como número de teste")
    return ok("número de WhatsApp", "chip de teste vinculado")


async def check_tenant(settings: Settings, slug: str) -> list[Check]:
    engine = create_engine(settings)
    try:
        factory = scoped_session_factory(engine)
        tenant_id = await existing_tenant(factory, slug)
        if tenant_id is None:
            return [fail("imobiliária", f"slug {slug!r} não encontrado")]
        async with tenant_session(factory, tenant_id) as session:
            return await _tenant_checks(session, tenant_id)
    finally:
        await engine.dispose()


# --- Saída -----------------------------------------------------------------------------------


async def conferir(slug: str | None, app_url: str = DEFAULT_APP_URL) -> list[Check]:
    checks = static_checks()
    settings, loaded = load_settings()
    checks += loaded
    if settings is None:
        return checks
    checks += await check_services(settings)
    checks += await check_app_layer(settings, os.environ, app_url)
    if slug:
        checks += await check_tenant(settings, slug)
    return checks


def report(checks: Sequence[Check]) -> tuple[str, int]:
    width = max(len(c.name) for c in checks)
    lines = [f"{c.level.value:<5}  {c.name:<{width}}  {c.detail}".rstrip() for c in checks]
    failures = sum(c.level is Level.FAIL for c in checks)
    warnings = sum(c.level is Level.WARN for c in checks)
    lines.append(f"\n{failures} falha(s), {warnings} aviso(s).")
    return "\n".join(lines), 1 if failures else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.piloto",
        description=__doc__,
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    full = commands.add_parser(
        "conferir",
        help="tudo, menos migrações (contêiner scheduler)",
        allow_abbrev=False,
    )
    full.add_argument("--slug", help="imobiliária do piloto (ex.: rita-imoveis)")
    full.add_argument(
        "--app-url", default=DEFAULT_APP_URL, help=f"API vista de dentro (padrão {DEFAULT_APP_URL})"
    )
    caddy = commands.add_parser(
        "caddy",
        help="Caddyfile em uso (arquivo, ou - para a entrada)",
        allow_abbrev=False,
    )
    caddy.add_argument("arquivo", help="caminho do Caddyfile ou - (lido da entrada padrão)")
    commands.add_parser(
        "migracoes",
        help="banco na última migração (contêiner migrate)",
        allow_abbrev=False,
    )
    commands.add_parser(
        "estatico",
        help="só arquivos: marca, textos e contraste",
        allow_abbrev=False,
    )
    return parser


async def _run(args: argparse.Namespace) -> list[Check]:
    if args.command == "migracoes":
        return await check_migrations(os.environ.get("DATABASE_MIGRATION_URL"))
    if args.command == "estatico":
        return static_checks()
    return await conferir(args.slug, args.app_url)


def _caddy(path: str) -> list[Check]:
    """Caddyfile do contêiner do Caddy (`make check-piloto` passa pela entrada padrão)."""
    content = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    return check_caddyfile(content)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    checks = _caddy(args.arquivo) if args.command == "caddy" else asyncio.run(_run(args))
    output, code = report(checks)
    print(output)  # noqa: T201 - saída do comando
    return code


if __name__ == "__main__":
    sys.exit(main())
