"""Montagem do processo `worker` a partir da configuração."""

from __future__ import annotations

import asyncio
import socket
from datetime import UTC, datetime, timedelta

from app.adapters.factory import (
    build_cobranca,
    build_gateway,
    build_google_calendar,
    build_keyring,
    build_llm,
    build_mailer,
    build_media_storage,
    build_telegram,
    build_transcriber,
)
from app.core import app_events
from app.core.config import Settings, get_settings
from app.core.db import create_engine
from app.core.redis import create_redis
from app.core.rls import scoped_session_factory
from app.domain.messages import rate_limit_notice
from app.main import build_queue
from app.services.guardrails_entrada import GuardrailsConfig, guarda_configurada
from app.workers.app_push import configure_app_events
from app.workers.calendar_sync import CalendarSync
from app.workers.checkout import CheckoutService
from app.workers.comercial import ComercialService, carregar_catalogo
from app.workers.custos import CustosService
from app.workers.decision_ledger import DecisionLedgerWriter
from app.workers.engine import ConversationEngine
from app.workers.frescor_parceiro import FrescorCommands, FrescorParceiroService
from app.workers.handoffs import HandoffService
from app.workers.inbound_media import InboundMediaReceiver
from app.workers.pipeline import ResponsePipeline
from app.workers.processor import BatchHandler, ConversationProcessor, utcnow
from app.workers.queue import Job
from app.workers.reminders import MemberCommands, ReminderService
from app.workers.responder import send_reply
from app.workers.runner import Worker
from app.workers.visits import VisitService


def worker_pool_size(settings: Settings) -> int:
    """Conexões do worker: as conversas só usam o banco em transações curtas (a espera da IA
    fica fora delas), então metade dos laços basta; medido no teste de carga (docs/carga.md)."""
    return max(settings.db_pool_size, settings.worker_concurrency // 2 + 2)


async def run_worker(
    stop: asyncio.Event, settings: Settings | None = None, handler: BatchHandler | None = None
) -> None:
    settings = settings or get_settings()
    pool = worker_pool_size(settings)
    engine = create_engine(settings.model_copy(update={"db_pool_size": pool}))
    redis = create_redis(settings)
    sessions = scoped_session_factory(engine)
    queue = build_queue(redis, settings)
    gateway, keyring = build_gateway(settings), build_keyring(settings)
    telegram = build_telegram(settings)
    visits = VisitService(
        sessions=sessions, gateway=gateway, keyring=keyring, telegram=telegram,
        calendars=CalendarSync(
            sessions=sessions, keyring=keyring, api=build_google_calendar(settings)
        ),
        public_base_url=settings.public_base_url,
    )  # fmt: skip
    mailer = build_mailer(settings)
    handoffs = HandoffService(
        sessions=sessions, gateway=gateway, keyring=keyring, mailer=mailer,
        telegram=telegram, visits=visits,
    )  # fmt: skip
    ledger = DecisionLedgerWriter(sessions) if settings.decision_ledger_enabled else None
    carregar_catalogo()  # D130: catálogo comercial inválido derruba a subida, não a conversa
    comercial = ComercialService(
        sessions=sessions, gateway=gateway, keyring=keyring, mailer=mailer,
        public_base_url=settings.public_base_url, vitrine_url=settings.vitrine_public_url,
        ledger=ledger, telegram=telegram,
        checkout_service=CheckoutService(
            sessions=sessions, gateway=build_cobranca(settings),
            validade=timedelta(hours=settings.cobranca_validade_horas),
        ),
    )  # fmt: skip
    processor = ConversationProcessor(
        sessions=sessions,
        queue=queue,
        gateway=gateway,
        transcriber=build_transcriber(settings),
        keyring=keyring,
        handler=handler
        or ResponsePipeline(
            sessions=sessions,
            engine=ConversationEngine(
                build_llm(settings),
                guard=guarda_configurada(GuardrailsConfig.from_settings(settings)),
            ),
            gateway=gateway,
            keyring=keyring,
            public_base_url=settings.public_base_url,
            handoffs=handoffs,
            telegram=telegram,
        ),
        members=MemberCommands(
            ReminderService(
                sessions=sessions,
                gateway=gateway,
                keyring=keyring,
                public_base_url=settings.public_base_url,
            ),
            handoffs,
            FrescorCommands(
                FrescorParceiroService(sessions=sessions, keyring=keyring),
                gateway=gateway, telegram=telegram,
            ),
        ),
        telegram=telegram,
        admin_chat_ids=settings.telegram_admin_chat_id_set,
        media=InboundMediaReceiver(
            sessions=sessions, gateway=gateway, keyring=keyring,
            storage=build_media_storage(settings), clock=utcnow, telegram=telegram,
            retention_days=settings.media_retention_days,
        ),
        ledger=ledger,
        comercial=comercial,
        custos=CustosService.from_settings(sessions, settings),
    )  # fmt: skip

    async def send_notice(job: Job) -> None:
        await send_reply(
            sessions, gateway, keyring,
            tenant_id=job.tenant_id, conversation_id=job.conversation_id,
            text=rate_limit_notice(settings.rate_limit_silence_seconds),
            event_type="rate_limit_notice",
            audit_payload={"reason": "anti_abuso"}, snapshot_hash=None, now=datetime.now(UTC),
            telegram=telegram,
        )  # fmt: skip

    configure_app_events(redis, sessions, keyring, settings)
    try:
        host = socket.gethostname()
        loops = [
            Worker(queue, processor, send_notice, consumer=f"{host}-{index}").run(stop)
            for index in range(settings.worker_concurrency)
        ]
        await asyncio.gather(*loops)
    finally:
        await app_events.drain()
        await redis.aclose()
        await engine.dispose()
