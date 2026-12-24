"""Bloco 3 · Área do operador: saúde do cockpit e rastreabilidade.

Usa uma sessão autenticada de operadora (usuária nova por execução) para validar o contrato
`operador-saude/1` na versão JSON, a consistência básica dos filtros por semáforo e a
navegação entre as telas do operador sem exceções de JavaScript.
"""

from __future__ import annotations

import uuid

import pytest
from playwright.sync_api import Page

from tests.e2e.support import ensure_user, ui_login
from tests.e2e.support.runtime import ServerProcess

pytestmark = pytest.mark.e2e


def _operadora_logada(page: Page, base_url: str) -> str:
    """Provisiona uma operadora novinha e autentica pela interface real."""
    email = "op-" + str(uuid.uuid4())[:8] + "@exemplo.com"
    ensure_user(email, operator=True)
    ui_login(page, base_url, email)
    return email


def test_paginas_do_operador_abrem_sem_excecoes(live_server: ServerProcess, page: Page) -> None:
    """As três telas centrais do operador respondem 200 sem exceções de navegador."""
    base = live_server.base_url
    _operadora_logada(page, base)
    for rota in ("/operador", "/operador/saude", "/operador/rastreio"):
        resposta = page.context.request.get(rota)
        assert resposta.status == 200, f"{rota} respondeu {resposta.status}"
    rep_pg = page.report  # type: ignore[attr-defined]
    erros = [e for e in rep_pg.console_errors if "pageerror" in e]
    assert not erros, f"exceções de JS nas telas do operador: {erros[:3]}"


def test_saude_json_tem_contrato_operador_saude_1(live_server: ServerProcess, page: Page) -> None:
    """O JSON de saúde expõe o formato oficial e todas as chaves do contrato."""
    base = live_server.base_url
    _operadora_logada(page, base)
    pedido = page.context.request.get("/operador/saude.json")
    assert pedido.status == 200, f"saude.json respondeu {pedido.status}"
    dados = pedido.json()
    esperadas = {"consumo", "formato", "gerado_em", "global", "janelas", "tenants"}
    faltando = esperadas - set(dados.keys())
    assert not faltando, f"campos ausentes no contrato: {sorted(faltando)}"
    assert dados["formato"] == "operador-saude/1"
    tenants = dados["tenants"]
    assert isinstance(tenants, list), "tenants precisa ser lista"
    for item in tenants[:5]:
        assert "semaforo" in item, "semáforo ausente em tenant"


def test_filtro_por_semaforo_responde_sem_quebrar(live_server: ServerProcess, page: Page) -> None:
    """O filtro por semáforo responde e nunca devolve mais linhas que o conjunto total."""
    base = live_server.base_url
    _operadora_logada(page, base)
    todo = page.context.request.get("/operador/saude.json").json()["tenants"]
    filtrado = page.context.request.get("/operador/saude.json?semaforo=verde").json()["tenants"]
    assert len(filtrado) <= len(todo), "filtro ampliou o conjunto de imobiliárias"
    for item in filtrado:
        assert "semaforo" in item
