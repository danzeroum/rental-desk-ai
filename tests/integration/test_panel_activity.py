"""Atividade do Atendimento (D127) contra o banco real e a rota `/painel/atividade`.

(a) agregação exata dos indicadores a partir de `decision_ledger` (7 e 30 dias, limites de
    horário, feriado, janela); (b) absoluto + percentual; (c) estado vazio limpo quando só há
    test-drive; (d) isolamento entre imobiliárias; (e) zero dado pessoal no HTML, com contato,
    mensagem e endereço plantados no banco; (f) anônimo vai para o login, corretor leva 403.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Final

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import DecisionLedger
from app.models.enums import MemberRole
from tests.conftest import make_settings
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_lgpd_dossier import PII, _login, _member, complete_agency

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]
URL: Final = "/painel/atividade"
NOW: Final = datetime(2026, 11, 23, 13, 0, tzinfo=UTC)
"""Segunda-feira, 10:00 em São Paulo. 30 dias = 25/10 a 23/11; 7 dias = 17/11 a 23/11."""

Row = tuple[datetime, str, str | None, list[str], bool]
ALFA_ROWS: Final[list[Row]] = [
    (datetime(2026, 11, 23, 12, 30, tzinfo=UTC), "approved", None, ["ALF-101", "ALF-102"], False),
    (datetime(2026, 11, 20, 14, 0, tzinfo=UTC), "rejected", "pedido_humano", ["ALF-101"], False),
    (datetime(2026, 11, 22, 15, 0, tzinfo=UTC), "fallback", None, ["ALF-204"], False),
    (datetime(2026, 11, 21, 15, 59, tzinfo=UTC), "skipped", "sem_disponibilidade", [], False),
    (datetime(2026, 11, 21, 16, 0, tzinfo=UTC), "approved", None, [], False),
    (datetime(2026, 11, 10, 21, 0, tzinfo=UTC), "approved", None, ["ALF-305"], False),
    (datetime(2026, 10, 24, 12, 0, tzinfo=UTC), "rejected", "pedido_humano", ["ALF-OLD"], False),
    (datetime(2026, 11, 23, 12, 0, tzinfo=UTC), "fallback", "pedido_humano", ["ALF-TD"], True),
    (datetime(2026, 11, 22, 12, 0, tzinfo=UTC), "approved", None, ["ALF-TD"], True),
]
"""Linha a linha (hora de Brasília): seg 09:30 dentro · sex 20/11 11:00 feriado · domingo ·
sáb 12:59 dentro · sáb 13:00 fora · ter 10/11 18:00 fora (só nos 30 dias) · 24/10 fora da
janela · 2 turnos de test-drive."""
BETA_ROWS: Final[list[Row]] = [
    (datetime(2026, 11, 23, 11, 0, tzinfo=UTC), "rejected", "pedido_humano", ["BET-777"], False),
]
TEST_DRIVE_ONLY: Final[list[Row]] = [r for r in ALFA_ROWS if r[4]]


@pytest.fixture
def activity_settings() -> Settings:
    return make_settings(decision_ledger_enabled=True)


@pytest.fixture
def panel(activity_settings: Settings) -> Iterator[PanelClient]:
    with panel_client(activity_settings) as client:
        client.clock.now = NOW
        yield client


async def _ledger(app: Sessions, tenant_id: uuid.UUID, rows: list[Row]) -> None:
    async with tenant_session(app, tenant_id) as session:
        for created_at, outcome, handoff, codes, test_drive in rows:
            session.add(
                DecisionLedger(
                    tenant_id=tenant_id, correlation_id=uuid.uuid4().hex, created_at=created_at,
                    is_test_drive=test_drive, validator_outcome=outcome, handoff_reason=handoff,
                    property_codes=codes,
                )
            )  # fmt: skip


def _page(panel: PanelClient, query: str = "") -> str:
    response = panel.get(URL + query)
    assert response.status_code == 200, response.text
    return response.text


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def _top(html: str) -> list[tuple[str, int]]:
    return [(c, int(n)) for c, n in re.findall(r"<tr><td>([^<]+)</td><td>(\d+)</td></tr>", html)]


async def _agency(app: Sessions, ops: Sessions, label: str) -> tuple[uuid.UUID, str]:
    agency = await complete_agency(app, ops, f"Imobiliária {label} {uuid.uuid4().hex[:5]}", NOW)
    return agency.tenant_id, agency.gestor_email


async def test_indicators_isolation_and_zero_pii(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    alfa, alfa_email = await _agency(app_sessions, ops_sessions, "Alfa")
    beta, beta_email = await _agency(app_sessions, ops_sessions, "Beta")
    await _ledger(app_sessions, alfa, ALFA_ROWS)
    await _ledger(app_sessions, beta, BETA_ROWS)

    _login(panel, alfa_email)
    page = _page(panel)
    text = _text(page)
    # (a) e (b): 30 dias, padrão.
    assert "Últimos 30 dias" in text and "(25/10/2026 a 23/11/2026)" in text
    assert "4 de 6 atendimentos fora do horário (67%)" in text
    assert "2 de 6 atendimentos com passagem ao corretor (33%)" in text
    assert 'Atendimentos reais</p><p class="numero">6</p>' in page
    assert 'Travas de proteção acionadas</p><p class="numero">2</p>' in page
    assert _top(page) == [("ALF-101", 2), ("ALF-102", 1), ("ALF-204", 1), ("ALF-305", 1)]
    assert "2 turnos de test-drive no período" in text
    assert "ALF-OLD" not in page and "ALF-TD" not in page
    assert "livro de decisões está desligado" not in text
    assert 'href="/painel/atividade"' in page and "Atividade do Atendimento" in page
    # 7 dias: a linha de 10/11 sai.
    week = _page(panel, "?dias=7")
    assert "3 de 5 atendimentos fora do horário (60%)" in _text(week)
    assert "2 de 5 atendimentos com passagem ao corretor (40%)" in _text(week)
    assert _top(week) == [("ALF-101", 2), ("ALF-102", 1), ("ALF-204", 1)]
    assert "(17/11/2026 a 23/11/2026)" in _text(week)
    fallback = _text(_page(panel, "?dias=15"))  # valor fora da lista volta aos 30 dias
    assert "4 de 6 atendimentos fora do horário (67%)" in fallback
    assert "comparado" not in text.lower() and "período anterior" not in text.lower()
    # (e) nada do que foi plantado (contato, mensagem, endereço, segredos) aparece.
    for needle in PII:
        assert needle not in page and needle not in week, needle
    # (d) isolamento: Beta só vê a própria linha.
    _login(panel, beta_email)
    other = _page(panel)
    assert "1 de 1 atendimento com passagem ao corretor (100%)" in _text(other)
    assert _top(other) == [("BET-777", 1)] and "ALF-" not in other
    assert "BET-777" not in page


async def test_empty_state_when_only_test_drive(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id, email = await _agency(app_sessions, ops_sessions, "Gama")
    await _ledger(app_sessions, tenant_id, TEST_DRIVE_ONLY)
    _login(panel, email)
    text = _text(page := _page(panel))
    assert "Sem atendimentos reais registrados nos últimos 30 dias" in text
    assert "2 turnos de test-drive no período" in text
    assert 'class="grade numeros"' not in page and "ALF-TD" not in page and "%)" not in text
    assert "Sem atendimentos reais registrados nos últimos 7 dias" in _text(_page(panel, "?dias=7"))


async def test_access_is_manager_only(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    response = panel.get(URL)
    assert response.status_code == 303 and response.headers["location"] == "/login"
    tenant_id, _ = await _agency(app_sessions, ops_sessions, "Delta")
    _, corretor = await _member(app_sessions, tenant_id, MemberRole.CORRETOR)
    _login(panel, corretor)
    assert panel.get(URL).status_code == 403
    assert 'href="/painel/atividade"' not in panel.get("/painel/passagens").text


async def test_ledger_off_is_said_on_the_page(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    with panel_client(make_settings(decision_ledger_enabled=False)) as client:
        client.clock.now = NOW
        _, email = await _agency(app_sessions, ops_sessions, "Ômega")
        _login(client, email)
        assert "livro de decisões está desligado" in _text(_page(client))
