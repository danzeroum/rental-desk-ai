"""Coleta de erros de console/rede e login pela interface real (Playwright)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from playwright.sync_api import Page

from app.core.security import totp_code

from .runtime import ARTIFACTS, PASSWORD, ensure_artifacts


def _ensure_screenshot_dir() -> None:
    (ensure_artifacts() / "screenshots").mkdir(parents=True, exist_ok=True)


@dataclass
class PageReport:
    """Erros coletados durante uma jornada no navegador."""

    console_errors: list[str] = field(default_factory=list)
    network_failures: list[str] = field(default_factory=list)

    def reset(self) -> None:
        self.console_errors.clear()
        self.network_failures.clear()


def attach_collectors(page: Page, report: PageReport) -> None:
    """Captura console.error/pageerror e respostas HTTP >= 400 inesperadas."""
    ignored = ("/favicon.ico", "/docs", "/openapi.json")

    def _console(message: Any) -> None:
        if message.type == "error":
            report.console_errors.append(f"{message.type}: {message.text}")

    def _pageerror(error: Any) -> None:
        report.console_errors.append(f"pageerror: {error}")

    def _response(response: Any) -> None:
        try:
            url = response.url
            if response.status >= 400 and not any(url.endswith(x) for x in ignored):
                report.network_failures.append(f"{response.status} {url}")
        except Exception as exc:
            report.console_errors.append(f"resposta ignorada: {exc}")

    page.on("console", _console)
    page.on("pageerror", _pageerror)
    page.on("response", _response)


def _submit_form(page: Page) -> None:
    """Clique no botão real do formulário.

    O layout dos formulários autenticados usa `button.largo` com `type=submit`, então a
    submissão pelo teclado (Enter) também funciona nas páginas de login e TOTP.
    """
    for seletor in ("form button.largo", "form button[type=submit]", "button.largo"):
        botao = page.locator(seletor)
        if botao.count() > 0:
            botao.first.click()
            return
    page.keyboard.press("Enter")


def ui_login(page: Page, base_url: str, email: str, password: str | None = None) -> None:
    """Login completo pela tela: senha + TOTP do primeiro acesso lido da própria página."""
    pw = password or PASSWORD
    page.goto(f"{base_url}/login")
    page.locator("input[name=email]").fill(email)
    page.locator("input[name=password]").fill(pw)
    _submit_form(page)
    if "/totp" in page.url:
        if "/totp/cadastro" in page.url:
            secret = page.locator("code.chave").inner_text().strip()
            code = totp_code(secret, datetime.now(UTC))
            page.locator("input[name=code]").fill(code)
            _submit_form(page)
        else:
            raise RuntimeError(
                "Este usuario ja tem autenticador cadastrado: use um usuario novo "
                "ou rode o comando reset-totp antes desta jornada."
            )
    page.wait_for_url(lambda url: "/totp" not in url, timeout=20000)


def screenshot(page: Page, name: str) -> None:
    """Guarda evidência visual em relatorios/e2e/screenshots/."""
    _ensure_screenshot_dir()
    path = ARTIFACTS / "screenshots" / f"{name}.png"
    page.screenshot(path=str(path), full_page=True)
