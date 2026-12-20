"""Atividade do Atendimento (D127): o que o assistente respondeu, lido do livro de decisões."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from app.core.config import TIMEZONE
from app.domain.activity import PERIOD_DAYS, period_days
from app.domain.render import br_date
from app.web.common import render
from app.web.context import ManagerCtx
from app.workers.activity import load_activity
from app.workers.proposals import proposal_stats, share_stats

router = APIRouter(prefix="/painel")


@router.get("/atividade", response_class=HTMLResponse)
async def activity(request: Request, ctx: ManagerCtx, dias: str | None = None) -> Response:
    days = period_days(dias)
    today = ctx.now().astimezone(TIMEZONE).date()
    first = today - timedelta(days=days - 1)
    start = datetime.combine(first, datetime.min.time(), tzinfo=TIMEZONE)
    end = datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=TIMEZONE)
    async with ctx.db() as session:
        data = await load_activity(session, ctx.tenant_id, (start, end))
        proposals = await proposal_stats(session, ctx.tenant_id, (start, end))
        sharing = await share_stats(session, ctx.tenant_id, first)
    return render(
        request, "panel/atividade.html",
        {
            "s": data.summary, "test_drive": data.test_drive_turns, "dias": days,
            "periods": PERIOD_DAYS, "range": f"{br_date(first)} a {br_date(today)}",
            "ledger_on": request.app.state.settings.decision_ledger_enabled,
            "propostas": proposals, "divulgacao": sharing,
        },
    )  # fmt: skip
