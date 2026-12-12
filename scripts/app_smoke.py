"""Dados do smoke ponta a ponta do app móvel (D098). Só para banco de desenvolvimento ou teste.

Cria uma imobiliária ativa com gestor e corretor (senha + autenticador já cadastrado) e uma
passagem aberta de um cliente do simulador (nada sai para a Meta). Imprime um JSON com o que
o teste Flutter precisa (`mobile/test/e2e/real_api_smoke_test.dart`).

Uso (com as variáveis do app no ambiente): `uv run python -m scripts.app_smoke`
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Environment, get_settings
from app.core.crypto import Keyring
from app.core.db import async_url, create_engine
from app.core.rls import global_session, scoped_session_factory, tenant_session
from app.core.security import hash_password, new_totp_secret
from app.models import (
    AppUser,
    Contact,
    Conversation,
    Handoff,
    Message,
    PrivacyNotice,
    Tenant,
    TenantMember,
)
from app.models.enums import Direction, MemberRole, TenantStatus
from app.web.auth import totp_context


def smoke_password() -> str:
    """Senha das pessoas do smoke: `SMOKE_PASSWORD` do ambiente ou aleatória a cada execução,
    nunca literal no código. O JSON de saída a leva ao teste Flutter e ao `--servir`."""
    return os.environ.get("SMOKE_PASSWORD") or secrets.token_urlsafe(18)


async def _person(
    app: async_sessionmaker[AsyncSession], keyring: Keyring, name: str
) -> dict[str, str]:
    user_id, secret, password = uuid.uuid4(), new_totp_secret(), smoke_password()
    email = f"smoke-{name.lower()}-{user_id.hex[:8]}@exemplo.com"
    async with global_session(app) as session:
        session.add(AppUser(
            id=user_id, email=email, display_name=f"Smoke {name}",
            password_hash=hash_password(password),
            totp_secret_enc=keyring.encrypt(secret, context=totp_context(user_id)),
        ))  # fmt: skip
    return {"id": str(user_id), "email": email, "password": password, "totp_secret": secret}


async def seed() -> dict[str, object]:
    settings = get_settings()
    if settings.env is Environment.PRODUCTION or settings.database_ops_url is None:
        raise SystemExit("smoke do app: só em desenvolvimento/teste, com DATABASE_OPS_URL")
    keyring = Keyring.parse(settings.data_encryption_keys.get_secret_value())
    app_engine = create_engine(settings)
    ops_engine = create_async_engine(async_url(str(settings.database_ops_url)), poolclass=NullPool)
    app = scoped_session_factory(app_engine)
    ops = async_sessionmaker(ops_engine, expire_on_commit=False)
    try:
        tenant_id = uuid.uuid4()
        async with ops() as session, session.begin():
            session.add(Tenant(id=tenant_id, name="Imobiliária Smoke", status=TenantStatus.ACTIVE,
                               slug=f"smoke-{tenant_id.hex[:10]}"))  # fmt: skip
        gestor = await _person(app, keyring, "Gestor")
        corretor = await _person(app, keyring, "Corretor")
        async with tenant_session(app, tenant_id) as session:
            for person, role in ((gestor, MemberRole.GESTOR), (corretor, MemberRole.CORRETOR)):
                session.add(TenantMember(
                    tenant_id=tenant_id, user_id=uuid.UUID(person["id"]), role=role
                ))  # fmt: skip
            notice = PrivacyNotice(tenant_id=tenant_id, version=1, content="Aviso",
                                   content_hash=secrets.token_hex(32))  # fmt: skip
            contact = Contact(tenant_id=tenant_id, phone_e164="+5500999990777",
                              profile_name="Cliente Smoke")  # fmt: skip
            session.add_all([notice, contact])
            await session.flush()
            conversation = Conversation(
                tenant_id=tenant_id, contact_id=contact.id, privacy_notice_id=notice.id
            )
            session.add(conversation)
            await session.flush()
            session.add(Message(tenant_id=tenant_id, conversation_id=conversation.id,
                                direction=Direction.INBOUND, kind="text",
                                body="Quero falar com alguém"))  # fmt: skip
            handoff = Handoff(tenant_id=tenant_id, conversation_id=conversation.id,
                              reason="human", summary={"pedido": {"guests": 4}})  # fmt: skip
            session.add(handoff)
            await session.flush()
            handoff_id = handoff.id
        return {
            "tenant_id": str(tenant_id), "handoff_id": str(handoff_id),
            "gestor": gestor, "corretor": corretor,
        }  # fmt: skip
    finally:
        await app_engine.dispose()
        await ops_engine.dispose()


def main() -> None:
    print(json.dumps(asyncio.run(seed())))  # a saída do script é o JSON


if __name__ == "__main__":
    main()
