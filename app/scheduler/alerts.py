"""Alertas ao operador (SPEC seção 10): fila acumulada, IA fora, rejeições do validador,
disco > 80%, imobiliária sem mensagens, datas vencidas, qualidade do número e backup.

A cada rodada, um único e-mail com os alertas novos; o mesmo alerta (mesma chave, mesmo nível
e mesmo texto a menos dos números) não se repete por 12 h. Tudo também vai para o log
(`alerta_operacional`).
"""

from __future__ import annotations

import json
import shutil
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Final

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.adapters.mailer import Mailer, MailError
from app.core.logging import get_logger
from app.core.rls import global_session, tenant_session
from app.domain import custos
from app.domain.health import (
    Alert,
    Level,
    PlatformInput,
    assess,
    assess_platform,
    fingerprint,
)
from app.models import Tenant
from app.workers.brokers import operator_emails
from app.workers.health import collect, dead_jobs_by_tenant
from app.workers.queue import STREAM_NORMAL, STREAM_PRIORITY

ALERT_EVERY_SECONDS: Final = 300
REPEAT_AFTER_SECONDS: Final = 12 * 3600
HEARTBEAT_KEY: Final = "rd:heartbeat:backup"
log = get_logger(__name__)
Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def silencioso_ledger_alert(
    enabled: bool, mensagens_recebidas: int, registros_livro: int
) -> list[Alert]:
    """D141: livro ligado com trafego e sem nenhum registro => alerta (decidivel puro p/ testes)."""
    if not enabled or mensagens_recebidas <= 0 or registros_livro > 0:
        return []
    return [
        Alert(
            "ledger:silencioso",
            Level.ERROR,
            f"Livro de decisoes silencioso: {mensagens_recebidas} mensagens nas últimas 2 h "
            "sem nenhum registro no livro.",
        )
    ]


def cost_cap_nivel(gasto: Decimal, teto: Decimal) -> str | None:
    """Estado do teto de custo para UM tenant (puro, decidivel em teste).

    Replica a maquina de estados de ``app.domain.custos`` (70%/100%) sem numeros
    fracionarios: comparacoes cruzadas inteiras evitam float. ``None`` significa
    "sem alerta" (abaixo de 70%, teto invalido ou ausente).
    """
    if teto <= 0:
        return None
    if gasto >= teto:
        return "atingido"
    if gasto * 100 >= teto * 70:
        return "alerta_70"
    return None


def cost_cap_redis_key(tenant_id: str, nivel: str, ano_mes: str) -> str:
    """Chave persistente do gate de idempotencia: 1 aviso por (tenant, estado, mes).

    Formato fixado em contrato: ``btv:alert:cost_cap:<tenant>:<estado>:<YYYY-MM>``.
    """
    return f"btv:alert:cost_cap:{tenant_id}:{nivel}:{ano_mes}"


def cost_cap_mensagem(nome: str, nivel: str, gasto: Decimal, teto: Decimal) -> str:
    """Texto do alerta (Zero-PII): nome da imobiliaria, estado e valores em reais."""
    return f"Teto de custo ({nivel}): {nome} — gasto R$ {gasto} de R$ {teto}"


