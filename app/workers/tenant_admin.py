"""Gestão de imobiliárias pelo operador no painel (D084).

Tudo com o papel da aplicação (sem BYPASSRLS): criar usa a política `tenant_operator_insert`;
o resto roda com o contexto da imobiliária (`tenant_session`) e o id do operador na sessão, e a
trava `tenant_suspension_guard` do banco recusa entrar ou sair da suspensão sem operador. Cada
ação vai para a trilha imutável da imobiliária com o id do operador, sem e-mail nem telefone.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.audit import append_audit
from app.core.crypto import Keyring
from app.core.logging import get_logger
from app.core.rls import global_session, tenant_session
from app.domain import tenant_admin
from app.domain.lifecycle import ARCHIVED, SUSPENDED
from app.models import AppUser, Tenant, TenantMember, TenantRoute, WhatsAppAccount
from app.models.enums import MemberRole
from app.onboarding import OnboardingError, create_tenant
from app.web.auth import AuthService
from app.workers.channel import seal_token

log = get_logger(__name__)
AdminError = tenant_admin.AdminError


@dataclass(frozen=True)
class InviteResult:
    """`link` só quando a pessoa ainda não tem senha (convite novo, vale 72 h)."""

    link: str | None
    email_known: bool
    replaced: int = 0


@dataclass(frozen=True)
class Created:
    tenant_id: uuid.UUID
    slug: str
    invite: InviteResult


async def _tenant(session: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    tenant = await session.get(Tenant, tenant_id, with_for_update=True)
    if tenant is None:
        raise AdminError("imobiliária não encontrada")
    return tenant


async def create(
    sessions: async_sessionmaker[AsyncSession],
    auth: AuthService,
    operator_id: uuid.UUID,
    *,
    name: str,
    gestor_email: str,
    gestor_name: str,
    modalities: list[str],
) -> Created:
    name, email = tenant_admin.clean_name(name), tenant_admin.clean_email(gestor_email)
    chosen = tenant_admin.clean_modalities(modalities)
    try:
        new = await create_tenant(
            None, sessions, name=name, gestor_email=email, gestor_name=gestor_name,
            operator_id=operator_id, modalities=chosen,
        )  # fmt: skip
    except OnboardingError as exc:
        raise AdminError(str(exc)) from exc
    invite = await _send(sessions, auth, new.gestor_id, name)
    log.info("imobiliaria_criada_pelo_painel", tenant_id=str(new.tenant_id))
    return Created(new.tenant_id, new.slug, invite)


async def _send(
    sessions: async_sessionmaker[AsyncSession], auth: AuthService, user_id: uuid.UUID, name: str
) -> InviteResult:
    async with global_session(sessions) as session:
        user = await session.get(AppUser, user_id)
    if user is None:  # pragma: no cover - acabou de ser criado ou lido
        raise AdminError("gestor não encontrado")
    if user.password_hash:
        await auth.notify_added(user, name)
        return InviteResult(None, email_known=True)
    return InviteResult(await auth.send_invite(user, name), email_known=False)


async def invite_gestor(
    sessions: async_sessionmaker[AsyncSession],
    auth: AuthService,
    operator_id: uuid.UUID,
    tenant_id: uuid.UUID,
    *,
    email: str,
    name: str,
) -> InviteResult:
    """Reenvia o convite (e-mail que já é da equipe) ou troca o gestor convidado (e-mail novo).
    Na troca, sai o vínculo de quem foi convidado e ainda não criou a senha; gestor já ativo fica
    (quem tira alguém da equipe é a própria imobiliária, na tela Equipe)."""
    email = tenant_admin.clean_email(email)
    async with global_session(sessions) as session:
        user = await session.scalar(select(AppUser).where(AppUser.email == email))
        if user is None:
            user = AppUser(email=email, display_name=name.strip() or email)
            session.add(user)
            await session.flush()
        user_id = user.id
    async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
        tenant = await _tenant(session, tenant_id)
        member = await session.scalar(select(TenantMember).where(TenantMember.user_id == user_id))
        replaced = 0
        if member is None:  # e-mail novo na equipe: é troca do convite pendente
            replaced = await _replace_pending_gestores(session, keep=user_id)
            session.add(TenantMember(tenant_id=tenant_id, user_id=user_id,
                                     role=MemberRole.GESTOR))  # fmt: skip
        elif member.role != MemberRole.GESTOR:
            member.role = MemberRole.GESTOR
        await append_audit(
            session, tenant_id=tenant_id, event_type="gestor_invited",
            payload={"by": str(operator_id), "user_id": str(user_id),
                     "pending_removed": replaced},
        )  # fmt: skip
        tenant_name = tenant.name
    result = await _send(sessions, auth, user_id, tenant_name)
    return InviteResult(result.link, result.email_known, replaced)


async def _replace_pending_gestores(session: AsyncSession, *, keep: uuid.UUID) -> int:
    pending = list(await session.scalars(
        select(TenantMember.id)
        .join(AppUser, AppUser.id == TenantMember.user_id)
        .where(TenantMember.role == MemberRole.GESTOR, TenantMember.user_id != keep,
               AppUser.password_hash.is_(None))
    ))  # fmt: skip
    if pending:
        await session.execute(delete(TenantMember).where(TenantMember.id.in_(pending)))
    return len(pending)


async def suspend(
    sessions: async_sessionmaker[AsyncSession],
    operator_id: uuid.UUID,
    tenant_id: uuid.UUID,
    *,
    reason: str,
    now: datetime,
) -> None:
    motive = tenant_admin.clean_reason(reason)
    async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
        tenant = await _tenant(session, tenant_id)
        tenant_admin.can_suspend(tenant.status)
        before = tenant.status
        tenant.status_before_suspension, tenant.status = before, SUSPENDED
        tenant.suspended_at = now
        await append_audit(
            session, tenant_id=tenant_id, event_type="tenant_suspended",
            payload={"by": str(operator_id), "from": before, "reason": motive},
        )  # fmt: skip
    log.info("imobiliaria_suspensa", tenant_id=str(tenant_id))


async def reactivate(
    sessions: async_sessionmaker[AsyncSession],
    operator_id: uuid.UUID,
    tenant_id: uuid.UUID,
    *,
    reason: str,
) -> str:
    motive = tenant_admin.clean_reason(reason)
    async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
        tenant = await _tenant(session, tenant_id)
        if tenant.status == ARCHIVED:
            raise AdminError("a imobiliária está arquivada; desarquive antes de reativá-la")
        if tenant.status != SUSPENDED:
            raise AdminError("a imobiliária não está suspensa")
        has_number = await session.scalar(select(func.count()).select_from(WhatsAppAccount))
        ready = tenant.active_snapshot_id is not None and bool(has_number)
        target = tenant_admin.reactivation_target(
            tenant.status_before_suspension, ready_for_shadow=ready
        )
        before = tenant.status_before_suspension
        tenant.status, tenant.status_before_suspension, tenant.suspended_at = target, None, None
        await append_audit(
            session, tenant_id=tenant_id, event_type="tenant_reactivated",
            payload={"by": str(operator_id), "before_suspension": before, "to": target,
                     "reason": motive},
        )  # fmt: skip
    log.info("imobiliaria_reativada", tenant_id=str(tenant_id), to=target)
    return target


async def archive(
    sessions: async_sessionmaker[AsyncSession],
    operator_id: uuid.UUID,
    tenant_id: uuid.UUID,
    *,
    reason: str,
    now: datetime,
) -> None:
    """D097: arquiva a imobiliária suspensa. Só muda a situação: nada é apagado."""
    motive = tenant_admin.clean_reason(reason)
    async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
        tenant = await _tenant(session, tenant_id)
        tenant_admin.can_archive(tenant.status)
        tenant.status, tenant.archived_at = ARCHIVED, now
        await append_audit(
            session, tenant_id=tenant_id, event_type="tenant_archived",
            payload={"by": str(operator_id), "reason": motive},
        )  # fmt: skip
    log.info("imobiliaria_arquivada", tenant_id=str(tenant_id))


async def unarchive(
    sessions: async_sessionmaker[AsyncSession],
    operator_id: uuid.UUID,
    tenant_id: uuid.UUID,
    *,
    reason: str,
) -> None:
    """D097: volta para a suspensão; reativar é um passo à parte, com a regra de sempre."""
    motive = tenant_admin.clean_reason(reason)
    async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
        tenant = await _tenant(session, tenant_id)
        tenant_admin.can_unarchive(tenant.status)
        tenant.status, tenant.archived_at = SUSPENDED, None
        await append_audit(
            session, tenant_id=tenant_id, event_type="tenant_unarchived",
            payload={"by": str(operator_id), "reason": motive},
        )  # fmt: skip
    log.info("imobiliaria_desarquivada", tenant_id=str(tenant_id))


async def update_basic(
    sessions: async_sessionmaker[AsyncSession],
    operator_id: uuid.UUID,
    tenant_id: uuid.UUID,
    *,
    name: str,
    modalities: list[str],
) -> None:
    """Nome e modalidades. O link do aviso de privacidade (slug) não muda: ele já foi enviado."""
    clean_name, chosen = tenant_admin.clean_name(name), tenant_admin.clean_modalities(modalities)
    async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
        tenant = await _tenant(session, tenant_id)
        changes: dict[str, Any] = {}
        if tenant.name != clean_name:
            changes["name"] = {"from": tenant.name, "to": clean_name}
            tenant.name = clean_name
        if list(tenant.modalities or []) != chosen:
            changes["modalities"] = {"from": list(tenant.modalities or []), "to": chosen}
            tenant.modalities = chosen
        if changes:
            await append_audit(
                session, tenant_id=tenant_id, event_type="tenant_updated",
                payload={"by": str(operator_id), **changes},
            )  # fmt: skip


@dataclass(frozen=True)
class Gestor:
    name: str
    email: str
    active: bool


@dataclass(frozen=True)
class Detail:
    tenant: Tenant
    gestores: list[Gestor]


async def detail(
    sessions: async_sessionmaker[AsyncSession], operator_id: uuid.UUID, tenant_id: uuid.UUID
) -> Detail:
    async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        if tenant is None:
            raise AdminError("imobiliária não encontrada")
        rows = (await session.execute(
            select(AppUser.display_name, AppUser.email, AppUser.password_hash)
            .join(TenantMember, TenantMember.user_id == AppUser.id)
            .where(TenantMember.role == MemberRole.GESTOR)
            .order_by(AppUser.display_name)
        )).all()  # fmt: skip
    return Detail(tenant, [Gestor(n, e, bool(p)) for n, e, p in rows])


# --- Número do WhatsApp (D087): chip de teste e troca pelo número oficial -------------------


@dataclass(frozen=True)
class Number:
    display_phone: str
    is_test_number: bool
    has_waba: bool


async def number(
    sessions: async_sessionmaker[AsyncSession], operator_id: uuid.UUID, tenant_id: uuid.UUID
) -> Number | None:
    async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
        account = await session.scalar(select(WhatsAppAccount).limit(1))
    if account is None:
        return None
    return Number(account.display_phone, account.is_test_number, account.waba_id is not None)


async def mark_test_number(
    sessions: async_sessionmaker[AsyncSession], operator_id: uuid.UUID, tenant_id: uuid.UUID,
    *, test: bool,
) -> None:  # fmt: skip
    """Marca o número conectado como chip de teste do operador (aparece na Saúde e na trilha)."""
    async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
        account = await session.scalar(select(WhatsAppAccount).limit(1).with_for_update())
        if account is None:
            raise AdminError("nenhum número conectado")
        account.is_test_number = test
        await append_audit(
            session, tenant_id=tenant_id, event_type="whatsapp_number_flagged",
            payload={"by": str(operator_id), "test_number": test},
        )  # fmt: skip


LINKED = "vinculado"
MIGRATED = "migrado"
RENEWED = "renovado"


async def link_number(
    sessions: async_sessionmaker[AsyncSession], keyring: Keyring, operator_id: uuid.UUID,
    tenant_id: uuid.UUID, number: tenant_admin.NumberForm, *, quality: str | None,
) -> str:  # fmt: skip
    """Piloto (D090): o operador vincula o chip de teste ou troca de número sem tocar no resto.

    - Sem número: cria a conta e a rota do webhook (`whatsapp_linked`).
    - Mesmo `phone_number_id`: renova token, WABA, telefone e marcação
      (`whatsapp_credentials_updated`).
    - Outro `phone_number_id`: migra na mesma transação; a rota antiga sai e a nova entra
      (`whatsapp_migrated`). Catálogo, equipe, conversas, agenda e Google Agenda ficam.

    A trilha leva o operador e os IDs da Meta; nunca o token nem o telefone exibido. Devolve
    `LINKED`, `MIGRATED` ou `RENEWED`."""
    try:
        async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
            account = await session.scalar(select(WhatsAppAccount).limit(1).with_for_update())
            sealed = seal_token(keyring, tenant_id, number.access_token)
            previous = account.phone_number_id if account else None
            if account is None:
                account = WhatsAppAccount(
                    tenant_id=tenant_id, phone_number_id=number.phone_number_id,
                    display_phone=number.display_phone, access_token_enc=sealed,
                )  # fmt: skip
                session.add(account)
            elif previous != number.phone_number_id:
                await session.execute(
                    delete(TenantRoute).where(
                        TenantRoute.channel == "whatsapp", TenantRoute.external_id == previous
                    )
                )
            if previous != number.phone_number_id:
                session.add(TenantRoute(channel="whatsapp", external_id=number.phone_number_id,
                                        tenant_id=tenant_id))  # fmt: skip
            was_test = account.is_test_number if previous else None
            account.phone_number_id, account.display_phone = (
                number.phone_number_id, number.display_phone,
            )  # fmt: skip
            account.waba_id, account.access_token_enc = number.waba_id, sealed
            account.is_test_number, account.quality_rating = number.test_number, quality
            await session.flush()
            outcome, event, payload = _link_audit(previous, number, was_test)
            await append_audit(
                session, tenant_id=tenant_id, event_type=event,
                payload={"by": str(operator_id), **payload},
            )  # fmt: skip
    except IntegrityError:
        raise AdminError("esse número já está ligado a outra imobiliária") from None
    log.info("numero_vinculado", tenant_id=str(tenant_id), resultado=outcome,
             test_number=number.test_number)  # fmt: skip
    return outcome


def _link_audit(
    previous: str | None, number: tenant_admin.NumberForm, was_test: bool | None
) -> tuple[str, str, dict[str, Any]]:
    current = {"phone_number_id": number.phone_number_id, "waba_id": number.waba_id,
               "test_number": number.test_number}  # fmt: skip
    if previous is None:
        return LINKED, "whatsapp_linked", current
    if previous == number.phone_number_id:
        return RENEWED, "whatsapp_credentials_updated", current
    return (
        MIGRATED,
        "whatsapp_migrated",
        {
            **current,
            "from_phone_number_id": previous,
            "from_test_number": was_test,
        },
    )


async def disconnect_number(
    sessions: async_sessionmaker[AsyncSession], operator_id: uuid.UUID, tenant_id: uuid.UUID,
    *, reason: str, suspend_after: bool, now: datetime,
) -> None:  # fmt: skip
    """Desconecta o número (fim do teste com o chip, ou antes de ligar o oficial): apaga a
    credencial e a rota do webhook. Catálogo, regras, equipe, conversas e passagens ficam; o
    número novo entra pela tela Canais ("Conectar o número"). Com `suspend_after`, a imobiliária
    também é suspensa (não fechou contrato)."""
    motive = tenant_admin.clean_reason(reason)
    async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
        account = await session.scalar(select(WhatsAppAccount).limit(1).with_for_update())
        if account is None:
            raise AdminError("nenhum número conectado")
        was_test = account.is_test_number
        await session.execute(
            delete(TenantRoute).where(
                TenantRoute.channel == "whatsapp",
                TenantRoute.external_id == account.phone_number_id,
            )
        )
        await session.delete(account)
        await append_audit(
            session, tenant_id=tenant_id, event_type="whatsapp_disconnected",
            payload={"by": str(operator_id), "test_number": was_test, "reason": motive},
        )  # fmt: skip
    log.info("numero_desconectado", tenant_id=str(tenant_id), test_number=was_test)
    if suspend_after:
        await suspend(sessions, operator_id, tenant_id, reason=reason, now=now)
