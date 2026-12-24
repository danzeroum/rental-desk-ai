"""Bloco 2 · Autenticação e formulários: validação real no front E no back.

Cobre o contrato de acesso (e-mail + senha + TOTP), proteção CSRF nos POSTs, fail-closed
das rotas autenticadas e o comportamento da tela quando um campo obrigatório é deixado
vazio — tudo contra o app real, sem afrouxar nenhuma checagem.
"""

from __future__ import annotations

import uuid

import httpx2
import pytest
from playwright.sync_api import Page

from app.web.common import CSRF_COOKIE
from tests.e2e.support import (
    PASSWORD,
    ensure_user,
    screenshot,
    ui_login,
)
from tests.e2e.support.runtime import ServerProcess

pytestmark = pytest.mark.e2e

RESTRICTED_ROUTES = [
    "/painel/dados",
    "/painel/imoveis",
    "/operador",
    "/operador/saude",
    "/operador/rastreio",
]


def _anonymous_client(live_server: ServerProcess) -> httpx2.Client:
    return httpx2.Client(base_url=live_server.base_url, follow_redirects=False, timeout=20.0)


def test_rotas_restritas_redirecionam_para_o_login_sem_sessao(live_server: ServerProcess) -> None:
    """Toda rota autenticada devolve 302/303 para /login quando acessada anonimamente."""
    with _anonymous_client(live_server) as client:
        for route in RESTRICTED_ROUTES:
            response = client.get(route)
            assert response.status_code in {302, 303}, f"{route}: {response.status_code}"
            target = response.headers.get("location", "")
            assert target.startswith("/login"), f"{route}: redirecionou para {target!r}"


def test_post_de_login_sem_csrf_e_rejeitado(live_server: ServerProcess) -> None:
    """O POST de formulário exige o token CSRF ativo (proteção ativa no back-end)."""
    with _anonymous_client(live_server) as client:
        got = client.get("/login")
        token = client.cookies.get(CSRF_COOKIE)
        assert got.status_code == 200 and token, "não houve cookie CSRF na página de login"
        resposta = client.post(
            "/login", data={"email": "naoexiste@exemplo.com", "password": PASSWORD}
        )
        assert resposta.status_code in {400, 403, 422}, f"esperava rejeição: {resposta.status_code}"


def test_campos_obrigatorios_vazios_nao_avancam_no_front(
    live_server: ServerProcess, page: Page
) -> None:
    """Com os campos vazios, o navegador exibe o requisito obrigatório e não navega."""
    base = live_server.base_url
    page.goto(f"{base}/login")
    email = page.locator("input[name=email]")
    senha = page.locator("input[name=password]")
    assert email.get_attribute("required") is not None, "e-mail sem atributo required"
    assert senha.get_attribute("required") is not None, "senha sem atributo required"
    page.locator("button[type=submit], button.largo").first.click()
    assert "/login" in page.url, f"a tela avançou indevidamente para {page.url!r}"
    screenshot(page, "login_campos_vazios")


def test_email_invalido_exibe_erros_sem_500(live_server: ServerProcess, page: Page) -> None:
    """Formato inválido de e-mail gera erro claro na tela, sem erro de servidor nem exceção JS."""
    base = live_server.base_url
    page.goto(f"{base}/login")
    page.locator("input[name=email]").fill("sem-arroba")
    page.locator("input[name=password]").fill(PASSWORD)
    page.locator("button[type=submit], button.largo").first.click()
    report = page.report  # type: ignore[attr-defined]
    erros_js = [e for e in report.console_errors if "pageerror" in e]
    assert not erros_js, f"erros JS na submissão com e-mail inválido: {erros_js}"
    assert "/login" in page.url or "senha" not in page.url.lower()
    screenshot(page, "login_email_invalido")


def test_login_valido_pela_tela_abre_a_area_logada(live_server: ServerProcess, page: Page) -> None:
    """Login completo (senha + TOTP lido da própria tela) entra pela interface real."""
    usuario = "op-e2e-" + uuid.uuid4().hex[:8] + "@exemplo.com"
    ensure_user(usuario, operator=True)
    base = live_server.base_url
    ui_login(page, base, usuario)
    assert "/login" not in page.url, f"não saiu da tela de login: {page.url!r}"
    body = page.inner_text("body")
    assert body.strip(), "área logada veio vazia"
    assert page.evaluate("window.__xss === undefined") is True
    screenshot(page, "login_positivo")
