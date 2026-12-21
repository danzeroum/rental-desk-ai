"""Sentinela do livro de decisoes (D141): checagem pura dos quatro cenarios."""

from __future__ import annotations

from app.domain.health import Level
from app.scheduler.alerts import silencioso_ledger_alert


def test_livro_desligado_nao_alerta() -> None:
    assert silencioso_ledger_alert(False, 10, 0) == []


def test_sem_trafego_nas_ultimas_2h_nao_alerta() -> None:
    assert silencioso_ledger_alert(True, 0, 0) == []


def test_com_registro_no_livro_nao_alerta() -> None:
    assert silencioso_ledger_alert(True, 5, 2) == []


def test_trafego_sem_registro_dispara_o_alerta() -> None:
    alerts = silencioso_ledger_alert(True, 7, 0)
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.key == "ledger:silencioso"
    assert alert.level is Level.ERROR
    assert "7 mensagens" in alert.text
    # Deduplicacao do AlertService usa chave + nivel + texto (menos numeros):
    # mesmo cenario produz o mesmo fingerprint.
    again = silencioso_ledger_alert(True, 9, 0)
    assert again[0].key == alert.key and again[0].level == alert.level
