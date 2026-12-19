"""Cockpit do operador (D122): `/operador/saude` (HTML) e `/operador/saude.json`.

Só operador: anônimo → 303 `/login`; gestor → 403 (`Operator`, como todo `/operador`).
O HTML e o JSON saem do mesmo dicionário (`app/domain/operator_health.py`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Final

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from app.domain import operator_health as oh
from app.web.common import render
from app.web.routes_operator import STATUS_NAMES, Operator
from app.workers.operator_health import collect

router = APIRouter(prefix="/operador")
NO_STORE: Final = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"}
FILTERS: Final = {"todos": "Todas", **{str(level): level.capitalize() for level in oh.Light}}
DEFAULT_FILTER: Final = "todos"


def _now(request: Request) -> datetime:
    clock = getattr(request.app.state.auth, "clock", None)
    return clock() if clock else datetime.now(UTC)


async def cockpit(request: Request, operator: Operator) -> dict[str, Any]:
    state, now = request.app.state, _now(request)
    facts, tenants = await collect(
        sessions=state.sessions, engine=state.db_engine, redis=state.redis,
        git_sha=state.settings.app_git_sha, probe_seconds=state.settings.health_timeout_seconds,
        now=now, user_id=operator.user_uuid,
    )  # fmt: skip
    return oh.build_cockpit(facts, tenants, now)


@router.get("/saude", response_class=HTMLResponse)
async def health_page(request: Request, operator: Operator, semaforo: str = "") -> Response:
    data = await cockpit(request, operator)
    chosen = semaforo if semaforo in FILTERS else DEFAULT_FILTER
    rows = [t for t in data["tenants"] if chosen == DEFAULT_FILTER or t["semaforo"] == chosen]
    now = _now(request)
    response = render(
        request, "operator/cockpit.html",
        {"d": data, "rows": rows, "filters": FILTERS, "chosen": chosen,
         "status_names": STATUS_NAMES, "now": now, "ages": _ages(data, now)},
    )  # fmt: skip
    response.headers.update(NO_STORE)
    return response


def _ages(data: dict[str, Any], now: datetime) -> dict[str, dict[str, str]]:
    """Idades legíveis ("3 d 4 h") por imobiliária, calculadas das datas do próprio JSON."""
    ages: dict[str, dict[str, str]] = {}
    for tenant in data["tenants"]:
        catalog, draft = tenant["catalogo"], tenant["rascunho_pendente"]
        approved = catalog["aprovado_em"] if catalog else None
        ages[tenant["id"]] = {
            "aprovacao": oh.age_label(_parse(approved), now),
            "rascunho": _days(draft["idade_dias"]),
            "atividade": oh.age_label(_parse(tenant["ultima_atividade"]), now),
        }
    return ages


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _days(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f} d".replace(".", ",")


@router.get("/saude.json")
async def health_json(request: Request, operator: Operator) -> Response:
    return JSONResponse(await cockpit(request, operator), headers=NO_STORE)
