"""Criação de imobiliária (tarefa global do operador, SPEC seção 6).

Dois caminhos para a linha em `tenant`: o comando no contêiner do scheduler (`make tenant`,
papel `rentaldesk_ops`) e o painel do operador (D084), com o papel da aplicação e a política
`tenant_operator_insert`, que só aceita um operador ativo identificado na sessão. O resto
(rota do link de privacidade, aviso v1, gestor) entra com o papel da aplicação e RLS.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.audit import append_audit
from app.core.rls import global_session, tenant_session
from app.domain.privacy import default_notice, notice_hash
from app.models import AppUser, PrivacyNotice, Tenant, TenantMember, TenantRoute
from app.models.enums import MemberRole, TenantStatus

SLUG_CHANNEL = "slug"
"""`tenant_route` com o slug: o link do aviso de privacidade acha a imobiliária sem RLS global."""


class OnboardingError(Exception):
    pass


def slugify(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:50].strip("-")
    if not slug:
        raise OnboardingError("nome sem letras ou números")
    return slug


@dataclass(frozen=True)
class NewTenant:
    tenant_id: uuid.UUID
    slug: str
    gestor_id: uuid.UUID
    gestor_has_password: bool


class _TenantWriter:
    """Sessão que lê e insere em `tenant`: papel de operação (comando) ou operador no painel."""

    def __init__(
        self,
        app: async_sessionmaker[AsyncSession],
        ops: async_sessionmaker[AsyncSession] | None,
        operator_id: uuid.UUID | None,
    ) -> None:
        if ops is None and operator_id is None:
            raise OnboardingError("criar imobiliária exige o papel de operação ou um operador")
        self.app, self.ops, self.operator_id = app, ops, operator_id

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        if self.ops is not None:
            async with self.ops() as session, session.begin():
                yield session
        else:
            async with global_session(self.app, user_id=self.operator_id) as session:
                yield session


async def free_slug(session: AsyncSession, base: str) -> str:
    """Primeiro slug livre a partir do nome (`base`, `base-2`, ...)."""
    taken = set(
        (await session.execute(select(Tenant.slug).where(Tenant.slug.like(f"{base}%")))).scalars()
    )
    if base not in taken:
        return base
    return next(f"{base}-{n}" for n in range(2, 10_000) if f"{base}-{n}" not in taken)


async def _free_slug(writer: _TenantWriter, base: str) -> str:
    async with writer.session() as session:
        return await free_slug(session, base)


def check_new_tenant(name: str, gestor_email: str) -> tuple[str, str]:
    """Nome e e-mail do gestor normalizados, ou `OnboardingError`."""
    name, email = name.strip(), gestor_email.strip().lower()
    if not name or len(name) > 120:  # noqa: PLR2004
        raise OnboardingError("o nome precisa ter de 1 a 120 caracteres")
    if "@" not in email:
        raise OnboardingError(f"e-mail inválido: {gestor_email!r}")
    return name, email


async def gestor_user(session: AsyncSession, email: str, name: str) -> tuple[uuid.UUID, bool]:
    """Usuário do gestor (cria se não existe); devolve o id e se ele já tem senha."""
    user = await session.scalar(select(AppUser).where(AppUser.email == email))
    if user is None:
        user = AppUser(email=email, display_name=name.strip() or email)
        session.add(user)
        await session.flush()
    return user.id, bool(user.password_hash)


async def add_tenant_setup(
    session: AsyncSession, *, tenant_id: uuid.UUID, name: str, slug: str,
    gestor_id: uuid.UUID, is_demo: bool, operator_id: uuid.UUID | None,
) -> None:  # fmt: skip
    """Rota do slug, aviso de privacidade v1, gestor e `tenant_created`, na sessão da
    imobiliária nova."""
    content = default_notice(name)
    session.add(TenantRoute(channel=SLUG_CHANNEL, external_id=slug, tenant_id=tenant_id))
    session.add(
        PrivacyNotice(
            tenant_id=tenant_id, version=1, content=content, content_hash=notice_hash(content)
        )
    )
    session.add(TenantMember(tenant_id=tenant_id, user_id=gestor_id, role=MemberRole.GESTOR))
    await append_audit(
        session, tenant_id=tenant_id, event_type="tenant_created",
        payload={"slug": slug, "gestor_id": str(gestor_id), "is_demo": is_demo,
                 "by": str(operator_id) if operator_id else "comando"},
    )  # fmt: skip


async def create_tenant(
    ops: async_sessionmaker[AsyncSession] | None,
    app: async_sessionmaker[AsyncSession],
    *,
    name: str,
    gestor_email: str,
    gestor_name: str,
    is_demo: bool = False,
    operator_id: uuid.UUID | None = None,
    modalities: list[str] | None = None,
) -> NewTenant:
    """`ops` (comando) ou `operator_id` (painel, D084). No painel a criação fica registrada na
    trilha da nova imobiliária com o id do operador."""
    name, email = check_new_tenant(name, gestor_email)
    writer = _TenantWriter(app, ops, operator_id)
    slug = await _free_slug(writer, slugify(name))
    tenant_id = uuid.uuid4()
    extra = {"modalities": modalities} if modalities else {}
    async with writer.session() as session:
        session.add(
            Tenant(
                id=tenant_id, name=name, slug=slug, status=TenantStatus.ONBOARDING,
                is_demo=is_demo, **extra,
            )
        )  # fmt: skip
    async with global_session(app) as session:
        gestor_id, has_password = await gestor_user(session, email, gestor_name)
    async with tenant_session(app, tenant_id) as session:
        await add_tenant_setup(
            session, tenant_id=tenant_id, name=name, slug=slug, gestor_id=gestor_id,
            is_demo=is_demo, operator_id=operator_id,
        )  # fmt: skip
    return NewTenant(tenant_id, slug, gestor_id, has_password)
