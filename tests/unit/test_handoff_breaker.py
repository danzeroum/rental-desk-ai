"""Breaker do aviso sem corretor de plantao (D141): decisorio puro e testavel."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from app.workers.handoffs import NO_BROKER_LOG_WINDOW_SECONDS, _deve_anotar_sem_corretor

AGORA = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def test_primeira_ocorrencia_emite_e_registra() -> None:
    estado: dict[uuid.UUID, datetime] = {}
    chave = uuid.uuid4()
    assert _deve_anotar_sem_corretor(estado, AGORA, chave) is True
    assert estado[chave] == AGORA


def test_repeticao_dentro_da_janela_silencia() -> None:
    estado: dict[uuid.UUID, datetime] = {}
    chave = uuid.uuid4()
    assert _deve_anotar_sem_corretor(estado, AGORA, chave) is True
    assert _deve_anotar_sem_corretor(estado, AGORA + timedelta(seconds=59), chave) is False
    assert _deve_anotar_sem_corretor(estado, AGORA + timedelta(seconds=3599), chave) is False
    assert estado[chave] == AGORA  # nao atualiza o relogio


def test_apos_a_janela_permite_anovar_novamente() -> None:
    estado: dict[uuid.UUID, datetime] = {}
    chave = uuid.uuid4()
    assert _deve_anotar_sem_corretor(estado, AGORA, chave) is True
    depois = AGORA + timedelta(seconds=NO_BROKER_LOG_WINDOW_SECONDS + 1)
    assert _deve_anotar_sem_corretor(estado, depois, chave) is True
    assert estado[chave] == depois


def test_passagens_distintas_tem_janelas_proprias() -> None:
    estado: dict[uuid.UUID, datetime] = {}
    a, b = uuid.uuid4(), uuid.uuid4()
    assert _deve_anotar_sem_corretor(estado, AGORA, a) is True
    assert _deve_anotar_sem_corretor(estado, AGORA, b) is True
    assert _deve_anotar_sem_corretor(estado, AGORA, a) is False
    assert _deve_anotar_sem_corretor(estado, AGORA, b) is False
