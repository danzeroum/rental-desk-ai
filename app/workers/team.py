"""Equipe da imobiliária: convidar e remover pessoas (painel e app móvel, D098).

As duas telas chamam as mesmas funções: mesma conferência, mesma trilha, mesmo e-mail.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.audit import append_audit
from app.core.rls import global_session, tenant_session
from app.models import AppUser, Consent, TenantMember
from app.models.enums import MemberRole
from app.web.auth import AuthService


class TeamError(ValueError):
    """Mensagem pronta para a tela; `code` segue o contrato do app."""

    def __init__(self, message: str, code: str = "VALIDATION_ERROR") -> None:
        super().__init__(message)
        self.code = code


def clean_invite(name: str, email: str, role: str) -> tuple[str, str, MemberRole]:
    email = email.strip().lower()
    name = name.strip()[:120]
    try:
        member_role = MemberRole(role)
    except ValueError as exc:
        raise TeamError("Escolha gestor ou corretor.") from exc
    if "@" not in email or not name:
        raise TeamError("Informe nome e e-mail.")
    return name, email, member_role


async def invite(
    sessions: async_sessionmaker[AsyncSession], auth: AuthService, *, tenant_id: uuid.UUID,
    tenant_name: str | None, by: uuid.UUID, name: str, email: str, role: str,
) -> AppUser:  # fmt: skip
    """Cria a conta se preciso, liga à imobiliária e manda convite (ou aviso, se já tem senha)."""
    name, email, member_role = clean_invite(name, email, role)
    async with global_session(sessions) as session:
        user = await session.scalar(select(AppUser).where(AppUser.email == email))
        if user is None:
            user = AppUser(email=email, display_name=name)
            session.add(user)
            await session.flush()
    async with tenant_session(sessions, tenant_id, user_id=by) as session:
        exists = await session.scalar(select(TenantMember).where(TenantMember.user_id == user.id))
        if exists is not None:
            raise TeamError(f"{email} já faz parte da equipe.", "CONFLICT")
        session.add(TenantMember(tenant_id=tenant_id, user_id=user.id, role=member_role))
        await append_audit(
            session, tenant_id=tenant_id, event_type="member_added",
            payload={"user_id": str(user.id), "role": str(member_role), "by": str(by)},
        )  # fmt: skip
    if user.password_hash:
        await auth.notify_added(user, tenant_name or "")
    else:
        await auth.send_invite(user, tenant_name)
    return user


async def remove(
    session: AsyncSession, *, tenant_id: uuid.UUID, user_id: uuid.UUID, by: uuid.UUID,
    now: datetime,
) -> None:  # fmt: skip
    """Tira a pessoa da equipe e revoga os avisos aceitos. Quem chama encerra as sessões."""
    if user_id == by:
        raise TeamError("Você não pode remover a si mesmo.")
    member = await session.scalar(select(TenantMember).where(TenantMember.user_id == user_id))
    if member is None:
        raise TeamError("Pessoa não encontrada na equipe.", "NOT_FOUND")
    await session.delete(member)
    await session.execute(
        update(Consent)
        .where(Consent.user_id == user_id, Consent.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await append_audit(
        session, tenant_id=tenant_id, event_type="member_removed",
        payload={"user_id": str(user_id), "by": str(by)},
    )  # fmt: skip
