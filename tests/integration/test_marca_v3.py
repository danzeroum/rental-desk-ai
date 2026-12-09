# ruff: noqa: F811 - a fixture `team` vem de test_panel_manager
"""Marca v3 do Assistente Certo (D088): ativos sem estilo nem script (CSP), macro `marca()` na
proporção 97 x 91 com tema claro/escuro e versão de 16 px, favicon no <head>, prévia `og:*` só
nas páginas públicas e o `marca.svg` antigo ainda servido."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.core.config import Settings
from app.web.common import templates
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_panel_manager import Team, team  # noqa: F401

pytestmark = pytest.mark.integration
MARCA = Path(__file__).resolve().parents[2] / "app" / "web" / "static" / "marca"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


def _macro(*args: object) -> str:
    module = templates.env.get_template("_icones.html").module
    return str(module.marca(*args))  # type: ignore[attr-defined]


def test_brand_files_are_csp_safe_and_complete() -> None:
    svgs = list(MARCA.glob("*.svg"))
    assert len(svgs) >= 14
    for svg in svgs:
        text = svg.read_text(encoding="utf-8").lower()
        assert "<style" not in text and "<script" not in text and "style=" not in text, svg.name
        assert not re.search(r"\son[a-z]+=", text), svg.name
    expected = {"favicon.svg", "favicon.ico", "apple-touch-icon.png", "icone-192.png",
                "icone-512.png", "icone-512-maskable.png", "og-image.png", "simbolo-16px.svg",
                "simbolo-claro.svg", "simbolo-escuro.svg", "marca.html"}  # fmt: skip
    assert expected <= {p.name for p in MARCA.iterdir()}
    assert not (MARCA / "site.webmanifest").exists()  # manifest fora do escopo por enquanto
    page = (MARCA / "marca.html").read_text(encoding="utf-8")
    assert "style=" not in page and "<script" not in page and "assets/marca/" not in page


def test_macro_keeps_the_97_by_91_proportion_and_switches_versions() -> None:
    auto = _macro(30)
    assert "<picture" in auto and 'media="(prefers-color-scheme: dark)"' in auto
    assert "marca/simbolo-escuro.svg" in auto and "marca/simbolo-claro.svg" in auto
    assert 'width="32" height="30"' in auto  # 30 x 97 / 91 ≈ 32
    dark = _macro(28, "escuro")
    assert "<picture" not in dark and "marca/simbolo-escuro.svg" in dark
    assert 'width="30" height="28"' in dark
    small = _macro(20)
    assert "marca/simbolo-16px.svg" in small and "marca/simbolo-16px-escuro.svg" in small
    assert "simbolo-claro" not in small and 'width="21" height="20"' in small
    assert 'alt=""' in auto  # o nome vem ao lado, em texto


def test_public_pages_have_favicon_and_absolute_og_image(panel: PanelClient) -> None:
    page = panel.get("/login").text
    for href in ("marca/favicon.svg", "marca/favicon.ico", "marca/apple-touch-icon.png"):
        assert href in page
    base = str(panel.app.state.settings.public_base_url).rstrip("/")
    image = re.search(r'<meta property="og:image" content="([^"]+)"', page)
    assert image and image.group(1).startswith(f"{base}/static/marca/og-image.png?v=")
    assert '<meta property="og:site_name" content="Assistente Certo">' in page
    for url in ("/ajuda", "/status", "/termos"):
        assert 'property="og:image"' in panel.get(url).text, url
    assert panel.get("/static/marca/og-image.png").headers["content-type"] == "image/png"
    assert panel.get("/static/marca/favicon.ico").status_code == 200
    assert panel.get("/static/marca/marca.html").status_code == 200


async def test_internal_pages_have_no_og_tags_and_keep_the_old_file(
    panel: PanelClient, team: Team
) -> None:
    assert 'property="og:' not in panel.get("/pagina-que-nao-existe").text  # erro: sem prévia
    panel.login(team.gestor_email)
    home = panel.get("/painel").text
    assert 'property="og:' not in home and "marca/favicon.svg" in home
    assert 'property="og:' not in panel.get("/painel/passagens").text
    assert panel.get("/static/marca.svg").status_code == 200  # o antigo continua servido
