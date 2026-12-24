"""Provisionamento de imobiliárias, membros e acessos da UI para a suíte E2E.

Tudo roda fora do processo do servidor (acesso direto ao banco de teste), com laço
dedicado, e reaproveitado pelos testes de painel, operador e paridade CLI x tela.
"""

from __future__ import annotations

import uuid
from typing import cast

from playwright.sync_api import Page
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.db import async_url
from app.core.rls import scoped_session_factory
from app.models import TenantMember
from app.models.enums import MemberRole
from app.onboarding import NewTenant
from app.onboarding import create_tenant as criar_imobiliaria_oficial

from .dbops import (
    _rodar_em_laudo_novo,
    ensure_user,
    reset_redis,
    with_tenant,
)
from .pageutils import ui_login
from .runtime import TEST_DATABASE_OPS_URL, TEST_DATABASE_URL


def new_imobiliaria(nome: str, gestor_nome: str = "Gestor E2E") -> uuid.UUID:
    """Cria uma imobiliária pelo fluxo OFICIAL (onboarding), que inclui a rota de slug.

    Sem a rota criada aqui, a resolução por slug que a CLI faz responde "não
    encontrada" mesmo com a imobiliária existente -- é exatamente o passo que os
    comandos administrativos exigem.
    """
    marcador = str(uuid.uuid4())[:8]
    email_gestor = f"gestor-{marcador}@e2e.exemplo.com"

    async def _criar() -> NewTenant:
        eng_ops = create_async_engine(async_url(TEST_DATABASE_OPS_URL), poolclass=NullPool)
        eng_app = create_async_engine(async_url(TEST_DATABASE_URL), poolclass=NullPool)
        try:
            ops = scoped_session_factory(eng_ops)
            app = scoped_session_factory(eng_app)
            return await criar_imobiliaria_oficial(
                ops,
                app,
                name=nome,
                gestor_email=email_gestor,
                gestor_name=f"{gestor_nome} {marcador}",
            )
        finally:
            await eng_ops.dispose()
            await eng_app.dispose()

    novo = _rodar_em_laudo_novo(_criar())
    return cast(uuid.UUID, novo.tenant_id)


def gestor_email_for(tenant_id: uuid.UUID, label: str = "gestor") -> str:
    return f"{label}-{str(tenant_id)[:8]}@e2e.exemplo.com"


def append_member(tenant_id: uuid.UUID, email: str, role: MemberRole) -> uuid.UUID:
    """Garante o usuário com senha padrão e o vínculo de membro na imobiliária."""
    uid = ensure_user(email)

    async def _do(session: AsyncSession) -> None:
        session.add(TenantMember(tenant_id=tenant_id, user_id=uid, role=role))
        await session.flush()

    with_tenant(tenant_id, None, _do)
    return uid


def login_as_gestor(page: Page, base_url: str, tenant_id: uuid.UUID, label: str = "gestor") -> str:
    """Cria/usa o gestor do tenant e faz login completo pela interface real."""
    email = gestor_email_for(tenant_id, label)
    append_member(tenant_id, email, MemberRole.GESTOR)
    ui_login(page, base_url, email)
    return email


def login_as_corretor(
    page: Page, base_url: str, tenant_id: uuid.UUID, label: str = "corretor"
) -> str:
    """Cria/usa o corretor do tenant e faz login completo pela interface real."""
    email = gestor_email_for(tenant_id, label)
    append_member(tenant_id, email, MemberRole.CORRETOR)
    ui_login(page, base_url, email)
    return email


def clean_session_state() -> None:
    """Limpa o estado volátil entre jornadas (Redis de teste)."""
    reset_redis()
