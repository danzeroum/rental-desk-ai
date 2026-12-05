# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""D057: a mesma mensagem nunca gera duas respostas nem duas passagens, mesmo com a IA lenta
(reentrega da fila depois de 60 s) ou com dois workers na mesma conversa."""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from structlog.testing import capture_logs

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMResponse
from app.adapters.transcriber import FakeTranscriber
from app.adapters.whatsapp import FakeWhatsAppGateway
from app.adapters.whatsapp_webhook import InboundMessage
from app.adapters.whatsapp_webhook import WebhookBatch as Batch
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.models import Handoff, Message
from app.models.enums import MessageKind
from app.workers.engine import ConversationEngine
from app.workers.ingest import ingest_batch
from app.workers.pipeline import ResponsePipeline
from app.workers.processor import ConversationProcessor, ProcessOutcome, SkipReason
from app.workers.queue import LOCK_TTL_MS, WorkQueue
from tests.integration.test_pipeline import GUEST, NOW, Sessions, keyring, redis, setup_tenant  # noqa: F401

pytestmark = pytest.mark.integration


class SlowLLM(FakeLLM):
    """A IA local da VPS levou 212 s na primeira carga; aqui, uma pausa curta basta para os dois
    workers estarem no meio do mesmo turno ao mesmo tempo."""

    async def complete_json(self, **kwargs: Any) -> LLMResponse:
        await asyncio.sleep(0.3)
        return await super().complete_json(**kwargs)


class BoomError(Exception):
    pass


def processor(app: Sessions, redis: Redis, keyring: Keyring, llm: Any) -> ConversationProcessor:
    gateway = FakeWhatsAppGateway()
    pipeline = ResponsePipeline(
        sessions=app, engine=ConversationEngine(llm), gateway=gateway, keyring=keyring,
        public_base_url="https://app", clock=lambda: NOW,
    )  # fmt: skip
    return ConversationProcessor(
        sessions=app, queue=WorkQueue(redis), gateway=gateway, transcriber=FakeTranscriber(),
        keyring=keyring, handler=pipeline, clock=lambda: NOW,
    )  # fmt: skip


async def _say(app: Sessions, redis: Redis, pnid: str, text: str) -> tuple[uuid.UUID, uuid.UUID]:
    msg = InboundMessage(
        phone_number_id=pnid, external_id=f"wamid.i{uuid.uuid4().hex}", wa_id=GUEST,
        kind=MessageKind.TEXT, timestamp=NOW, text=text,
    )  # fmt: skip
    await ingest_batch(Batch(messages=[msg]), sessions=app, queue=WorkQueue(redis), now=NOW)
    members: Any = await redis.zrange("rd:debounce:due", 0, 0)
    tenant, conversation = str(members[0]).split(":")
    return uuid.UUID(tenant), uuid.UUID(conversation)


async def _counts(app: Sessions, tenant_id: uuid.UUID) -> tuple[int, int]:
    async with tenant_session(app, tenant_id) as session:
        out = await session.scalar(
            select(func.count()).select_from(Message).where(Message.direction == "out")
        )
        handoffs = await session.scalar(select(func.count()).select_from(Handoff))
    return int(out or 0), int(handoffs or 0)


async def test_two_workers_on_the_same_message_answer_once(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    tenant_id, pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    conv = await _say(app_sessions, redis, pnid, "Quero falar com um corretor")
    first, second = (processor(app_sessions, redis, keyring, SlowLLM()) for _ in range(2))
    outcomes = await asyncio.gather(first.process(*conv), second.process(*conv))
    assert sorted(str(o.skipped) for o in outcomes) == ["None", str(SkipReason.DUPLICATE)]
    assert await _counts(app_sessions, tenant_id) == (1, 1)  # 1 resposta, 1 passagem
    again = await first.process(*conv)  # reentrega depois de terminado
    assert again.skipped is SkipReason.NOTHING_PENDING
    assert await _counts(app_sessions, tenant_id) == (1, 1)


async def test_stale_claim_from_a_crashed_worker_is_taken_over(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    tenant_id, pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    conv = await _say(app_sessions, redis, pnid, "Quero falar com um corretor")
    async with tenant_session(app_sessions, tenant_id) as session:  # worker que caiu há 30 min
        await session.execute(
            update(Message).values(processing_started_at=NOW - timedelta(minutes=30))
        )
    outcome = await processor(app_sessions, redis, keyring, FakeLLM()).process(*conv)
    assert outcome.handled and await _counts(app_sessions, tenant_id) == (1, 1)
    async with tenant_session(app_sessions, tenant_id) as session:  # reserva recente: espera
        await session.execute(update(Message).values(processed_at=None,
                                                     processing_started_at=NOW))  # fmt: skip
    with capture_logs() as logs:
        busy = await processor(app_sessions, redis, keyring, FakeLLM()).process(*conv)
    assert busy.skipped is SkipReason.DUPLICATE
    assert any(
        e["event"] == "mensagem_duplicada_ignorada" and e["duplicate_prevented"] for e in logs
    )


async def test_failure_releases_the_claim_for_the_retry(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    tenant_id, pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    conv = await _say(app_sessions, redis, pnid, "Quero falar com um corretor")
    broken = processor(app_sessions, redis, keyring, FakeLLM())

    async def explode(_: object) -> None:
        raise BoomError

    broken.handler.handle = explode  # type: ignore[method-assign,assignment]
    with pytest.raises(BoomError):
        await broken.process(*conv)
    async with tenant_session(app_sessions, tenant_id) as session:
        claims = list(await session.scalars(select(Message.processing_started_at)))
    assert claims == [None]  # liberada: a retomada da fila responde sem esperar 20 min
    retry = await processor(app_sessions, redis, keyring, FakeLLM()).process(*conv)
    assert retry.handled and await _counts(app_sessions, tenant_id) == (1, 1)


async def test_lock_renewal_only_for_its_owner(redis: Redis) -> None:
    queue = WorkQueue(redis)
    token = await queue.lock("t:c")
    assert token is not None
    await redis.pexpire("rd:lock:t:c", 1000)
    assert await queue.extend("t:c", token)
    assert await redis.pttl("rd:lock:t:c") > LOCK_TTL_MS - 5000
    assert not await queue.extend("t:c", "outro-token")
    await queue.unlock("t:c", token)
    assert not await queue.extend("t:c", token)


class BurstLLM(FakeLLM):
    """O cliente manda outra mensagem enquanto a IA ainda está respondendo a primeira (rajada
    vista no Telegram: "Olá quais são os apartamentos…" e, 5 s depois, "compra apartamentos")."""

    def __init__(self, arrive: Any) -> None:
        super().__init__()
        self.arrive, self.fired = arrive, False

    async def complete_json(self, **kwargs: Any) -> LLMResponse:
        if not self.fired:
            self.fired = True
            await self.arrive()
        return await super().complete_json(**kwargs)


async def _outbound(app: Sessions, tenant_id: uuid.UUID) -> list[str]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(
            select(Message.body).where(Message.direction == "out").order_by(Message.created_at)
        )
        return [r or "" for r in rows]


async def test_burst_is_answered_once_with_both_messages(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    tenant_id, pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    conv = await _say(app_sessions, redis, pnid, "Olá, quais casas vocês têm de 28/12 a 02/01?")
    llm = BurstLLM(lambda: _say(app_sessions, redis, pnid, "para 4 pessoas"))
    worker = processor(app_sessions, redis, keyring, llm)
    with capture_logs() as logs:
        first = await worker.process(*conv)
    assert first.skipped is SkipReason.SUPERSEDED
    assert any(e["event"] == "turno_substituido" for e in logs)
    assert await _outbound(app_sessions, tenant_id) == []  # a resposta velha não saiu
    async with tenant_session(app_sessions, tenant_id) as session:
        claims = list(await session.scalars(select(Message.processing_started_at)))
    assert claims == [None, None]  # as duas livres para a próxima volta
    assert await redis.zscore("rd:debounce:due", f"{tenant_id}:{conv[1]}") is not None

    second = await worker.process(*conv)
    assert second.handled and second.messages == 2
    replies = await _outbound(app_sessions, tenant_id)
    assert len(replies) == 1 and "4 pessoas" in replies[0]  # uma lista, com os dois pedidos
    assert await worker.process(*conv) == ProcessOutcome(
        handled=False, skipped=SkipReason.NOTHING_PENDING
    )


async def test_old_batch_still_answers_when_client_keeps_typing(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    """Depois da janela de 90 s, a resposta sai mesmo com mensagem nova: ninguém fica sem
    resposta só porque escreve sem parar."""
    tenant_id, pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    conv = await _say(app_sessions, redis, pnid, "Quero falar com um corretor")
    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(update(Message).values(created_at=func.now() - timedelta(minutes=5)))
    llm = BurstLLM(lambda: _say(app_sessions, redis, pnid, "por favor"))
    outcome = await processor(app_sessions, redis, keyring, llm).process(*conv)
    assert outcome.handled and len(await _outbound(app_sessions, tenant_id)) == 1
