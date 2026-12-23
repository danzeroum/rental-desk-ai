"""Fonte única de versão (N+1): APP_VERSION manda em produção; fallback só para dev."""

from __future__ import annotations

import importlib

import pytest

import app


def test_version_vem_do_ambiente_quando_configurado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_VERSION", "1.0.4-teste")
    importlib.reload(app)
    assert app.__version__ == "1.0.4-teste"


def test_version_fallback_dev_sem_ambiente(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_VERSION", raising=False)
    importlib.reload(app)
    assert app.__version__ == app.FALLBACK_VERSION == "dev"
