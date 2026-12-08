# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Suíte de validação na trilha FakeLLM (D078): o motor, o banco e a fila de verdade, sem IA.

Roda os cenários que o FakeLLM lê (`fake: true`) com k=1 e exige: nenhuma violação crítica e
nenhum cenário falhando, fora os de decisão de negócio pendente (que o relatório mostra). A
mesma suíte com IA real: `python -m tests.e2e_suite --modelo S5` (ou `make e2e-live`)."""

from __future__ import annotations

import pytest
from redis.asyncio import Redis

from app.adapters.fake_llm import FakeLLM
from app.core.crypto import Keyring
from app.importer.workbook import build_workbook
from tests.e2e_suite.bancada import PROFILE, Bancada
from tests.e2e_suite.executor import (
    carregar_cenarios,
    catalogo,
    metricas,
    rodar_cenario,
    selecionar,
)
from tests.e2e_suite.oraculo import Oraculo
from tests.integration.test_pipeline import Sessions, keyring, redis  # noqa: F401 - fixtures

pytestmark = pytest.mark.integration


async def test_fake_track_has_no_failure_and_no_critical_violation(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    data = catalogo(None)
    bancada = Bancada(app_sessions, ops_sessions, redis, keyring)
    await bancada.montar(build_workbook(data), FakeLLM())
    oraculo, personas = Oraculo(data, PROFILE), set[str]()
    cenarios = selecionar(carregar_cenarios(), suites=set(), gate=False, ids=set(), fake=True)
    voltas = []
    for cenario in cenarios:
        voltas += await rodar_cenario(cenario, bancada, oraculo, "fake", 1, personas)
    m = metricas(voltas, "fake")
    assert m["criticas"] == []
    pendentes = {c.id for c in cenarios if c.pendente}
    falhas = [f for f in m["falhas"] if f[0] not in pendentes]
    assert falhas == [], falhas
    assert len(cenarios) >= 40 and {"S10", "B06", "A05", "A15"} <= {c.id for c in cenarios}
