"""Comandos de administração (rodam dentro do contêiner `app`).

    python -m app.cli create-operator --email ana@exemplo.com --name "Ana"
    python -m app.cli reset-totp --email ana@exemplo.com
    python -m app.cli create-tenant --name "Imobiliária Sol" --gestor-email gestor@sol.com
    python -m app.cli seed-demo [--phone-number-id 1234]   # token em DEMO_WHATSAPP_TOKEN
    python -m app.cli set-modalities --slug demo-rodrigues --modalities locacao_anual,venda
    python -m app.cli convert-demo-listings --slug demo-rodrigues [--mode hybrid] [--dry-run]
    python -m app.cli set-institutional-profile --slug demo-rodrigues \
        --office-address "..." --business-hours "..." --service-region "..."
    python -m app.cli provision-demo --operator-email op@exemplo.com --email gestor@x.com \
        --catalog imoveis.xlsx|feed.xml|https://... [--profile perfil.json] [--name "..."] \
        [--modalities venda,locacao_anual] [--demo-days 7] [--demo-mode cliente] \
        [--demo-limit 200] [--dry-run] [--json]
    python -m app.cli verify-audit-chain [--tenant-id UUID] [--json]   # saída 0 íntegra, 1 quebrada
    python -m app.cli definir-teto-custo --slug demo-rodrigues --teto 150.00   # "" remove o teto
    python -m app.cli definir-ficha-web --slug demo-rodrigues --modo galeria   # off | galeria_chat
    python -m app.cli sync-catalog --slug demo-rodrigues [--dry-run] [--force] [--reason "..."]
    python -m app.cli feed-push --slug demo-rodrigues --url https://feed.example.com/x.xml

`create-tenant` e `seed-demo` precisam de `DATABASE_OPS_URL` (só no contêiner do scheduler):
inserir imobiliária é tarefa global do operador, fora do caminho de requisição.

`verify-audit-chain` recalcula fora do banco a corrente de hash do `audit_log` (D121). Sem
`--tenant-id` confere todas as imobiliárias e precisa de `DATABASE_OPS_URL`; com ele, basta o
papel da aplicação (RLS da imobiliária). Não imprime payload nem pessoa: só `seq`, motivo e
o rótulo do ator (gestor, operador ou sistema).

`create-operator` cria (ou promove) o usuário operador e imprime o link de convite,
válido por 72 h — também enviado por e-mail quando há SMTP. `reset-totp` apaga o
autenticador de quem perdeu o celular e encerra as sessões; no próximo login a
pessoa cadastra um novo.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app import provisioning as prov
from app.adapters.factory import build_keyring, build_mailer
from app.adapters.feed_fetch import FeedFetcher, HttpFeedFetcher
from app.core.audit import append_audit
from app.core.config import TIMEZONE, get_settings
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
from app.domain import test_drive as td
from app.domain.audit_integrity import ChainReport
from app.domain.ficha_web import ModoFicha
from app.domain.institutional import (
    INFO_TOPICS,
    MAX_FIELD,
    InstitutionalProfile,
    profile_from,
)
from app.domain.modality import InvalidModalityError, labels, parse_list
from app.domain.render import brl
from app.importer.convert import Mode
from app.importer.vrsync_engine import (
    DEFAULT_CONNECTOR_ID,
    sincronizar_catalogo,
)
from app.models import AppUser, Tenant
from app.models.comercial import TenantMode
from app.models.sync import SyncSource
from app.onboarding import OnboardingError, create_tenant
from app.web.auth import AuthService
from app.workers import audit_integrity, kit_fisico
from app.workers.checkout import ler_referencia
from app.workers.comercial import carregar_catalogo
from app.workers.decision_ledger import DecisionLedgerWriter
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


async def reset_totp(service: AuthService, email: str) -> None:
    async with global_session(service.db) as session:
        user = await session.scalar(select(AppUser).where(AppUser.email == _normalize(email)))
        if user is None:
            raise CliError("usuário não encontrado")
        user.totp_secret_enc = None
        user_id = user.id
    await service.end_all_sessions(user_id)


RESPONSAVEL_MAX = 80
TETO_MAXIMO = Decimal("10000000000")  # NUMERIC(12,2)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    operator = commands.add_parser(
        "create-operator", help="cria o operador e imprime o convite", allow_abbrev=False
    )
    operator.add_argument("--email", required=True)
    operator.add_argument("--name", default="Operador")
    tenant = commands.add_parser(
        "create-tenant", help="cria a imobiliária e convida o gestor", allow_abbrev=False
    )
    tenant.add_argument("--name", required=True)
    tenant.add_argument("--gestor-email", required=True)
    tenant.add_argument("--gestor-name", default="Gestor")
    demo = commands.add_parser(
        "seed-demo", help="cria ou renova a Imobiliária Demo Riviera", allow_abbrev=False
    )
    demo.add_argument("--phone-number-id", default=None, help="número de teste da Meta (opcional)")
    replay = commands.add_parser(
        "replay-erasures",
        help="depois de restaurar um backup: reaplica o livro de eliminações",
        allow_abbrev=False,
    )
    replay.add_argument(
        "--merge-stdin", action="store_true",
        help="junta antes a cópia do livro recebida pela entrada padrão (ex.: a do backup)",
    )  # fmt: skip
    modal = commands.add_parser(
        "set-modalities",
        help="temporada, locação anual e/ou venda de uma imobiliária (D052)",
        allow_abbrev=False,
    )
    modal.add_argument("--slug", required=True, help="ex.: demo-rodrigues")
    modal.add_argument(
        "--modalities", required=True, help="separadas por vírgula: temporada,locacao_anual,venda"
    )
    convert = commands.add_parser(
        "convert-demo-listings",
        help="demonstração: imóveis só de temporada viram venda/locação anual (valores estimados)",
        allow_abbrev=False,
    )
    convert.add_argument("--slug", required=True, help="imobiliária is_demo, ex.: demo-rodrigues")
    convert.add_argument("--mode", choices=[m.value for m in Mode], default=Mode.HYBRID.value)
    convert.add_argument("--dry-run", action="store_true", help="só mostra o que mudaria")
    profile = commands.add_parser(
        "set-institutional-profile",
        help="endereço, horário, telefone, CRECI e região da imobiliária (D058); só muda o que "
        "for informado; texto vazio apaga o campo",
        allow_abbrev=False,
    )
    profile.add_argument("--slug", required=True, help="ex.: demo-rodrigues")
    for topic in INFO_TOPICS:
        profile.add_argument(f"--{topic.field.replace('_', '-')}", help=topic.label)
    totp = commands.add_parser(
        "reset-totp",
        help="apaga o autenticador de um usuário",
        allow_abbrev=False,
    )
    totp.add_argument("--email", required=True)
    chain = commands.add_parser(
        "verify-audit-chain",
        help="confere a corrente de hash do audit_log (saída 1 se quebrada)",
        allow_abbrev=False,
    )
    chain.add_argument("--tenant-id", type=uuid.UUID, default=None, help="só esta imobiliária")
    chain.add_argument("--json", action="store_true", help="diagnóstico em JSON")
    sync = commands.add_parser(
        "sync-catalog",
        help="Fase N+2: roda UM ciclo de sincronização do catálogo VRSync (btv-sync); saída JSON",
        allow_abbrev=False,
    )
    sync.add_argument("--slug", required=True, help="imobiliária dona da fonte")
    sync.add_argument("--connector", default=DEFAULT_CONNECTOR_ID, help="id da fonte configurada")
    sync.add_argument("--dry-run", action="store_true", help="só decide; nada grava")
    sync.add_argument(
        "--force", action="store_true", help="override humano do disjuntor (auditável)"
    )
    sync.add_argument(
        "--reason", default=None,
        help="motivo do override, gravado junto da decisão do ciclo",
    )  # fmt: skip
    sync.add_argument(
        "--actor", default=None,
        help="quem autoriza o override (auditável), gravado junto da decisão",
    )  # fmt: skip
    push = commands.add_parser(
        "feed-push",
        help="cadastra/atualiza o endereço do feed VRSync de uma imobiliária (sem credenciais)",
        allow_abbrev=False,
    )
    push.add_argument("--slug", required=True)
    push.add_argument("--url", required=True, help="URL HTTPS pública do feed XML")
    push.add_argument("--connector", default=DEFAULT_CONNECTOR_ID)
    _commercial_parser(commands)
    _provision_parser(commands)
    return parser


def _commercial_parser(commands: Any) -> None:
    mode = commands.add_parser(
        "set-commercial-mode",
        help="D130: liga/desliga o atendimento comercial (Tenant Zero) de uma imobiliária; "
        "roda com DATABASE_OPS_URL (só o operador muda o modo)",
        allow_abbrev=False,
    )
    mode.add_argument("--slug", required=True)
    mode.add_argument("--mode", required=True, choices=[m.value for m in TenantMode])
    mode.add_argument(
        "--responsavel", default=None,
        help="nome do responsável citado nas respostas comerciais (vazio apaga)",
    )  # fmt: skip
    plano = commands.add_parser(
        "ativar-plano",
        help="D131: grava o plano contratado (pago) e cria o pedido do Kit Físico; roda com "
        "DATABASE_OPS_URL (só o operador grava o plano). Test-drive é recusado.",
        allow_abbrev=False,
    )
    plano.add_argument("--slug", required=True)
    plano.add_argument("--plano", required=True, choices=["basico", "carro_chefe", "escala"])
    plano.add_argument(
        "--checkout", default=None,
        help="referência da cobrança paga no Tenant Zero ({tenant}.{pedido}), para a trilha",
    )  # fmt: skip
    teto = commands.add_parser(
        "definir-teto-custo",
        help="D135: teto mensal de custo do LLM em reais (ex.: 150.00; vazio remove); roda com "
        "DATABASE_OPS_URL (a aplicação não tem GRANT na coluna)",
        allow_abbrev=False,
    )
    teto.add_argument("--slug", required=True)
    teto.add_argument("--teto", required=True)
    ficha = commands.add_parser(
        "definir-ficha-web",
        help="D137: modo da Ficha Web (off, galeria, galeria_chat); roda com DATABASE_OPS_URL "
        "(a aplicação não tem GRANT na coluna)",
        allow_abbrev=False,
    )
    ficha.add_argument("--slug", required=True)
    ficha.add_argument("--modo", required=True, choices=[m.value for m in ModoFicha])


def _provision_parser(commands: Any) -> None:
    provision = commands.add_parser(
        "provision-demo",
        help="imobiliária pronta para test-drive em um comando (D119): perfil, catálogo "
        "aprovado e link",
        allow_abbrev=False,
    )
    provision.add_argument("--operator-email", required=True, help="operador que emite o link")
    provision.add_argument("--email", required=True, help="e-mail do gestor (recebe o convite)")
    provision.add_argument("--catalog", required=True, help=".xlsx, .xml VRSync ou link https://")
    provision.add_argument("--name", default=None, help="padrão: razao_social do perfil")
    provision.add_argument("--profile", type=Path, default=None, help="JSON de perfil")
    provision.add_argument("--modalities", default=None, help="padrão: as do catálogo")
    provision.add_argument(
        "--demo-days", type=int, default=7, choices=sorted(prov.DAYS_TO_VALIDITY)
    )
    provision.add_argument(
        "--demo-mode", default=td.Mode.CLIENTE.value, choices=[m.value for m in td.Mode]
    )
    provision.add_argument("--demo-limit", type=int, default=td.DEFAULT_MESSAGES)
    provision.add_argument("--dry-run", action="store_true", help="só o plano; não grava nada")
    provision.add_argument("--json", action="store_true", help="saída em JSON")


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
        listing = await seed_listing_demo(ops, service.db, now=datetime.now(UTC))
    except DemoError as exc:
        raise CliError(str(exc)) from exc
    finally:
        await engine.dispose()
    verb = "criada" if result.created else "renovada"
    phone = " com o número de teste" if result.phone_connected else " (sem número: só pelo painel)"
    lines = [
        f"Demo {verb}{phone}: planilha versão {result.snapshot_version} aprovada ({result.slug}).",
        f"Venda e locação anual: {listing.slug} pronta "
        f"(planilha versão {listing.snapshot_version}).",
        "Test-drive por link: crie e revogue em /operador/demo.",
    ]
    return "\n".join(lines)


async def set_commercial_mode(
    service: AuthService, ops_url: str, slug: str, mode: str, responsavel: str | None
) -> str:
    """D130: o modo só muda aqui, com o papel de operações (a aplicação não tem GRANT na
    coluna `tenant_mode`), e fica na trilha da imobiliária."""
    tenant_id = await existing_tenant(service.db, slug.strip().lower())
    if tenant_id is None:
        raise CliError(f"imobiliária {slug!r} não encontrada")
    values: dict[str, Any] = {"tenant_mode": TenantMode(mode).value}
    if responsavel is not None:
        nome = " ".join(responsavel.split())
        if len(nome) > RESPONSAVEL_MAX:
            raise CliError(f"nome do responsável com mais de {RESPONSAVEL_MAX} caracteres")
        values["responsavel_nome"] = nome or None
    engine = create_async_engine(async_url(ops_url), poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(update(Tenant).where(Tenant.id == tenant_id).values(**values))
    finally:
        await engine.dispose()
    async with tenant_session(service.db, tenant_id) as session:
        await append_audit(
            session, tenant_id=tenant_id, event_type="settings_changed",
            payload={"tenant_mode": values["tenant_mode"], "via": "cli",
                     "responsavel_alterado": responsavel is not None},
        )  # fmt: skip
    return f"Modo de {slug}: {values['tenant_mode']}."


def parse_teto(raw: str) -> Decimal | None:
    """`150`, `150.00` ou `150,00` → Decimal com 2 casas; vazio → sem teto."""
    texto = raw.strip().replace(",", ".")
    if not texto:
        return None
    try:
        valor = Decimal(texto)
    except InvalidOperation as exc:
        raise CliError(f"teto inválido: {raw!r} (use reais, ex.: 150.00)") from exc
    if not valor.is_finite() or valor <= 0 or valor >= TETO_MAXIMO:
        raise CliError(f"teto fora da faixa: use um valor entre 0,01 e {TETO_MAXIMO - 1}")
    return valor.quantize(Decimal("0.01"))


async def definir_teto_custo(service: AuthService, ops_url: str, slug: str, raw: str) -> str:
    """D135: o teto só muda aqui, com o papel de operações, e fica na trilha da imobiliária."""
    teto = parse_teto(raw)
    tenant_id = await existing_tenant(service.db, slug.strip().lower())
    if tenant_id is None:
        raise CliError(f"imobiliária {slug!r} não encontrada")
    engine = create_async_engine(async_url(ops_url), poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                update(Tenant).where(Tenant.id == tenant_id).values(cost_cap_monthly_brl=teto)
            )
    finally:
        await engine.dispose()
    async with tenant_session(service.db, tenant_id) as session:
        await append_audit(
            session, tenant_id=tenant_id, event_type="settings_changed",
            payload={"cost_cap_monthly_brl": None if teto is None else str(teto), "via": "cli"},
        )  # fmt: skip
    if teto is None:
        return f"Teto de custo de {slug}: removido (sem limite)."
    return f"Teto de custo de {slug}: R$ {teto} por mês."


async def definir_ficha_web(service: AuthService, ops_url: str, slug: str, raw: str) -> str:
    """D137: o modo da Ficha Web só muda aqui, com o papel de operações, e vai à trilha."""
    try:
        modo = ModoFicha(raw.strip().lower())
    except ValueError as exc:
        raise CliError(f"modo inválido: {raw!r} (use off, galeria ou galeria_chat)") from exc
    tenant_id = await existing_tenant(service.db, slug.strip().lower())
    if tenant_id is None:
        raise CliError(f"imobiliária {slug!r} não encontrada")
    engine = create_async_engine(async_url(ops_url), poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                update(Tenant).where(Tenant.id == tenant_id).values(ficha_web=modo.value)
            )
    finally:
        await engine.dispose()
    async with tenant_session(service.db, tenant_id) as session:
        await append_audit(
            session, tenant_id=tenant_id, event_type="settings_changed",
            payload={"ficha_web": modo.value, "via": "cli"},
        )  # fmt: skip
    return f"Ficha Web de {slug}: {modo.value}."


async def ativar_plano(
    service: AuthService, ops_url: str, slug: str, plano: str, checkout_ref: str | None,
    *, now: datetime | None = None, livro: bool = False,
) -> str:  # fmt: skip
    """D131: o plano só é gravado aqui, com o papel de operações (a aplicação não tem GRANT na
    coluna `plano_tier`). Cria o rascunho do Kit Físico com a cota do plano e o envelope."""
    if checkout_ref is not None and ler_referencia(checkout_ref) is None:
        raise CliError("referência de cobrança inválida; use {tenant}.{pedido}")
    tenant_id = await existing_tenant(service.db, slug.strip().lower())
    if tenant_id is None:
        raise CliError(f"imobiliária {slug!r} não encontrada")
    async with tenant_session(service.db, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        if tenant is not None and tenant.is_demo:
            raise CliError("imobiliária em test-drive não recebe plano nem Kit Físico")
    engine = create_async_engine(async_url(ops_url), poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                update(Tenant).where(Tenant.id == tenant_id).values(plano_tier=plano)
            )
    finally:
        await engine.dispose()
    momento = now or datetime.now(UTC)
    async with tenant_session(service.db, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        if tenant is None:
            raise CliError(f"imobiliária {slug!r} não encontrada")
        pedido = await kit_fisico.criar_pedido_do_plano(
            session, tenant, carregar_catalogo(), now=momento
        )
        await append_audit(
            session, tenant_id=tenant_id, event_type="settings_changed",
            payload={"plano_tier": plano, "via": "cli", "checkout": checkout_ref,
                     "kit_pedido": str(pedido.id) if pedido else None},
        )  # fmt: skip
    if pedido is None:
        return f"Plano de {slug}: {plano} (sem Kit Físico)."
    if livro:
        await kit_fisico.registrar_pedido(DecisionLedgerWriter(service.db), tenant_id, momento)
    return f"Plano de {slug}: {plano}; Kit Físico com cota de {pedido.cota_total} adesivos."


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


def provision_request(args: argparse.Namespace) -> prov.Request:
    return prov.Request(
        name=args.name, gestor_email=args.email, operator_email=args.operator_email,
        catalog=args.catalog, profile=args.profile, modalities=args.modalities,
        demo_days=args.demo_days, demo_mode=args.demo_mode, demo_limit=args.demo_limit,
    )  # fmt: skip


async def provision_demo(
    service: AuthService, request: prov.Request, *, dry_run: bool, as_json: bool,
    limits: prov.Limits, fetcher: FeedFetcher | None = None, now: datetime | None = None,
) -> str:  # fmt: skip
    """Plano (sempre) e, sem `dry_run`, a execução numa transação (D119)."""
    moment = now or datetime.now(UTC)
    try:
        plan = await prov.plan(
            request, app=service.db, now=moment, limits=limits,
            fetcher=fetcher or HttpFeedFetcher(max_bytes=limits.max_feed_bytes),
        )  # fmt: skip
        done = (
            None
            if dry_run
            else await prov.execute(plan, app=service.db, now=moment, invite=service.invite_link)
        )
    except prov.ProvisionError as exc:
        raise CliError(str(exc)) from None
    if done is not None:
        await service.mail_invite(plan.gestor_email, "Gestor", done.invite, plan.name)
    return _provision_output(plan, done, service.base_url, as_json=as_json)


def _provision_output(
    plan: prov.Plan, done: prov.Provisioned | None, base_url: str, *, as_json: bool
) -> str:
    result: dict[str, Any] = {"ensaio": done is None, "plano": plan.to_json()}
    if done is not None:
        result["resultado"] = {
            "tenant_id": str(done.tenant_id), "slug": done.slug, "situacao": "onboarding",
            "versao_planilha": done.snapshot_version, "convite_gestor": done.invite,
            "test_drive": {
                "link_id": str(done.link_id),
                "url": f"{base_url.rstrip('/')}/demo/entrar/{done.token}",
                "vence_em": done.expires_at.isoformat(), "modo": plan.link.mode.value,
            },
        }  # fmt: skip
    if as_json:
        return json.dumps(result, ensure_ascii=False, indent=2)
    head = ["ENSAIO (--dry-run): nada foi gravado." if done is None else "Pronto."]
    lines = head + prov.describe(plan)
    if done is not None:
        out = result["resultado"]
        lines += [
            f"Tenant ID: {done.tenant_id} ({done.slug}) · planilha versão {done.snapshot_version}",
            f"Convite do gestor (vale 72 h): {done.invite}",
            f"Link do test-drive (vence {local(done.expires_at)}, modo {plan.link.mode.value}):",
            out["test_drive"]["url"],
        ]
    return "\n".join(lines)


def local(moment: datetime) -> str:
    return moment.astimezone(TIMEZONE).strftime("%d/%m/%Y %H:%M")


async def _ops(service: AuthService, args: argparse.Namespace) -> str:
    """Comandos que gravam colunas sem GRANT para a aplicação: só com o papel de operações."""
    settings = get_settings()
    if settings.database_ops_url is None:
        raise CliError("rode no contêiner do scheduler (precisa de DATABASE_OPS_URL)")
    ops_url = str(settings.database_ops_url)
    if args.command == "set-commercial-mode":
        return await set_commercial_mode(service, ops_url, args.slug, args.mode, args.responsavel)
    if args.command == "definir-teto-custo":
        return await definir_teto_custo(service, ops_url, args.slug, args.teto)
    if args.command == "definir-ficha-web":
        return await definir_ficha_web(service, ops_url, args.slug, args.modo)
    if args.command == "ativar-plano":
        return await ativar_plano(
            service, ops_url, args.slug, args.plano, args.checkout,
            livro=settings.decision_ledger_enabled,
        )  # fmt: skip
    raise ValueError(f"Comando desconhecido: {args.command}")


async def _admin(service: AuthService, args: argparse.Namespace) -> str:
    if args.command == "sync-catalog":
        return await sync_catalog_cli(
            service,
            args.slug,
            args.connector,
            dry_run=args.dry_run,
            force=args.force,
            reason=args.reason,
            actor=args.actor,
        )  # fmt: skip
    if args.command == "feed-push":
        return await feed_push_cli(service, args.slug, args.url, args.connector)
    if args.command in {
        "set-commercial-mode",
        "ativar-plano",
        "definir-teto-custo",
        "definir-ficha-web",
    }:
        return await _ops(service, args)
    if args.command == "convert-demo-listings":
        return await convert_listings(service, args.slug, args.mode, dry_run=args.dry_run)
    if args.command == "set-modalities":
        return await set_modalities(service, args.slug, args.modalities)
    if args.command == "set-institutional-profile":
        changes = {t.field: getattr(args, t.field) for t in INFO_TOPICS}
        return await set_institutional_profile(service, args.slug, changes)
    if args.command == "create-operator":
        link = await create_operator(service, args.email, args.name)
        return f"Operador pronto. Convite (vale 72 h):\n{link}"
    raise ValueError(f"Comando desconhecido: {args.command}")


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
        if args.command == "provision-demo":
            settings = get_settings()
            return await provision_demo(
                service, provision_request(args), dry_run=args.dry_run, as_json=args.json,
                limits=prov.Limits(
                    settings.importer_max_properties, settings.importer_max_feed_bytes
                ),
            )  # fmt: skip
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
            "set-institutional-profile", "set-commercial-mode", "ativar-plano",
            "definir-teto-custo", "definir-ficha-web", "sync-catalog", "feed-push",
        }:  # fmt: skip
            return await _admin(service, args)
        if args.command == "reset-totp":
            await reset_totp(service, args.email)
            return "Autenticador apagado; no próximo login a pessoa cadastra um novo."
        raise ValueError(f"Comando desconhecido: {args.command}")


async def _slug_para_tenant(service: AuthService, slug: str) -> uuid.UUID:
    """Resolve a imobiliária numa sessão de OPERAÇÃO.

    A busca por slug é administrativa: a sessão de aplicação, sob RLS, enxerga apenas o
    próprio tenant — nunca este slug "de fora". Exige DATABASE_OPS_URL como os demais
    comandos administrativos.
    """
    settings = get_settings()
    if settings.database_ops_url is None:
        raise CliError("rode no contêiner do scheduler (precisa de DATABASE_OPS_URL)")
    engine = create_async_engine(async_url(str(settings.database_ops_url)), poolclass=NullPool)
    try:
        maker = async_sessionmaker(engine, expire_on_commit=False)
        tenant_id = await existing_tenant(maker, slug.strip().lower())
        if tenant_id is None:
            raise CliError(f"imobiliária {slug!r} não encontrada")
        return tenant_id
    finally:
        await engine.dispose()


async def sync_catalog_cli(
    service: AuthService,
    slug: str,
    connector_id: str,
    *,
    dry_run: bool = False,
    force: bool = False,
    reason: str | None = None,
    actor: str | None = None,
) -> str:
    """UM ciclo de sincronização do catálogo VRSync (Fase N+2); saída JSON."""
    if force and (not reason or not actor):
        raise CliError(
            "--force exige motivo (--reason) e ator (--actor) para a trilha de auditoria (S4)"
        )
    tenant_id = await _slug_para_tenant(service, slug)
    resultado = await sincronizar_catalogo(
        service.db,
        tenant_id,
        connector_id=connector_id,
        dry_run=dry_run,
        force=force,
        reason=reason,
        actor_id=actor,
    )  # fmt: skip
    return json.dumps(resultado, ensure_ascii=False, indent=2)


async def feed_push_cli(service: AuthService, slug: str, url: str, connector_id: str) -> str:
    """Cria/atualiza a fonte de feed da imobiliária (URL pública HTTPS, sem credenciais)."""
    tenant_id = await _slug_para_tenant(service, slug)
    async with tenant_session(service.db, tenant_id) as session:
        row = await session.get(SyncSource, (tenant_id, connector_id, "catalog"))
        criado = row is None
        if row is None:
            row = SyncSource(
                tenant_id=tenant_id,
                connector_id=connector_id,
                sync_domain="catalog",
                source_kind="xml_feed",
                feed_url=url,
            )
            session.add(row)
        else:
            row.feed_url = url
        await session.flush()
    return json.dumps(
        {
            "criado": criado,
            "connector_id": connector_id,
            "dominio": "catalog",
            "origem": "xml_feed",
        },
        ensure_ascii=False,
        indent=2,
    )  # fmt: skip


async def verify_audit_chain(tenant_id: uuid.UUID | None) -> ChainReport:
    """Com `--tenant-id`, sessão RLS da imobiliária; sem ele, papel de operações (todas)."""
    settings = get_settings()
    if tenant_id is not None:
        engine = create_engine(settings)
        try:
            async with tenant_session(scoped_session_factory(engine), tenant_id) as session:
                return await audit_integrity.verify(session, [tenant_id])
        finally:
            await engine.dispose()
    if settings.database_ops_url is None:
        raise CliError("sem --tenant-id, rode no contêiner do scheduler (DATABASE_OPS_URL)")
    ops = create_async_engine(async_url(str(settings.database_ops_url)), poolclass=NullPool)
    try:
        async with async_sessionmaker(ops)() as session, session.begin():
            return await audit_integrity.verify(session, await audit_integrity.tenant_ids(session))
    finally:
        await ops.dispose()


def chain_output(report: ChainReport, *, as_json: bool) -> str:
    if as_json:
        return json.dumps(report.as_dict(), ensure_ascii=False, indent=2)
    head = (
        f"Corrente {'íntegra' if report.ok else 'QUEBRADA'}: {report.total_checked} evento(s) "
        f"em {report.tenants_checked} imobiliária(s) conferido(s)."
    )
    lines = [
        f"  imobiliária {b.tenant_id} seq {b.seq}: {b.reason} (ator: {b.actor})"
        for b in report.broken_links
    ]
    return "\n".join([head, *lines])


def _verify_chain_main(args: argparse.Namespace) -> int:
    configure_logging("WARNING")
    report = asyncio.run(verify_audit_chain(args.tenant_id))
    print(chain_output(report, as_json=args.json))  # noqa: T201 - saída do comando
    return 0 if report.ok else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "verify-audit-chain":
            return _verify_chain_main(args)
        print(asyncio.run(_run(args)))  # noqa: T201 - saída do comando
    except CliError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
