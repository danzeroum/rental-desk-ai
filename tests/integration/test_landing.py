# ruff: noqa: F811 - a fixture `team` vem de test_panel_manager
"""Página inicial pública (D091): o que é o Assistente Certo antes do login, sem preço, com prévia
`og:*` completa (é o link que vai no WhatsApp), rodapé oficial e CSP sem nada embutido. Com sessão
ativa, o botão principal leva ao painel de cada papel."""

from __future__ import annotations

import re
from collections.abc import Iterator
from html import unescape

import pytest

from app.core.config import Settings
from app.web.routes_auth import LANDING_SUBTITLE
from tests.conftest import make_settings
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_panel_manager import Team, team  # noqa: F401

pytestmark = pytest.mark.integration
SITE = "https://assistentecerto.com"
HERO = "Atendimento no WhatsApp da sua imobiliária que resolve ou chama o corretor certo."
PILARES = (
    "Atendimento imediato com dados reais",
    "Agendamento sincronizado com a agenda",
    "Passagem humana sem atrito",
)


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(make_settings(public_base_url=SITE)) as client:
        yield client


def _meta(page: str, prop: str) -> str:
    found = re.search(rf'<meta property="{re.escape(prop)}" content="([^"]*)"', page)
    assert found, prop
    return unescape(found.group(1))


def test_anonymous_visitor_sees_the_landing_with_login_buttons(panel: PanelClient) -> None:
    response = panel.get("/")
    assert response.status_code == 200
    page = response.text
    assert HERO in page and LANDING_SUBTITLE in page
    assert all(pilar in page for pilar in PILARES)
    assert "imóveis de venda, locação e temporada" in page  # as três modalidades (D052)
    assert "e a equipe pode assumir a conversa a qualquer momento" in page
    assert "pausa automaticamente" not in page  # depende de WHATSAPP_ECHO_MUTE (coexistência)
    assert page.count('href="/login">Entrar no painel</a>') == 3  # barra, chamada e fecho
    assert "Ir para o painel" not in page and "/sair" not in page
    assert "marca/simbolo-claro.svg" in page and "marca/simbolo-escuro.svg" in page


def test_landing_has_no_price(panel: PanelClient) -> None:
    page = panel.get("/").text.lower()
    assert not re.search(r"r\$|preço|plano|mensalidade|/mês", page)


def test_landing_has_absolute_open_graph_for_whatsapp(panel: PanelClient) -> None:
    page = panel.get("/").text
    assert _meta(page, "og:site_name") == "Assistente Certo"
    assert _meta(page, "og:type") == "website"
    assert _meta(page, "og:url") == f"{SITE}/"
    title = "Atendimento de reservas no WhatsApp para imobiliárias de temporada · Assistente Certo"
    assert _meta(page, "og:title") == title and f"<title>{title}</title>" in page
    assert _meta(page, "og:description") == LANDING_SUBTITLE
    assert re.fullmatch(rf"{SITE}/static/marca/og-image\.png\?v=[0-9a-f]{{12}}",
                        _meta(page, "og:image"))  # fmt: skip
    assert f'<link rel="canonical" href="{SITE}/">' in page
    assert f'<meta name="description" content="{LANDING_SUBTITLE}">' in page


def test_landing_footer_and_csp(panel: PanelClient) -> None:
    response = panel.get("/")
    page = response.text
    assert "Assistente Certo · um produto BuildToValue" in page
    for href in ("/ajuda", "/termos", "/politica-de-privacidade", "/status"):
        assert f'href="{href}"' in page
        assert panel.get(href).status_code != 404  # /status responde 503 quando algo cai
    assert not re.search(r"\sstyle=|<style|\son[a-z]+=", page)
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", page)
    assert "script-src 'self'" in response.headers["content-security-policy"]
    assert page.startswith("<!doctype html>")


def test_login_links_back_to_the_landing(panel: PanelClient) -> None:
    page = panel.get("/login").text
    assert '<a href="/">Conheça o Assistente Certo</a>' in page
    assert "<h1>Entrar</h1>" in page


async def test_signed_in_users_get_a_button_to_their_own_panel(
    panel: PanelClient, team: Team
) -> None:
    panel.login(team.gestor_email)
    page = panel.get("/").text
    assert panel.get("/").status_code == 200  # a página continua aberta para consulta
    assert page.count('href="/painel">Ir para o painel</a>') == 3
    assert "Entrar no painel" not in page
    panel.post("/sair")

    panel.totp_secret = None
    panel.login(team.corretor_email)
    assert 'href="/painel/passagens">Ir para o painel</a>' in panel.get("/").text
