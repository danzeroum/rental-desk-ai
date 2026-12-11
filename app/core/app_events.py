"""Eventos de tempo real do app móvel (D098): Redis pub/sub em `app:events:<tenant_id>`.

Quem muda o estado chama `emit(session, evento)` dentro da transação; o evento só sai depois do
commit (nada de avisar o app de algo que voltou atrás). O conteúdo leva só ids e o tipo:
nunca nome, telefone ou texto do cliente — o app busca o resto pela API, com o token.

`audience` diz quem pode receber; o `GET /stream` confere a regra com o papel e o banco de
quem está conectado (corretor só vê a conversa que assumiu, por exemplo).

Cada processo (app, worker, scheduler) chama `configure(...)` na subida. Sem configuração
(testes de unidade, comandos), `emit` só acumula e descarta: nada quebra por falta de Redis.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Final, Protocol

from redis.asyncio import Redis
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, object_session

from app.core.logging import get_logger

log = get_logger(__name__)

HANDOFF_CREATED: Final = "passagem.criada"
HANDOFF_UPDATED: Final = "passagem.atualizada"
MESSAGE_NEW: Final = "mensagem.nova"
VISIT_UPDATED: Final = "visita.atualizada"
TENANT_STATUS: Final = "tenant.status_alterado"
SESSION_REVOKED: Final = "sessao.revogada"
TYPES: Final = frozenset({
    HANDOFF_CREATED, HANDOFF_UPDATED, MESSAGE_NEW, VISIT_UPDATED, TENANT_STATUS, SESSION_REVOKED,
})  # fmt: skip

TEAM: Final = "team"
"""Toda a equipe da imobiliária."""
USER: Final = "user"
"""Só a pessoa de `ref` (ex.: sessão revogada)."""
CONVERSATION: Final = "conversation"
"""Gestores e quem assumiu a conversa `ref`."""
HANDOFF: Final = "handoff"
"""Gestores; corretor se a passagem `ref` está aberta ou é dele."""
VISIT: Final = "visit"
"""Gestores e o dono da visita `ref`."""

_PENDING_KEY: Final = "app_events_pending"


def channel(tenant_id: uuid.UUID | str) -> str:
    return f"app:events:{tenant_id}"


@dataclass(frozen=True)
class AppEvent:
    tenant_id: uuid.UUID
    type: str
    data: dict[str, Any] = field(default_factory=dict)
    audience: str = TEAM
    ref: str | None = None

    def encode(self) -> str:
        return json.dumps({
            "type": self.type, "data": self.data, "audience": self.audience, "ref": self.ref,
        }, separators=(",", ":"))  # fmt: skip

    @classmethod
    def decode(cls, tenant_id: uuid.UUID, raw: str | bytes) -> AppEvent | None:
        try:
            body = json.loads(raw)
            if not isinstance(body, dict) or body.get("type") not in TYPES:
                raise ValueError("tipo de evento desconhecido")
            return cls(
                tenant_id=tenant_id, type=str(body["type"]), data=dict(body.get("data") or {}),
                audience=str(body.get("audience") or TEAM),
                ref=str(body["ref"]) if body.get("ref") else None,
            )  # fmt: skip
        except (ValueError, KeyError, TypeError):
            log.warning("evento_app_invalido")
            return None


def tenant_status(tenant_id: uuid.UUID, status: str) -> AppEvent:
    return AppEvent(tenant_id, TENANT_STATUS, {"status": status})


class EventSink(Protocol):
    async def publish(self, event: AppEvent) -> None: ...


class PushRelay(Protocol):
    async def dispatch(self, event: AppEvent) -> None: ...


class RedisEventSink:
    """Publica no canal da imobiliária e, para os tipos com push, chama o despachante.

    O cliente Redis e o banco do despachante pertencem ao laço em que o processo os criou
    (o mesmo em que o sink nasce). Evento vindo de outro laço (por exemplo, um fio auxiliar)
    é entregue ao laço dono, sem esperar, em vez de usar as conexões fora dele.
    """

    def __init__(self, redis: Redis, push: PushRelay | None = None) -> None:
        self.redis, self.push = redis, push
        try:
            self._loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None

    async def publish(self, event: AppEvent) -> None:
        owner = self._loop
        if owner is not None and owner is not asyncio.get_running_loop():
            if owner.is_running() and not owner.is_closed():
                asyncio.run_coroutine_threadsafe(self._publish(event), owner)
            return
        await self._publish(event)

    async def _publish(self, event: AppEvent) -> None:
        try:
            await self.redis.publish(channel(event.tenant_id), event.encode())
        except Exception as exc:  # tempo real nunca derruba quem mudou o estado
            log.warning("evento_app_nao_publicado", tipo=event.type, error_type=type(exc).__name__)
        if self.push is not None:
            try:
                await self.push.dispatch(event)
            except Exception as exc:  # idem para o push
                log.warning("push_falhou", tipo=event.type, error_type=type(exc).__name__)


@dataclass
class RecordingSink:
    """Dublê de teste: guarda o que seria publicado."""

    events: list[AppEvent] = field(default_factory=list)

    async def publish(self, event: AppEvent) -> None:
        self.events.append(event)


_state: dict[str, EventSink | None] = {"sink": None}
_tasks: set[asyncio.Task[None]] = set()


def configure(sink: EventSink | None) -> None:
    _state["sink"] = sink


def current_sink() -> EventSink | None:
    return _state["sink"]


def emit(session: AsyncSession, app_event: AppEvent) -> None:
    """Agenda o evento para depois do commit da transação de `session`."""
    session.info.setdefault(_PENDING_KEY, []).append(app_event)


async def publish_now(app_event: AppEvent) -> None:
    sink = _state["sink"]
    if sink is not None:
        await sink.publish(app_event)


async def drain() -> None:
    """Espera os eventos já agendados saírem (testes e parada limpa)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


async def _deliver(events: list[AppEvent]) -> None:
    for app_event in events:
        await publish_now(app_event)


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    events: list[AppEvent] = session.info.pop(_PENDING_KEY, [])
    if not events or _state["sink"] is None:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return  # sessão síncrona fora do laço (comandos): sem tempo real
    task = loop.create_task(_deliver(events))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop(_PENDING_KEY, None)


def _track_tenant_status() -> None:
    """Suspender, reativar e arquivar (operador) mudam `Tenant.status` pelo ORM: o app recebe
    `tenant.status_alterado` sem cada rota lembrar de avisar."""
    from app.models.tenant import Tenant  # noqa: PLC0415 - evita ciclo na importação

    @event.listens_for(Tenant.status, "set")
    def _status_set(target: Tenant, value: object, old: object, _initiator: object) -> None:
        session = object_session(target)
        if session is None or value == old or target.id is None or not isinstance(value, str):
            return
        session.info.setdefault(_PENDING_KEY, []).append(tenant_status(target.id, value))


_track_tenant_status()
