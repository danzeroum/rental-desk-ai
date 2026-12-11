# ruff: noqa: F811 - a fixture `team` vem de test_panel_manager
"""Fase 1 do redesenho (D070): marca e casca nova nas telas de acesso, públicas e do painel,
com avisos sempre acompanhados de ícone; nenhum estilo inline (CSP). A marca passou a ser
Assistente Certo (D086); o nome deste arquivo ficou como estava."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from app.core.config import Settings
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_panel_manager import Team, team  # noqa: F401

pytestmark = pytest.mark.integration
ASSINATURA = "Assistente Certo · um produto BuildToValue"
# Assinatura anterior à D089, montada em partes para o grep do repositório não achá-la.
ASSINATURA_ANTIGA = "assistentecerto.com" + " · um produto BuildToValue"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


def test_login_has_brand_card_and_signature(panel: PanelClient) -> None:
    page = panel.get("/login").text
    assert "<title>Entrar · Assistente Certo</title>" in page
    assert 'class="topo-simples"' in page and 'class="cartao-acesso"' in page
    assert "marca/simbolo-claro.svg" in page and ASSINATURA in page  # marca v3 (D088)
    assert 'style="' not in page and "Rental Desk" not in page


def test_login_error_marks_fields_invalid(panel: PanelClient) -> None:
    page = panel.post("/login", {"email": "ninguem@exemplo.com", "password": "x" * 12}).text
    assert 'aria-invalid="true"' in page and 'class="aviso erro" role="alert"' in page
    assert "icones.svg" in page  # aviso com ícone, não só cor


@pytest.mark.parametrize("url", ["/ajuda", "/status", "/termos", "/politica-de-privacidade"])
def test_public_pages_use_the_public_shell(panel: PanelClient, url: str) -> None:
    page = panel.get(url).text
    assert 'class="topo-simples"' in page and ASSINATURA in page
    assert ASSINATURA_ANTIGA not in page  # rodapé do manual da marca (D089)
    assert "Assistente Certo" in page and "Rental Desk" not in page


def test_error_page_uses_the_brand(panel: PanelClient) -> None:
    page = panel.get("/nao-existe")
    assert page.status_code == 404 and "· Assistente Certo</title>" in page.text


async def test_panel_shell_brand_and_notice_icon(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    home = panel.get("/painel").text
    assert "· Assistente Certo</title>" in home and 'class="lateral' in home
    # D096: a barra lateral é navy nos dois temas, então o símbolo é sempre a versão escura.
    assert "marca/simbolo-escuro.svg" in home and "marca/simbolo-claro.svg" not in home
    saved = panel.post(
        "/painel/canais/telegram",
        {"enabled": "on", "token": "111111111:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"},
    )
    notice = panel.get(saved.headers["location"]).text
    assert notice.count('class="aviso ok"') == 1 and "icones.svg" in notice
    assert "#ok" in notice  # ícone de sucesso


def test_no_old_brand_left_in_the_web_layer() -> None:
    web = Path(__file__).resolve().parents[2] / "app" / "web"
    leftovers = [
        str(p.relative_to(web)) for p in web.rglob("*")
        if p.is_file() and p.suffix in {".py", ".html", ".md", ".css", ".js"}
        and "rental desk" in p.read_text(encoding="utf-8").lower()
    ]  # fmt: skip
    assert leftovers == []


@pytest.mark.parametrize("url", ["/login", "/ajuda"])
def test_doctype_is_the_first_thing_in_the_page(panel: PanelClient, url: str) -> None:
    assert panel.get(url).text.startswith("<!doctype html>")