class AlertService:
    def __init__(
        self,
        *,
        sessions: async_sessionmaker[AsyncSession],
        ops_engine: AsyncEngine,
        redis: Redis,
        mailer: Mailer,
        public_base_url: str,
        disk_path: str = "/",
        clock: Clock = _utcnow,
        decision_ledger_enabled: bool = False,
    ) -> None:
        self.sessions, self.ops_engine, self.redis, self.mailer = (
            sessions,
            ops_engine,
            redis,
            mailer,
        )
        self.panel_url = f"{public_base_url.rstrip('/')}/operador"
        self.disk_path, self.clock = disk_path, clock
        self.decision_ledger_enabled = decision_ledger_enabled

    async def platform(self) -> PlatformInput:
        backlog = sum([int(await self.redis.xlen(s)) for s in (STREAM_NORMAL, STREAM_PRIORITY)])
        usage = shutil.disk_usage(self.disk_path)
        raw = await self.redis.get(HEARTBEAT_KEY)
        beat = json.loads(raw) if raw else {}
        at = datetime.fromtimestamp(int(beat["at"]), tz=UTC) if beat.get("at") else None
        return PlatformInput(backlog, usage.used / usage.total, at, bool(beat.get("remote")))

    async def _tenant_ids(self) -> list[uuid.UUID]:
        async with self.ops_engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT id FROM tenant WHERE status IN ('active', 'shadow') ORDER BY name")
            )
            return [row[0] for row in rows]

    async def tenant_alerts(self, now: datetime) -> list[Alert]:
        dead = await dead_jobs_by_tenant(self.redis)
        alerts = []
        for tenant_id in await self._tenant_ids():
            async with tenant_session(self.sessions, tenant_id) as session:
                tenant = await session.get(Tenant, tenant_id)
            if tenant is None:
                continue
            snap = await collect(
                self.sessions, tenant, dead_jobs=dead.get(str(tenant_id), 0), now=now
            )
            health = assess(snap.data, now)
            if health.level is not Level.OK:
                reasons = "; ".join(health.reasons)
                alerts.append(
                    Alert(f"tenant:{tenant_id}", health.level, f"{tenant.name}: {reasons}")
                )
        return alerts

    async def run(self) -> int:
        """Uma rodada; devolve quantos alertas novos foram avisados."""
        now = self.clock()
        alerts = (
            assess_platform(await self.platform(), now)
            + await self.tenant_alerts(now)
            + await self._silent_ledger(now)
            + await self._cost_cap_alerts(now)
        )
        fresh = [a for a in alerts if await self._is_new(a)]
        for alert in alerts:
            emit = log.warning if alert in fresh else log.debug
            emit("alerta_operacional", key=alert.key, level=str(alert.level), text=alert.text)
        if fresh:
            await self._notify(fresh)
        return len(fresh)

    async def _silent_ledger(self, now: datetime) -> list[Alert]:
        """Checagem do sentinela (D141), usando as contagens agregadas da instancia."""
        if not self.decision_ledger_enabled:
            return []
        since = now - timedelta(hours=2)
        async with self.ops_engine.connect() as conn:
            msgs = int(
                await conn.scalar(
                    text(
                        "SELECT count(*) FROM audit_log WHERE event_type = 'message_received' "
                        "AND created_at >= :since"
                    ),
                    {"since": since},
                )
                or 0
            )
            regs = int(
                await conn.scalar(
                    text("SELECT count(*) FROM decision_ledger WHERE created_at >= :since"),
                    {"since": since},
                )
                or 0
            )
        return silencioso_ledger_alert(True, msgs, regs)

    async def _cost_cap_alerts(self, now: datetime) -> list[Alert]:
        """Push do disjuntor de custo (D135/D139), idempotente por (tenant, estado, mes).

        Gate em Redis (SETNX, TTL 3024000 s) com chave ``cost_cap_redis_key``; a maquina
        de estados vem de ``cost_cap_nivel``. Tudo fail-open: erro na consulta so vira log.
        """
        out: list[Alert] = []
        ym = now.strftime("%Y-%m")
        try:
            async with self.ops_engine.connect() as conn:
                rows = await conn.execute(
                    text(
                        "SELECT t.id AS tid, t.name AS nome, "
                        "t.cost_cap_monthly_brl::text AS teto, "
                        "COALESCE(SUM(c.cost_brl), 0)::text AS gasto "
                        "FROM tenant t "
                        "LEFT JOIN cost_events c "
                        "ON c.tenant_id = t.id AND c.is_test_drive = false "
                        "AND c.created_at >= :mes_ini "
                        "WHERE t.status IN ('active', 'shadow') "
                        "AND t.cost_cap_monthly_brl IS NOT NULL "
                        "GROUP BY t.id, t.name, t.cost_cap_monthly_brl"
                    ),
                    {"mes_ini": custos.inicio_do_mes(now)},
                )
        except SQLAlchemyError as exc:
            log.warning("costcap_indisponivel", error_type=type(exc).__name__)
            return out
        for r in rows.mappings():
            nivel = cost_cap_nivel(Decimal(r["gasto"]), Decimal(r["teto"]))
            if nivel is None:
                continue
            chave = cost_cap_redis_key(str(r["tid"]), nivel, ym)
            if not await self.redis.set(chave, "1", nx=True, ex=3024000):
                continue
            level = Level.ERROR if nivel == "atingido" else Level.ALERT
            out.append(
                Alert(
                    f"costcap:{r['tid']}:{nivel}:{ym}",
                    level,
                    cost_cap_mensagem(
                        r["nome"] or str(r["tid"]), nivel, Decimal(r["gasto"]), Decimal(r["teto"])
                    ),
                )
            )
        return out

    async def _is_new(self, alert: Alert) -> bool:
        key = f"rd:alert:{alert.key}:{fingerprint(alert)}"
        return bool(await self.redis.set(key, "1", nx=True, ex=REPEAT_AFTER_SECONDS))

    async def _notify(self, alerts: list[Alert]) -> None:
        async with global_session(self.sessions) as session:
            emails = await operator_emails(session)
        errors = sum(a.level is Level.ERROR for a in alerts)
        suffix = f" — {errors} erro(s)" if errors else ""
        subject = f"[Assistente Certo] {len(alerts)} alerta(s){suffix}"
        lines = [f"- [{a.level}] {a.text}" for a in alerts]
        body = "\n".join(lines) + f"\n\nPainel: {self.panel_url}\n"
        for email in emails:
            try:
                await self.mailer.send(email, subject, body)
            except MailError:
                log.warning("alerta_email_falhou")
