"""Montagem do processo `scheduler` a partir da configuração."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.adapters.factory import (
    build_fetcher,
    build_gateway,
    build_keyring,
    build_link_checker,
    build_mailer,
    build_media_storage,
    build_sheet_source,
)
from app.core import app_events
from app.core.config import TIMEZONE, Settings, get_settings
from app.core.db import async_url, create_engine
from app.core.redis import create_redis
from app.core.rls import scoped_session_factory
from app.main import build_queue
from app.scheduler.alerts import ALERT_EVERY_SECONDS, AlertService
from app.scheduler.quality import QUALITY_EVERY_SECONDS, refresh_quality, tenants_with_number
from app.scheduler.recovery import RECOVERY_EVERY_SECONDS, reschedule_stuck
from app.scheduler.runner import (
    Job,
    Scheduler,
    active_tenants,
    tenants_with,
    tenants_with_due_holds,
    tenants_with_open_handoffs,
)
from app.workers import agenda, manutencao_unidade
from app.workers.app_push import configure_app_events
from app.workers.calendars import SYNC_EVERY_SECONDS, CalendarService
from app.workers.comercial import AVISOS_EVERY_SECONDS, ComercialService
from app.workers.custos import run_cota_telemetria
from app.workers.decision_ledger import PURGE_EVERY_SECONDS as LEDGER_PURGE_SECONDS
from app.workers.decision_ledger import purge_expired
from app.workers.demo_purge import purge_demo_tenants
from app.workers.frescor_parceiro import SYNC_EVERY_SECONDS as FRESCOR_ICAL_EVERY_SECONDS
from app.workers.frescor_parceiro import FrescorParceiroService
from app.workers.handoffs import HandoffService
from app.workers.media_purge import PURGE_EVERY_SECONDS, run_media_purge
from app.workers.reminders import ReminderService, reminder_due
from app.workers.reports import ReportService, report_due
from app.workers.retention import RETENTION_CHECK_SECONDS, run_retention
from app.workers.sheets import SheetSyncService
from app.workers.test_drive import PURGE_EVERY_SECONDS as TEST_DRIVE_EVERY_SECONDS
from app.workers.test_drive import TestDriveService

ESCALATION_EVERY_SECONDS = 60
REMINDER_CHECK_SECONDS = 300
REMINDER_KEY_SECONDS = 2 * 24 * 3600
DEMO_PURGE_CHECK_SECONDS = 900
TEST_DRIVE_PURGE_SECONDS = TEST_DRIVE_EVERY_SECONDS
HOLD_EXPIRY_EVERY_SECONDS = 300


def ledger_purge_job(ops_engine: AsyncEngine, settings: Settings) -> Job:
    """D123: linhas do livro de decisões mais velhas que DECISION_LEDGER_RETENTION_DAYS, em
    lotes de DECISION_LEDGER_PURGE_BATCH_SIZE (vale também com o livro desligado)."""

    async def purge() -> int:
        return await purge_expired(
            ops_engine, now=datetime.now(UTC),
            retention_days=settings.decision_ledger_retention_days,
            batch_size=settings.decision_ledger_purge_batch_size,
        )  # fmt: skip

    return Job("expurgo_livro_decisoes", LEDGER_PURGE_SECONDS, purge)


def unidade_quarto_jobs(ops_engine: AsyncEngine, settings: Settings) -> list[Job]:
    """D135: expurgo de telemetria do QR e de custos aos RETENTION_DAYS (D048), com o papel de
    operações (tabelas append-only para a aplicação), e o frescor dos parceiros (DMN-07)."""

    async def purge() -> int:
        apagadas = await manutencao_unidade.purge_expired(
            ops_engine, now=datetime.now(UTC), retention_days=settings.retention_days,
            batch_size=settings.decision_ledger_purge_batch_size,
        )  # fmt: skip
        return sum(apagadas.values())

    async def freshness() -> int:
        return await manutencao_unidade.refresh_freshness(ops_engine, now=datetime.now(UTC))

    return [
        Job("expurgo_unidade_quarto", manutencao_unidade.PURGE_EVERY_SECONDS, purge),
        Job("frescor_parceiros", manutencao_unidade.FRESHNESS_EVERY_SECONDS, freshness),
    ]


def frescor_ical_job(ops_engine: AsyncEngine, frescor: FrescorParceiroService) -> Job:
    """D136: iCal do parceiro curado alimenta a DMN-07 (frescor de 24 h)."""

    async def sync() -> int:
        tenants = await tenants_with(ops_engine, "partner_curated_links")
        return sum([await frescor.sync_tenant(t) for t in tenants])

    return Job("frescor_parceiros_ical", FRESCOR_ICAL_EVERY_SECONDS, sync)


def comercial_job(ops_engine: AsyncEngine, service: ComercialService) -> Job:
    """D130: avisos do Tenant Zero que ficaram para a abertura do expediente (DMN-03)."""

    async def avisos() -> int:
        return await service.enviar_avisos_pendentes(ops_engine)

    return Job("avisos_comerciais", AVISOS_EVERY_SECONDS, avisos)


async def send_daily_reminders(
    redis: Redis, ops_engine: AsyncEngine, service: ReminderService
) -> int:
    """Uma vez por dia e por imobiliária, entre 9h e 18h (trava no Redis com a data local)."""
    now = service.clock()
    if not reminder_due(now):
        return 0
    day = now.astimezone(TIMEZONE).date().isoformat()
    sent = 0
    for tenant_id in await active_tenants(ops_engine):
        if await redis.set(f"rd:reminder:{tenant_id}:{day}", "1", nx=True, ex=REMINDER_KEY_SECONDS):
            sent += await service.send(tenant_id)
    return sent


async def send_weekly_reports(ops_engine: AsyncEngine, service: ReportService) -> int:
    """Segunda, 8h-18h: um relatório por imobiliária e semana (o banco garante a unicidade)."""
    if not report_due(service.clock()):
        return 0
    sent = 0
    for tenant_id in await active_tenants(ops_engine):
        sent += await service.weekly(tenant_id) is not None
    return sent


async def run_scheduler(stop: asyncio.Event, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    if settings.database_ops_url is None:
        raise RuntimeError("DATABASE_OPS_URL é obrigatória no scheduler (consulta global)")
    engine = create_engine(settings)
    ops_engine = create_async_engine(async_url(str(settings.database_ops_url)), poolclass=NullPool)
    redis = create_redis(settings)
    sessions, gateway, keyring = (
        scoped_session_factory(engine),
        build_gateway(settings),
        build_keyring(settings),
    )
    mailer = build_mailer(settings)
    service = HandoffService(sessions=sessions, gateway=gateway, keyring=keyring, mailer=mailer)
    configure_app_events(redis, sessions, keyring, settings)

    async def escalate_all() -> int:
        actions = 0
        for tenant_id in await tenants_with_open_handoffs(ops_engine):
            actions += await service.escalate(tenant_id)
        return actions

    async def quality_all() -> int:
        tenants = await tenants_with_number(ops_engine)
        return sum([await refresh_quality(sessions, gateway, keyring, t) for t in tenants])

    reminders = ReminderService(
        sessions=sessions,
        gateway=gateway,
        keyring=keyring,
        public_base_url=settings.public_base_url,
    )

    reports = ReportService(
        sessions=sessions,
        mailer=mailer,
        public_base_url=settings.public_base_url,
        gateway=gateway,
        keyring=keyring,
    )

    async def report_all() -> int:
        return await send_weekly_reports(ops_engine, reports)

    async def cota_report_all() -> int:
        """PR B · btv-meter: resumo semanal Zero-PII dos pilotos sob cota."""
        return await run_cota_telemetria(sessions, ops_engine)

    alerts = AlertService(
        sessions=sessions,
        ops_engine=ops_engine,
        redis=redis,
        mailer=mailer,
        public_base_url=settings.public_base_url,
        decision_ledger_enabled=settings.decision_ledger_enabled,
    )

    queue = build_queue(redis, settings)
    calendars = CalendarService(
        sessions=sessions,
        fetcher=build_fetcher(settings),
        keyring=keyring,
        mailer=mailer,
        public_base_url=settings.public_base_url,
    )
    sheets = SheetSyncService(
        sessions=sessions,
        source=build_sheet_source(settings),
        link_checker=build_link_checker(settings),
        mailer=mailer,
        public_base_url=settings.public_base_url,
        max_properties=settings.importer_max_properties,
    )

    async def sync_calendars() -> int:
        return sum(
            [
                await calendars.sync_tenant(t)
                for t in await tenants_with(ops_engine, "calendar_feed")
            ]
        )

    async def sync_sheets() -> int:
        tenants = await tenants_with(ops_engine, "sheet_link")
        return sum([await sheets.sync(t) is not None for t in tenants])

    async def recover() -> int:
        return await reschedule_stuck(ops_engine, queue)

    media_storage = build_media_storage(settings)

    async def purge_demos() -> int:
        return await purge_demo_tenants(
            redis, ops_engine, sessions, now=datetime.now(UTC), storage=media_storage
        )

    test_drive = TestDriveService(sessions=sessions, queue=queue, storage=media_storage)

    async def purge_test_drives() -> int:
        """D106: links do test-drive vencidos têm as conversas apagadas a cada 5 min."""
        return await test_drive.purge_expired(ops_engine)

    async def expire_holds() -> int:
        """D085: pré-agendamento vencido sem confirmação do corretor vira `expired`."""
        now = datetime.now(UTC)
        expired = 0
        for tenant_id in await tenants_with_due_holds(ops_engine):
            expired += len(await agenda.expire_due(sessions, tenant_id, now=now))
        return expired

    async def retain() -> int:
        return await run_retention(
            redis, ops_engine, sessions, now=datetime.now(UTC), days=settings.retention_days
        )

    async def purge_media() -> int:
        """D101: imagens do chat vencidas (MEDIA_RETENTION_DAYS) saem do disco."""
        return await run_media_purge(ops_engine, sessions, media_storage, now=datetime.now(UTC))

    async def remind_all() -> int:
        return await send_daily_reminders(redis, ops_engine, reminders)

    jobs = [
        Job("escalonamento", ESCALATION_EVERY_SECONDS, escalate_all),
        Job("qualidade_numero", QUALITY_EVERY_SECONDS, quality_all),
        Job("lembrete_9h", REMINDER_CHECK_SECONDS, remind_all),
        Job("relatorio_semanal", REMINDER_CHECK_SECONDS, report_all),
        Job("cota_pilotos_semanal", REMINDER_CHECK_SECONDS, cota_report_all),
        Job("alertas", ALERT_EVERY_SECONDS, alerts.run),
        Job("recuperacao", RECOVERY_EVERY_SECONDS, recover),
        Job("calendarios", SYNC_EVERY_SECONDS, sync_calendars),
        Job("planilha_google", SYNC_EVERY_SECONDS, sync_sheets),
        frescor_ical_job(
            ops_engine,
            FrescorParceiroService(
                sessions=sessions, keyring=keyring, fetcher=build_fetcher(settings)
            ),
        ),
        Job("limpeza_demo", DEMO_PURGE_CHECK_SECONDS, purge_demos),
        Job("expurgo_test_drive", TEST_DRIVE_PURGE_SECONDS, purge_test_drives),
        Job("retencao", RETENTION_CHECK_SECONDS, retain),
        Job("expurgo_midias", PURGE_EVERY_SECONDS, purge_media),
        ledger_purge_job(ops_engine, settings),
        *unidade_quarto_jobs(ops_engine, settings),
        Job("pre_agendamentos", HOLD_EXPIRY_EVERY_SECONDS, expire_holds),
        comercial_job(
            ops_engine,
            ComercialService(
                sessions=sessions,
                gateway=gateway,
                keyring=keyring,
                mailer=mailer,
                public_base_url=settings.public_base_url,
            ),
        ),
    ]
    scheduler = Scheduler(redis, jobs)
    try:
        await scheduler.run(stop)
    finally:
        await app_events.drain()
        await redis.aclose()
        await engine.dispose()
        await ops_engine.dispose()
