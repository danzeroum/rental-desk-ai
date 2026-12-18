"""Cockpit do operador `/operador/saude` (D122): semáforo por imobiliária e bloco global.

Puro, sem I/O: recebe fatos já lidos (`app/workers/operator_health.py`) e devolve o
dicionário do formato `operador-saude/1`, o mesmo do HTML e do JSON. Nada de pessoa: nem
telefone, nome, e-mail ou texto de cliente; nem endereço/CEP de imóvel (D101), URL de feed,
segredo ou chave. O nome é o da imobiliária (cliente do produto), já exibido em `/operador`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Final

from app.domain import metering

FORMAT: Final = "operador-saude/1"
RECENT_ERROR_WINDOW_HOURS: Final = 24
PENDING_DRAFT_WARN_DAYS: Final = 7
STALE_CATALOG_WARN_DAYS: Final = 90
NOT_INFORMED: Final = "não informado"
SHORT_HASH: Final = 12

RECENT_ERROR_WINDOW: Final = timedelta(hours=RECENT_ERROR_WINDOW_HOURS)
PENDING_DRAFT_WARN: Final = timedelta(days=PENDING_DRAFT_WARN_DAYS)
STALE_CATALOG_WARN: Final = timedelta(days=STALE_CATALOG_WARN_DAYS)

ACTIVE_STATUS: Final = "active"
STATUSES: Final = ("onboarding", "shadow", "active", "suspended", "archived")


class Light(StrEnum):
    RED = "vermelho"
    YELLOW = "amarelo"
    GREEN = "verde"


LIGHT_ORDER: Final = {Light.RED: 0, Light.YELLOW: 1, Light.GREEN: 2}

REASON_NO_CATALOG: Final = "atendendo sem catálogo aprovado"
REASON_OPEN_ERRORS: Final = "erro crítico agora (fila de falhas ou mensagem parada)"
REASON_RECENT_ERROR: Final = f"erro crítico nas últimas {RECENT_ERROR_WINDOW_HOURS} h"
REASON_DRAFT: Final = f"rascunho de catálogo pendente há {PENDING_DRAFT_WARN_DAYS} dias ou mais"
REASON_STALE: Final = f"catálogo aprovado há {STALE_CATALOG_WARN_DAYS} dias ou mais"
REASON_PAUSED: Final = "assistente pausado"
REASON_FALLBACK_CRIT: Final = (
    f"fallback/recusa do validador em {metering.FALLBACK_CRIT_PCT:g} % ou mais dos turnos reais"
)
REASON_FALLBACK_WARN: Final = (
    f"fallback/recusa do validador em {metering.FALLBACK_WARN_PCT:g} % ou mais dos turnos reais"
)


@dataclass(frozen=True)
class Probe:
    ok: bool
    latency_ms: int | None


@dataclass(frozen=True)
class TenantFacts:
    tenant_id: str
    name: str
    status: str
    paused_at: datetime | None
    catalog_version: int | None
    catalog_hash: str | None
    catalog_approved_at: datetime | None
    oldest_draft_at: datetime | None
    last_activity_at: datetime | None
    demos_active: int
    demos_total: int
    last_critical_error_at: datetime | None
    """Último erro crítico com hora (mensagem não entregue ao cliente, status `failed`)."""
    open_critical: int = 0
    """Erros críticos de agora, sem hora: tarefa na fila de falhas, mensagem parada."""
    usage: metering.TenantUsage = field(default_factory=metering.TenantUsage)
    """Consumo da janela de 30 dias, do livro de decisões (D124)."""


@dataclass(frozen=True)
class GlobalFacts:
    postgres: Probe
    redis: Probe
    git_sha: str | None
    import_errors_24h: int


def light(facts: TenantFacts, now: datetime) -> tuple[Light, list[str]]:
    """Vermelho: atendendo sem catálogo aprovado, erro crítico recente ou fallback/recusa em
    10 %+ dos turnos reais. Amarelo: rascunho pendente há 7 d+, catálogo aprovado há 90 d+,
    pausa ou fallback/recusa em 5 %+. Verde: o resto. Fallback só conta com 20+ turnos reais."""
    red: list[str] = []
    if facts.status == ACTIVE_STATUS and facts.catalog_version is None:
        red.append(REASON_NO_CATALOG)
    if facts.open_critical:
        red.append(REASON_OPEN_ERRORS)
    error_at = facts.last_critical_error_at
    if error_at is not None and now - error_at < RECENT_ERROR_WINDOW:
        red.append(REASON_RECENT_ERROR)
    fallback = metering.fallback_level(facts.usage.real)
    if fallback is metering.FallbackLevel.CRIT:
        red.append(REASON_FALLBACK_CRIT)
    yellow: list[str] = []
    if facts.oldest_draft_at is not None and now - facts.oldest_draft_at >= PENDING_DRAFT_WARN:
        yellow.append(REASON_DRAFT)
    approved = facts.catalog_approved_at
    if approved is not None and now - approved >= STALE_CATALOG_WARN:
        yellow.append(REASON_STALE)
    if facts.paused_at is not None:
        yellow.append(REASON_PAUSED)
    if fallback is metering.FallbackLevel.WARN:
        yellow.append(REASON_FALLBACK_WARN)
    level = Light.RED if red else Light.YELLOW if yellow else Light.GREEN
    return level, red + yellow


def age_days(moment: datetime | None, now: datetime) -> float | None:
    """Idade em dias com uma casa (6,9 d não vira 7)."""
    if moment is None:
        return None
    return int((now - moment).total_seconds() / 8640) / 10


def age_label(moment: datetime | None, now: datetime) -> str:
    if moment is None:
        return "—"
    minutes = max(int((now - moment).total_seconds() // 60), 0)
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days} d {hours} h"
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _iso(moment: datetime | None) -> str | None:
    return moment.astimezone(UTC).isoformat(timespec="seconds") if moment else None


def tenant_links(tenant_id: str) -> dict[str, str]:
    base = f"/operador/imobiliarias/{tenant_id}"
    return {"detalhe": base, "demos": "/operador/demo", "dossie": f"{base}/dossie-lgpd"}


def tenant_block(facts: TenantFacts, now: datetime) -> dict[str, Any]:
    level, reasons = light(facts, now)
    catalog = None
    if facts.catalog_version is not None:
        catalog = {
            "versao": facts.catalog_version,
            "hash_curto": (facts.catalog_hash or "")[:SHORT_HASH] or None,
            "aprovado_em": _iso(facts.catalog_approved_at),
            "idade_aprovacao_dias": age_days(facts.catalog_approved_at, now),
        }
    return {
        "id": facts.tenant_id,
        "nome": facts.name,
        "situacao": facts.status,
        "pausada_em": _iso(facts.paused_at),
        "semaforo": str(level),
        "motivos": reasons,
        "catalogo": catalog,
        "rascunho_pendente": {
            "existe": facts.oldest_draft_at is not None,
            "idade_dias": age_days(facts.oldest_draft_at, now),
        },
        "ultima_atividade": _iso(facts.last_activity_at),
        "demos": {"ativos": facts.demos_active, "total": facts.demos_total},
        "consumo": metering.tenant_block(facts.usage),
        "links": tenant_links(facts.tenant_id),
    }


def _probe(probe: Probe) -> dict[str, Any]:
    return {"ok": probe.ok, "latencia_ms": probe.latency_ms}


def global_block(facts: GlobalFacts, tenants: Sequence[dict[str, Any]]) -> dict[str, Any]:
    by_status = Counter(t["situacao"] for t in tenants)
    lights = Counter(t["semaforo"] for t in tenants)
    return {
        "postgres": _probe(facts.postgres),
        "redis": _probe(facts.redis),
        "versao_git": (facts.git_sha or "").strip() or NOT_INFORMED,
        "imobiliarias_por_situacao": {s: by_status.get(s, 0) for s in STATUSES},
        "test_drive_links_ativos": sum(t["demos"]["ativos"] for t in tenants),
        "erros_importacao_24h": facts.import_errors_24h,
        "semaforo": {str(level): lights.get(str(level), 0) for level in Light},
    }


def build_cockpit(
    facts: GlobalFacts, tenants: Sequence[TenantFacts], now: datetime
) -> dict[str, Any]:
    blocks = sorted(
        (tenant_block(t, now) for t in tenants),
        key=lambda b: (LIGHT_ORDER[Light(b["semaforo"])], b["nome"].casefold()),
    )
    return {
        "formato": FORMAT,
        "gerado_em": _iso(now),
        "janelas": {
            "erros_recentes_horas": RECENT_ERROR_WINDOW_HOURS,
            "rascunho_pendente_dias": PENDING_DRAFT_WARN_DAYS,
            "catalogo_antigo_dias": STALE_CATALOG_WARN_DAYS,
            "consumo": metering.windows(),
        },
        "global": global_block(facts, blocks),
        "consumo": metering.global_block([t.usage for t in tenants]),
        "tenants": blocks,
    }
