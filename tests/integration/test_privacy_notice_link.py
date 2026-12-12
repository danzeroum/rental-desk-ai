"""RF02: toda conversa nova guarda o aviso de privacidade vigente (privacy_notice_id nunca nulo)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.whatsapp_webhook import InboundMessage
from app.core.config import Settings
from app.core.rls import tenant_session
from app.domain.privacy import default_notice, notice_hash
from app.models import Contact, Conversation, PrivacyNotice
from app.models.enums import MessageKind
from app.workers.ingest import ingest_for_tenant
from app.workers.queue import WorkQueue
from tests.factories import create_tenant

pytestmark = pytest.mark.integration

Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)


@pytest.fixture
async def queue(settings: Settings) -> AsyncIterator[WorkQueue]:
    client = Redis.from_url(str(settings.redis_url), decode_responses=True)
    await client.flushdb()
    yield WorkQueue(client)
    await client.flushdb()
    await client.aclose()


async def _say(app: Sessions, queue: WorkQueue, tenant: uuid.UUID, wa_id: str) -> None:
    message = InboundMessage(
        phone_number_id="PN-sem-rota", external_id=f"wamid.{uuid.uuid4().hex}", wa_id=wa_id,
        kind=MessageKind.TEXT, timestamp=NOW, text="Oi, tem casa para o feriado?",
    )  # fmt: skip
    await ingest_for_tenant(message, tenant_id=tenant, sessions=app, queue=queue, now=NOW)


async def _conversations(app: Sessions, tenant: uuid.UUID) -> list[Conversation]:
    async with tenant_session(app, tenant) as session:
        return list(await session.scalars(select(Conversation)))


async def _notices(app: Sessions, tenant: uuid.UUID) -> list[PrivacyNotice]:
    async with tenant_session(app, tenant) as session:
        return list(await session.scalars(select(PrivacyNotice).order_by(PrivacyNotice.version)))


async def _publish(app: Sessions, tenant: uuid.UUID, version: int, content: str) -> uuid.UUID:
    async with tenant_session(app, tenant) as session:
        notice = PrivacyNotice(
            tenant_id=tenant, version=version, content=content, content_hash=notice_hash(content)
        )
        session.add(notice)
        await session.flush()
        return notice.id


async def test_new_conversation_points_to_the_latest_notice(
    app_sessions: Sessions, ops_sessions: Sessions, queue: WorkQueue
) -> None:
    tenant = await create_tenant(ops_sessions, "Imobiliária Aviso")
    await _publish(app_sessions, tenant, 1, "aviso v1")
    v2 = await _publish(app_sessions, tenant, 2, "aviso v2")

    await _say(app_sessions, queue, tenant, "5511900000001")

    [conversation] = await _conversations(app_sessions, tenant)
    assert conversation.privacy_notice_id == v2


async def test_tenant_without_notice_gets_the_default_v1(
    app_sessions: Sessions, ops_sessions: Sessions, queue: WorkQueue
) -> None:
    tenant = await create_tenant(ops_sessions, "Imobiliária Antiga")

    await _say(app_sessions, queue, tenant, "5511900000002")

    [notice] = await _notices(app_sessions, tenant)
    assert (notice.version, notice.content) == (1, default_notice("Imobiliária Antiga"))
    assert notice.content_hash == notice_hash(notice.content)
    [conversation] = await _conversations(app_sessions, tenant)
    assert conversation.privacy_notice_id == notice.id


async def test_simultaneous_first_contacts_share_one_v1(
    app_sessions: Sessions, ops_sessions: Sessions, queue: WorkQueue
) -> None:
    tenant = await create_tenant(ops_sessions, "Imobiliária Corrida")

    await asyncio.gather(
        *(_say(app_sessions, queue, tenant, f"55119000001{n:02d}") for n in range(6))
    )

    [notice] = await _notices(app_sessions, tenant)
    conversations = await _conversations(app_sessions, tenant)
    assert len(conversations) == 6
    assert {c.privacy_notice_id for c in conversations} == {notice.id}


async def test_open_conversation_keeps_its_notice_and_history_is_not_rewritten(
    app_sessions: Sessions, ops_sessions: Sessions, queue: WorkQueue
) -> None:
    tenant = await create_tenant(ops_sessions, "Imobiliária Histórico")
    v1 = await _publish(app_sessions, tenant, 1, "aviso v1")
    await _say(app_sessions, queue, tenant, "5511900000003")
    await _say(app_sessions, queue, tenant, "5511900000004")
    async with tenant_session(app_sessions, tenant) as session:  # conversa gravada antes do RF02
        old = await session.scalar(
            select(Conversation.id)
            .join(Contact, Contact.id == Conversation.contact_id)
            .where(Contact.phone_e164 == "+5511900000004")
        )
        await session.execute(
            update(Conversation).where(Conversation.id == old).values(privacy_notice_id=None)
        )
    assert old is not None
    await _publish(app_sessions, tenant, 2, "aviso v2")

    await _say(app_sessions, queue, tenant, "5511900000003")
    await _say(app_sessions, queue, tenant, "5511900000004")

    by_id = {c.id: c.privacy_notice_id for c in await _conversations(app_sessions, tenant)}
    assert len(by_id) == 2
    assert by_id[old] is None
    assert set(by_id.values()) == {v1, None}


async def test_every_conversation_opened_by_ingest_has_a_notice(
    app_sessions: Sessions, ops_sessions: Sessions, queue: WorkQueue
) -> None:
    tenant = await create_tenant(ops_sessions, "Imobiliária Nunca Nulo")
    for n in range(3):
        await _say(app_sessions, queue, tenant, f"55119000002{n:02d}")

    async with tenant_session(app_sessions, tenant) as session:
        missing = await session.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(Conversation.privacy_notice_id.is_(None))
        )
    assert missing == 0
