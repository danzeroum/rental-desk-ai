"""Comandos de administração (rodam dentro do contêiner `app`).

    python -m app.cli create-operator --email ana@exemplo.com --name "Ana"
    python -m app.cli reset-totp --email ana@exemplo.com
    python -m app.cli create-tenant --name "Imobiliária Sol" --gestor-email gestor@sol.com
    python -m app.cli seed-demo [--phone-number-id 1234]   # token em DEMO_WHATSAPP_TOKEN
    python -m app.cli create-demo-link --label "visita à Imobiliária X"
    python -m app.cli set-modalities --slug demo-rodrigues --modalities locacao_anual,venda
    python -m app.cli convert-demo-listings --slug demo-rodrigues [--mode hybrid] [--dry-run]
    python -m app.cli set-institutional-profile --slug demo-rodrigues \
        --office-address "..." --business-hours "..." --service-region "..."

`create-tenant` e `seed-demo` precisam de `DATABASE_OPS_URL` (só no contêiner do scheduler):
inserir imobiliária é tarefa global do operador, fora do caminho de requisição.

`create-operator` cria (ou promove) o usuário operador e imprime o link de convite,
válido por 72 h — também enviado por e-mail quando há SMTP. `reset-totp` apaga o
autenticador de quem perdeu o celular e encerra as sessões; no próximo login a
pessoa cadastra um novo.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.adapters.factory import build_keyring, build_mailer
from app.core.audit import append_audit
from app.core.config import Settings, get_settings
from app.core.db import async_url, create_engine
from app.core.erasure_ledger import ErasureLedger
from app.core.erasure_ledger import parse as parse_ledger
from app.core.logging import configure_logging
from app.core.redis import create_redis
from app.core.rls import global_session, scoped_session_factory, tenant_session
from app.demo import (
    DemoError,
    convert_demo_listings,
    existing_tenant,
    seed_demo,
    seed_listing_demo,
)
from app.domain.institutional import (
    INFO_TOPICS,
    MAX_FIELD,
    InstitutionalProfile,
    profile_from,
)
from app.domain.modality import InvalidModalityError, labels, parse_list
from app.domain.render import brl
from app.importer.convert import Mode
from app.main import build_queue
from app.models import AppUser, Tenant
from app.onboarding import OnboardingError, create_tenant
from app.sales_demo import seed_sales_demos
from app.web.auth import AuthService
from app.workers.sales_demo_chat import DemoAccessError, SalesDemoChat
from app.workers.subject_rights import replay_erasures


class CliError(Exception):
    pass


@asynccontextmanager
async def auth_service() -> AsyncIterator[AuthService]:
    settings = get_settings()
    configure_logging("WARNING")
    engine, redis = create_engine(settings), create_redis(settings)
    try:
        yield AuthService(
            sessions=scoped_session_factory(engine),
            redis=redis,
            keyring=build_keyring(settings),
            mailer=build_mailer(settings),
            public_base_url=settings.public_base_url,
        )
    finally:
        await redis.aclose()
        await engine.dispose()


def _normalize(email: str) -> str:
    cleaned = email.strip().lower()
    if "@" not in cleaned or cleaned.startswith("@") or cleaned.endswith("@"):
        raise CliError(f"e-mail inválido: {email!r}")
    return cleaned


async def create_operator(service: AuthService, email: str, name: str) -> str:
    email = _normalize(email)
    async with global_session(service.db) as session:
        user = await session.scalar(select(AppUser).where(AppUser.email == email))
        if user is None:
            user = AppUser(email=email, display_name=name.strip() or email, is_operator=True)
            session.add(user)
            await session.flush()
        user.is_operator, user.is_active = True, True
    return await service.send_invite(user, None)


async def create_demo_link(service: AuthService, label: str, settings: Settings) -> str:
    """Link do kit de vendas sem passar pelo painel (revogável em /operador/demo)."""
    redis = create_redis(settings)
    try:
        chat = SalesDemoChat(sessions=service.db, redis=redis, queue=build_queue(redis, settings))
        token, _ = await chat.create_link(label, None)
    except DemoAccessError as exc:
        raise CliError(str(exc)) from exc
    finally:
        await redis.aclose()
    base = settings.public_base_url.rstrip("/")
    return (
        "Link da demonstração (aparece só agora; revogue em /operador/demo):\n"
        f"{base}/demo/entrar/{token}"
    )


async def reset_totp(service: AuthService, email: str) -> None:
    async with global_session(service.db) as session:
        user = await session.scalar(select(AppUser).where(AppUser.email == _normalize(email)))
        if user is None:
            raise CliError("usuário não encontrado")
        user.totp_secret_enc = None
        user_id = user.id
    await service.end_all_sessions(user_id)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    operator = commands.add_parser("create-operator", help="cria o operador e imprime o convite")
    operator.add_argument("--email", required=True)
    operator.add_argument("--name", default="Operador")
    tenant = commands.add_parser("create-tenant", help="cria a imobiliária e convida o gestor")
    tenant.add_argument("--name", required=True)
    tenant.add_argument("--gestor-email", required=True)
    tenant.add_argument("--gestor-name", default="Gestor")
    demo = commands.add_parser("seed-demo", help="cria ou renova a Imobiliária Demo Riviera")
    demo.add_argument("--phone-number-id", default=None, help="número de teste da Meta (opcional)")
    link = commands.add_parser("create-demo-link", help="cria um link do kit de demonstração")
    link.add_argument("--label", required=True, help="para quem é o link (sem telefone/e-mail)")
    replay = commands.add_parser(
        "replay-erasures", help="depois de restaurar um backup: reaplica o livro de eliminações"
    )
    replay.add_argument(
        "--merge-stdin", action="store_true",
        help="junta antes a cópia do livro recebida pela entrada padrão (ex.: a do backup)",
    )  # fmt: skip
    modal = commands.add_parser(
        "set-modalities", help="temporada, locação anual e/ou venda de uma imobiliária (D052)"
    )
    modal.add_argument("--slug", required=True, help="ex.: demo-rodrigues")
    modal.add_argument(
        "--modalities", required=True, help="separadas por vírgula: temporada,locacao_anual,venda"
    )
    convert = commands.add_parser(
        "convert-demo-listings",
        help="demonstração: imóveis só de temporada viram venda/locação anual (valores estimados)",
    )
    convert.add_argument("--slug", required=True, help="imobiliária is_demo, ex.: demo-rodrigues")
    convert.add_argument("--mode", choices=[m.value for m in Mode], default=Mode.HYBRID.value)
    convert.add_argument("--dry-run", action="store_true", help="só mostra o que mudaria")
    profile = commands.add_parser(
        "set-institutional-profile",
        help="endereço, horário, telefone, CRECI e região da imobiliária (D058); só muda o que "
        "for informado; texto vazio apaga o campo",
    )
    profile.add_argument("--slug", required=True, help="ex.: demo-rodrigues")
    for topic in INFO_TOPICS:
        profile.add_argument(f"--{topic.field.replace('_', '-')}", help=topic.label)
    totp = commands.add_parser("reset-totp", help="apaga o autenticador de um usuário")
    totp.add_argument("--email", required=True)
    return parser


async def provision_tenant(
    service: AuthService, ops_url: str, name: str, email: str, gestor: str
) -> str:
    engine = create_async_engine(async_url(ops_url), poolclass=NullPool)
    try:
        created = await create_tenant(
            async_sessionmaker(engine, expire_on_commit=False), service.db,
            name=name, gestor_email=email, gestor_name=gestor,
        )  # fmt: skip
    except OnboardingError as exc:
        raise CliError(str(exc)) from exc
    finally:
        await engine.dispose()
    async with global_session(service.db) as session:
        user = await session.get(AppUser, created.gestor_id)
    if user is None:  # pragma: no cover - acabou de ser criado
        raise CliError("gestor não encontrado")
    if created.gestor_has_password:
        await service.notify_added(user, name)
        return f"Imobiliária {name} criada ({created.slug}); o gestor já tinha conta e foi avisado."
    link = await service.send_invite(user, name)
    return f"Imobiliária {name} criada ({created.slug}). Convite do gestor (vale 72 h):\n{link}"


async def _seed_demo(service: AuthService, phone_number_id: str | None) -> str:
    ops_url = get_settings().database_ops_url
    if ops_url is None:
        raise CliError("rode no contêiner do scheduler (precisa de DATABASE_OPS_URL)")
    engine = create_async_engine(async_url(str(ops_url)), poolclass=NullPool)
    ops = async_sessionmaker(engine, expire_on_commit=False)
    try:
        result = await seed_demo(
            ops, service.db, service.keyring,
            now=datetime.now(UTC), phone_number_id=phone_number_id,
            access_token=os.environ.get("DEMO_WHATSAPP_TOKEN") or None,
        )  # fmt: skip
        sales = await seed_sales_demos(ops, service.db, service.keyring, now=datetime.now(UTC))
        listing = await seed_listing_demo(ops, service.db, now=datetime.now(UTC))
    except DemoError as exc:
        raise CliError(str(exc)) from exc
    finally:
        await engine.dispose()
    verb = "criada" if result.created else "renovada"
    phone = " com o número de teste" if result.phone_connected else " (sem número: só pelo painel)"
    lines = [
        f"Demo {verb}{phone}: planilha versão {result.snapshot_version} aprovada ({result.slug}).",
        *(f"Kit de vendas: {s.name} pronta (planilha versão {s.snapshot_version})." for s in sales),
        f"Venda e locação anual: {listing.slug} pronta "
        f"(planilha versão {listing.snapshot_version}).",
        "Links do kit de vendas: crie e revogue em /operador/demo.",
    ]
    return "\n".join(lines)


async def set_modalities(service: AuthService, slug: str, raw: str) -> str:
    """Mesmo efeito do painel (Configurações), registrado na trilha da imobiliária."""
    try:
        chosen = parse_list(raw)
    except InvalidModalityError as exc:
        raise CliError(f"{exc}; use temporada, locacao_anual e/ou venda") from exc
    if not chosen:
        raise CliError("informe ao menos uma modalidade: temporada, locacao_anual ou venda")
    tenant_id = await existing_tenant(service.db, slug.strip().lower())
    if tenant_id is None:
        raise CliError(f"imobiliária {slug!r} não encontrada")
    values = [m.value for m in chosen]
    async with tenant_session(service.db, tenant_id) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(modalities=values)
        )
        await append_audit(
            session, tenant_id=tenant_id, event_type="settings_changed",
            payload={"modalities": values, "via": "cli"},
        )  # fmt: skip
    return f"Modalidades de {slug}: {', '.join(labels(chosen))}."


async def set_institutional_profile(
    service: AuthService, slug: str, changes: dict[str, str | None]
) -> str:
    """Mesmo efeito do painel (Configurações, Perfil da imobiliária); idempotente: repetir o
    comando com os mesmos textos não muda nada."""
    tenant_id = await existing_tenant(service.db, slug.strip().lower())
    if tenant_id is None:
        raise CliError(f"imobiliária {slug!r} não encontrada")
    given = {k: v for k, v in changes.items() if v is not None}
    if not given:
        raise CliError('informe ao menos um campo, ex.: --office-address "Rua X, 10 - Centro"')
    async with tenant_session(service.db, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        current = profile_from(tenant.institutional_profile if tenant else None)
        try:
            profile = InstitutionalProfile.model_validate({**current, **given})
        except ValidationError as exc:
            raise CliError(f"cada campo aceita até {MAX_FIELD} caracteres") from exc
        stored = profile.stored()
        if stored != current:
            await session.execute(
                update(Tenant).where(Tenant.id == tenant_id).values(institutional_profile=stored)
            )
            await append_audit(
                session, tenant_id=tenant_id, event_type="settings_changed",
                payload={"institutional_profile": sorted(stored), "via": "cli"},
            )  # fmt: skip
    lines = [f"{t.label}: {stored.get(t.field, '—')}" for t in INFO_TOPICS]
    return "\n".join([f"Perfil de {slug}:", *lines])


def _money(cents: int | None) -> str:
    return brl(cents) if cents is not None else "—"


async def convert_listings(
    service: AuthService, slug: str, mode: str, *, dry_run: bool, now: datetime | None = None
) -> str:
    try:
        result = await convert_demo_listings(
            service.db, slug.strip().lower(), mode=Mode(mode), now=now or datetime.now(UTC),
            dry_run=dry_run,
        )  # fmt: skip
    except DemoError as exc:
        raise CliError(str(exc)) from exc
    if not result.changed:
        return f"{slug}: nada a converter ({result.total} imóveis já têm venda ou locação anual)."
    head = (
        f"{slug}: {len(result.changed)} de {result.total} imóveis "
        + ("seriam convertidos (ensaio, nada gravado)." if dry_run else
           f"convertidos: planilha versão {result.snapshot_version} aprovada.")
    )  # fmt: skip
    examples = [
        f"  {c.after.code} · {c.after.title} · {', '.join(labels(c.after.modalities))} · "
        f"{c.after.property_type} · venda {_money(c.after.sale_price_cents)} · aluguel "
        f"{_money(c.after.monthly_rent_cents)}/mês · cond. {_money(c.after.condo_fee_cents)} · "
        f"IPTU {_money(c.after.iptu_cents)}/mês"
        for c in result.changed[:3]
    ]
    return "\n".join([head, "Exemplos:", *examples])


async def _admin(service: AuthService, args: argparse.Namespace) -> str:
    if args.command == "convert-demo-listings":
        return await convert_listings(service, args.slug, args.mode, dry_run=args.dry_run)
    if args.command == "set-modalities":
        return await set_modalities(service, args.slug, args.modalities)
    if args.command == "set-institutional-profile":
        changes = {t.field: getattr(args, t.field) for t in INFO_TOPICS}
        return await set_institutional_profile(service, args.slug, changes)
    link = await create_operator(service, args.email, args.name)
    return f"Operador pronto. Convite (vale 72 h):\n{link}"


async def _run(args: argparse.Namespace) -> str:
    async with auth_service() as service:
        if args.command == "create-tenant":
            ops_url = get_settings().database_ops_url
            if ops_url is None:
                raise CliError("rode no contêiner do scheduler (precisa de DATABASE_OPS_URL)")
            return await provision_tenant(
                service, str(ops_url), args.name, args.gestor_email, args.gestor_name
            )
        if args.command == "seed-demo":
            return await _seed_demo(service, args.phone_number_id)
        if args.command == "create-demo-link":
            return await create_demo_link(service, args.label, get_settings())
        if args.command == "replay-erasures":
            ledger = ErasureLedger(get_settings().erasure_ledger_path)
            if ledger.path is None:
                raise CliError("ERASURE_LEDGER_PATH não configurado")
            added = 0
            if args.merge_stdin:
                added = await ledger.merge(parse_ledger(sys.stdin.read()))
            count = await replay_erasures(service.db, ledger)
            return (
                f"Livro de eliminações reaplicado: {count} titular(es) apagado(s) de novo"
                f" ({added} exclusão(ões) vieram da outra cópia)."
            )
        if args.command in {
            "set-modalities", "create-operator", "convert-demo-listings",
            "set-institutional-profile",
        }:  # fmt: skip
            return await _admin(service, args)
        await reset_totp(service, args.email)
        return "Autenticador apagado; no próximo login a pessoa cadastra um novo."


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        print(asyncio.run(_run(args)))  # noqa: T201 - saída do comando
    except CliError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
