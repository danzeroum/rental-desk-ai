"""Processo `app`: webhook, painel e API interna (FastAPI)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import FastAPI
from redis.asyncio import Redis

from app import __version__
from app.adapters.factory import (
    build_cobranca,
    build_feed_fetcher,
    build_fetcher,
    build_ficha_storage,
    build_gateway,
    build_google_calendar,
    build_keyring,
    build_link_checker,
    build_llm,
    build_mailer,
    build_media_storage,
    build_push,
    build_sheet_source,
    build_telegram,
)
from app.api import (
    atribuicao_webhook,
    cobranca_webhook,
    health,
    telegram_webhook,
    webchat,
    webhook,
)
from app.api.app import install_app_api
from app.api.app.context import AppState
from app.api.app.rate_limit import app_rate_limit
from app.api.app.sessions import AppSessionService
from app.api.middleware import TraceMiddleware
from app.core import app_events
from app.core.app_tokens import AppTokens, jwt_key
from app.core.config import Settings, get_settings
from app.core.db import create_engine
from app.core.erasure_ledger import ErasureLedger
from app.core.logging import configure_logging, get_logger
from app.core.redis import create_redis
from app.core.rls import scoped_session_factory
from app.web.auth import AuthService
from app.web.panel import install_panel
from app.workers.app_push import PushDispatcher
from app.workers.calendar_sync import CalendarSync
from app.workers.calendars import CalendarService
from app.workers.checkout import CheckoutService
from app.workers.comercial import ComercialService
from app.workers.decision_ledger import DecisionLedgerWriter
from app.workers.engine import ConversationEngine
from app.workers.handoffs import HandoffService
from app.workers.live_simulator import LiveSimulator
from app.workers.queue import WorkQueue
from app.workers.sheets import SheetSyncService
from app.workers.simulator import Simulator
from app.workers.test_drive import TestDriveService
from app.workers.visits import VisitService

log = get_logger(__name__)


def _comercial(app: FastAPI, settings: Settings) -> ComercialService:
    """D130: atendimento comercial do Tenant Zero (webhook de cobrança e painel)."""
    ledger = DecisionLedgerWriter(app.state.sessions) if settings.decision_ledger_enabled else None
    return ComercialService(
        sessions=app.state.sessions, gateway=app.state.gateway, keyring=app.state.keyring,
        mailer=app.state.mailer, public_base_url=settings.public_base_url,
        vitrine_url=settings.vitrine_public_url, telegram=app.state.telegram, ledger=ledger,
        checkout_service=CheckoutService(
            sessions=app.state.sessions, gateway=build_cobranca(settings),
            validade=timedelta(hours=settings.cobranca_validade_horas),
        ),
    )  # fmt: skip


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        app.state.db_engine = create_engine(settings)
        app.state.redis = create_redis(settings)
        app.state.sessions = scoped_session_factory(app.state.db_engine)
        app.state.queue = build_queue(app.state.redis, settings)
        app.state.keyring = build_keyring(settings)
        app.state.mailer = build_mailer(settings)
        app.state.erasure_ledger = ErasureLedger(settings.erasure_ledger_path)
        app.state.auth = AuthService(
            sessions=app.state.sessions,
            redis=app.state.redis,
            keyring=app.state.keyring,
            mailer=app.state.mailer,
            public_base_url=settings.public_base_url,
        )
        app.state.gateway = build_gateway(settings)
        app.state.telegram = build_telegram(settings)
        app.state.simulator = Simulator(
            sessions=app.state.sessions, engine=ConversationEngine(build_llm(settings)),
            redis=app.state.redis, public_base_url=settings.public_base_url,
        )  # fmt: skip
        app.state.agenda_sync = CalendarSync(
            sessions=app.state.sessions, keyring=app.state.keyring,
            api=build_google_calendar(settings),
        )  # fmt: skip
        app.state.visits = VisitService(
            sessions=app.state.sessions, gateway=app.state.gateway, keyring=app.state.keyring,
            calendars=app.state.agenda_sync, public_base_url=settings.public_base_url,
            telegram=app.state.telegram,
        )  # fmt: skip
        app.state.handoffs = HandoffService(
            sessions=app.state.sessions,
            gateway=app.state.gateway,
            keyring=app.state.keyring,
            mailer=app.state.mailer,
            telegram=app.state.telegram,
            visits=app.state.visits,
        )
        app.state.live_simulator = LiveSimulator(sessions=app.state.sessions, queue=app.state.queue)
        app.state.link_checker = build_link_checker(settings)
        app.state.feed_fetcher = build_feed_fetcher(settings)
        app.state.calendars = CalendarService(
            sessions=app.state.sessions, fetcher=build_fetcher(settings), keyring=app.state.keyring,
            mailer=app.state.mailer, public_base_url=settings.public_base_url,
        )  # fmt: skip
        app.state.sheets = SheetSyncService(
            sessions=app.state.sessions, source=build_sheet_source(settings),
            link_checker=app.state.link_checker, mailer=app.state.mailer,
            public_base_url=settings.public_base_url,
            max_properties=settings.importer_max_properties,
        )  # fmt: skip
        app.state.push = build_push(settings)
        app.state.media = build_media_storage(settings)
        app.state.ficha_fotos = build_ficha_storage(settings)
        app_events.configure(app_events.RedisEventSink(app.state.redis, PushDispatcher(
            sessions=app.state.sessions, keyring=app.state.keyring, sender=app.state.push,
        )))  # fmt: skip

        def clock() -> datetime:  # relógio do login (os testes controlam): app móvel e test-drive
            now: datetime = app.state.auth.clock()
            return now

        app.state.test_drive = TestDriveService(
            sessions=app.state.sessions, queue=app.state.queue, storage=app.state.media,
            clock=clock,
        )  # fmt: skip
        app.state.comercial = _comercial(app, settings)
        app.state.app_api = AppState(
            tokens=AppTokens(jwt_key(settings), issuer=settings.app_jwt_issuer, clock=clock),
            sessions=AppSessionService(app.state.sessions, clock), clock=clock,
            rate_limit=app_rate_limit(app.state.redis, settings),
        )  # fmt: skip
        log.info("app_iniciado", version=__version__, env=settings.env.value)
        try:
            yield
        finally:
            await app_events.drain()
            app_events.configure(None)
            await app.state.push.aclose()
            await app.state.redis.aclose()
            await app.state.db_engine.dispose()
            log.info("app_encerrado")

    app = FastAPI(
        title="rental-desk-ai",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if settings.is_production_like else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production_like else "/openapi.json",
    )
    app.add_middleware(TraceMiddleware)
    for module in (
        health, webhook, cobranca_webhook, atribuicao_webhook, telegram_webhook, webchat,
    ):  # fmt: skip
        app.include_router(module.router)
    install_panel(app)
    install_app_api(app)
    return app


def build_queue(redis: Redis, settings: Settings) -> WorkQueue:
    return WorkQueue(
        redis,
        quiet_seconds=settings.debounce_quiet_seconds,
        max_seconds=settings.debounce_max_seconds,
        rate_limit_per_minute=settings.rate_limit_per_minute,
        silence_seconds=settings.rate_limit_silence_seconds,
        tenant_rate_limit_per_minute=settings.tenant_rate_limit_per_minute,
    )
