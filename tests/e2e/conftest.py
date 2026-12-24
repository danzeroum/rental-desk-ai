"""Fixtures da suíte E2E: servidor local real, Chromium headless e banco migrado.

Execução em sequência por design: um único banco de teste compartilhado; cada teste recebe
página nova com relatório de console/rede em page.report; toda falha gera screenshot.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Generator, Iterator
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from playwright.sync_api import BrowserContext, Page, sync_playwright

from tests.conftest import TEST_DATABASE_MIGRATION_URL
from tests.e2e.support import (
    OPERATOR_EMAIL,
    REPO,
    PageReport,
    ServerProcess,
    app_env,
    attach_collectors,
    ensure_user,
    free_port,
    reset_redis,
    screenshot,
    ui_login,
)

_PAGE_KEY = pytest.StashKey[Page]()


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "e2e: navegador real contra o app local completo")


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    """Migra o banco de teste uma vez por sessão (como os testes de integração)."""

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DATABASE_MIGRATION_URL", TEST_DATABASE_MIGRATION_URL)
        command.upgrade(Config(str(REPO / "alembic.ini")), "head")
    yield


@pytest.fixture(scope="session")
def live_server() -> Iterator[ServerProcess]:
    """Servidor FastAPI real em uvicorn (127.0.0.1), pronto para o navegador."""
    port = free_port()
    env = app_env(f"http://127.0.0.1:{port}")
    env["E2E_FEED_FIXTURE_DIR"] = str(REPO / "tests" / "fixtures" / "vrsync_n2")
    proc = ServerProcess(port, env)
    proc.start()
    yield proc
    proc.stop()


@pytest.fixture(scope="session")
def browser_context(live_server: ServerProcess) -> Iterator[BrowserContext]:
    """Chromium headless com contexto apontando para o servidor local."""
    pw = sync_playwright().start()
    browser = None
    context = None
    try:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(
            base_url=live_server.base_url,
            viewport={"width": 1280, "height": 900},
            locale="pt-BR",
        )
        yield context
    finally:
        if context is not None:
            context.close()
        if browser is not None:
            browser.close()
        pw.stop()


@pytest.fixture
def page(browser_context: BrowserContext, request: Any) -> Iterator[Page]:
    """Página nova; coletores ativos e relatório preso em page.report."""
    pg = browser_context.new_page()
    report = PageReport()
    attach_collectors(pg, report)
    pg.report = report  # type: ignore[attr-defined]
    request.node.stash[_PAGE_KEY] = pg
    try:
        yield pg
    finally:
        try:
            pg.close()
        finally:
            with contextlib.suppress(KeyError):
                del request.node.stash[_PAGE_KEY]


@pytest.fixture
def logged_operator_page(page: Page, live_server: ServerProcess) -> Page:
    """Operador autenticado pela interface real (com TOTP quando necessário)."""
    ensure_user(OPERATOR_EMAIL, operator=True)
    ui_login(page, live_server.base_url, OPERATOR_EMAIL)
    return page


@pytest.fixture
def clean_redis() -> None:
    """Limpa o Redis de teste para cenários que exigem fila/sessão vazias."""
    reset_redis()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: Any, call: Any) -> Generator[Any, Any, Any]:
    outcome = yield
    rep = outcome.get_result()
    if rep.failed:
        pg = item.stash.get(_PAGE_KEY, None)
        if pg is not None:
            name = re.sub(r"[^\w.-]+", "_", item.nodeid)[:80]
            with contextlib.suppress(Exception):
                screenshot(pg, name)
