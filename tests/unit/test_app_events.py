"""Eventos do app móvel (D098): formato, só depois do commit e o laço dono do Redis."""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.core import app_events
from app.core.app_events import AppEvent, RecordingSink, RedisEventSink

TENANT = uuid.uuid4()


@pytest.fixture
def sink() -> Iterator[RecordingSink]:
    recording = RecordingSink()
    app_events.configure(recording)
    yield recording
    app_events.configure(None)


def test_channel_and_round_trip() -> None:
    event = AppEvent(TENANT, app_events.MESSAGE_NEW, {"conversation_id": "c1", "from": "lead"},
                     audience=app_events.CONVERSATION, ref="c1")  # fmt: skip
    assert app_events.channel(TENANT) == f"app:events:{TENANT}"
    assert AppEvent.decode(TENANT, event.encode()) == event
    assert AppEvent.decode(TENANT, event.encode().encode()) == event  # bytes do Redis


@pytest.mark.parametrize(
    "raw", ["", "nada", "[]", '{"type": 1}', '{"data": {}}', '{"type": "outro.evento"}']
)
def test_garbage_is_ignored(raw: str) -> None:
    assert AppEvent.decode(TENANT, raw) is None


def test_payload_has_only_ids() -> None:
    event = app_events.tenant_status(TENANT, "suspended")
    assert event.type == app_events.TENANT_STATUS
    assert event.data == {"status": "suspended"}


async def test_emitted_only_after_commit(sink: RecordingSink) -> None:
    session: Any = Session()
    event = AppEvent(TENANT, app_events.HANDOFF_CREATED, {"handoff_id": "h"})
    app_events.emit(session, event)
    assert sink.events == []
    app_events._after_commit(session)  # o que o SQLAlchemy chama no commit
    await app_events.drain()
    assert sink.events == [event]


async def test_rollback_drops_pending(sink: RecordingSink) -> None:
    session: Any = Session()
    app_events.emit(session, AppEvent(TENANT, app_events.HANDOFF_CREATED, {"handoff_id": "h"}))
    app_events._after_rollback(session)
    app_events._after_commit(session)
    await app_events.drain()
    assert sink.events == []


class _FakeRedis:
    def __init__(self) -> None:
        self.loops: list[asyncio.AbstractEventLoop] = []

    async def publish(self, channel: str, message: str) -> None:
        self.loops.append(asyncio.get_running_loop())


class _FailingRedis:
    async def publish(self, channel: str, message: str) -> None:
        raise ConnectionError("redis fora")


async def test_redis_failure_never_breaks_the_caller() -> None:
    pushed: list[AppEvent] = []

    class Relay:
        async def dispatch(self, event: AppEvent) -> None:
            pushed.append(event)

    sink = RedisEventSink(_FailingRedis(), Relay())  # type: ignore[arg-type]
    event = AppEvent(TENANT, app_events.HANDOFF_CREATED, {"handoff_id": "h"})
    await sink.publish(event)  # não levanta
    assert pushed == [event]  # o push segue mesmo sem o Redis


def test_event_from_other_loop_runs_on_the_owner_loop() -> None:
    """O cliente Redis é do laço que criou o sink; evento vindo de outro laço vai para ele."""
    redis = _FakeRedis()
    owner = asyncio.new_event_loop()
    ready = threading.Event()
    sink_box: list[RedisEventSink] = []

    async def make() -> None:
        sink_box.append(RedisEventSink(redis))  # type: ignore[arg-type]
        ready.set()

    thread = threading.Thread(target=owner.run_forever, daemon=True)
    thread.start()
    asyncio.run_coroutine_threadsafe(make(), owner).result(timeout=5)
    ready.wait(5)
    event = AppEvent(TENANT, app_events.HANDOFF_CREATED, {"handoff_id": "h"})
    asyncio.run(sink_box[0].publish(event))  # outro laço, outro fio
    asyncio.run_coroutine_threadsafe(asyncio.sleep(0.05), owner).result(timeout=5)
    owner.call_soon_threadsafe(owner.stop)
    thread.join(5)
    owner.close()
    assert redis.loops == [owner]
    asyncio.run(sink_box[0].publish(event))  # laço dono fechado: descarta sem erro
    assert redis.loops == [owner]
