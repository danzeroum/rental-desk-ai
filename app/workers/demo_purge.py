"""Limpeza diária das imobiliárias de demonstração (`is_demo`), sem tocar no test-drive.

Às 3h de Brasília, uma vez por dia, apaga os contatos das imobiliárias de demonstração
(conversas, mensagens e passagens em cascata) e as imagens delas em disco, e renova a data
de atualização da disponibilidade (ninguém confirma as datas às 9h numa demonstração; sem
isso, os cartões diriam depois de 24 h que a disponibilidade não foi atualizada).

Os telefones do test-drive (D106) ficam de fora: quem os apaga é o expurgo do próprio link
(`app/workers/test_drive.py`), quando ele vence ou é revogado.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Final

from redis.asyncio import Redis
from sqlalchemy import ColumnElement, delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.adapters.media_storage import MediaStorage
from app.core.config import TIMEZONE
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain.test_drive import TEST_DRIVE_PREFIX
from app.models import Contact, Conversation, Tenant
from app.workers.media_purge import delete_files, media_keys

PURGE_HOUR: Final = 3
log = get_logger(__name__)


async def demo_tenants(ops_engine: AsyncEngine) -> list[uuid.UUID]:
    """Imobiliárias de demonstração (consulta global, só no scheduler)."""
    async with ops_engine.connect() as conn:
        rows = await conn.execute(text("SELECT id FROM tenant WHERE is_demo"))
    return [row[0] for row in rows]


def purge_due(now: datetime) -> bool:
    """Madrugada no horário de Brasília, quando ninguém está demonstrando."""
    return now.astimezone(TIMEZONE).hour >= PURGE_HOUR


async def purge_demo_tenants(
    redis: Redis, ops_engine: AsyncEngine, app: async_sessionmaker[AsyncSession], *,
    now: datetime, storage: MediaStorage | None = None,
) -> int:  # fmt: skip
    if not purge_due(now):
        return 0
    day = now.astimezone(TIMEZONE).date().isoformat()
    if not await redis.set(f"rd:demo:purge:{day}", "1", nx=True, ex=2 * 86400):
        return 0
    deleted = 0
    for tenant_id in await demo_tenants(ops_engine):
        deleted += await purge_contacts(app, tenant_id, now, storage)
    log.info("demo_limpa", contatos=deleted)
    return deleted


def _outside_test_drive() -> ColumnElement[bool]:
    return or_(Contact.phone_e164.is_(None), Contact.phone_e164.not_like(f"+{TEST_DRIVE_PREFIX}%"))


async def purge_contacts(
    app: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, now: datetime,
    storage: MediaStorage | None = None,
) -> int:  # fmt: skip
    """Apaga os contatos de uma imobiliária `is_demo`, menos os do test-drive."""
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        if tenant is None or not tenant.is_demo:
            return 0
        tenant.availability_updated_at = now
        keep = _outside_test_drive()
        keys = await media_keys(
            session, Conversation.contact_id.in_(select(Contact.id).where(keep))
        )
        deleted = await session.scalars(
            delete(Contact).where(Contact.tenant_id == tenant_id, keep).returning(Contact.id)
        )
        count = len(deleted.all())
        await delete_files(storage, tenant_id, keys)
        return count
