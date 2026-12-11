# ruff: noqa: F811 - a fixture `team` vem de test_panel_manager
"""Página inicial pública (D091, revista na D092): o que é o Assistente Certo para imobiliárias de
temporada antes do login, sem preço do produto, com prévia `og:*` completa (é o link que vai no
WhatsApp), rodapé oficial e CSP sem nada embutido. Com sessão ativa, o botão principal leva ao
painel de cada papel. O texto não promete o que o produto não faz (SPEC seção 1)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from html import unescape
from pathlib import Path

import pytest

from app.core.config import Settings
from app.domain.handoff_card import option_estimate
from app.domain.notices import reason_label, summary_text
from app.domain.render import LEGAL_NOTICE, br_date, brl
from app.web.routes_auth import LANDING_SUBTITLE
from tests.conftest import make_settings
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_panel_manager import Team, team  # noqa: F401

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
SITE = "https://assistentecerto.com"
HERO = "Seu WhatsApp respondendo hóspede às 23h de sábado."
PASSOS = (
    "O hóspede chama.",
    "O assistente responde com o seu catálogo.",
    "Quem quer fechar vai para a sua equipe.",
    "Sua equipe fecha.",
)
# Promessas que o produto não cumpre: pausa por eco só com WHATSAPP_ECHO_MUTE após a coexistência
# (D087/D090); reserva, bloqueio de datas e sinal são sempre da equipe (SPEC seção 1).
NAO_PROMETE = ("pelo celular", "pausa automaticamente", "pré-reserva", "aguardando sinal",
               "datas ficam seguras", "sem atrito")  # fmt: skip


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
    assert all(f"<h3>{passo}</h3>" in page for passo in PASSOS)
    assert page.count('class="passo-num"') == 4  # um só sistema de numeração
    assert "Para imobiliárias de aluguel por temporada" in page
    assert "Quando alguém da equipe assume, o assistente sai da conversa." in page
    assert not [frase for frase in NAO_PROMETE if frase in page.lower()]
    assert "landing-paisagem" not in page and "pilar" not in page
    assert page.count('href="/login">Entrar no painel</a>') == 2  # chamada e fecho
    topo = (  # no celular estreito, só "Entrar"; o nome completo fica no aria-label
        'href="/login" aria-label="Entrar no painel"><span class="landing-longo">Entrar no painel'
        '</span><span class="landing-curto" aria-hidden="true">Entrar</span></a>'
    )
    assert topo in page
    assert "Ir para o painel" not in page and "/sair" not in page
    assert "marca/simbolo-claro.svg" in page and "marca/simbolo-escuro.svg" in page


def test_landing_has_no_price(panel: PanelClient) -> None:
    """Sem preço do produto. O mock do hero mostra a diária de uma casa fictícia: só ali há R$."""
    page = panel.get("/").text.lower()
    mock = re.search(r'<figure class="landing-tela">.*?</figure>', page, re.S)
    assert mock and "r$ 2.400" in mock.group(0)
    assert not re.search(r"r\$|preço|plano|mensalidade|/mês", page.replace(mock.group(0), ""))


def test_hero_mock_shows_the_conversation_and_the_team_card(panel: PanelClient) -> None:
    """D096: o mock repete, palavra por palavra, o que o produto monta. O balão do assistente é o
    cartão de `render.py`; o cartão da equipe é o `_handoff_card.html` de uma passagem aberta, como
    o corretor a vê antes de assumir (sem telefone)."""
    page = panel.get("/").text
    mock = re.search(r'<figure class="landing-tela">.*?</figure>', page, re.S)
    assert mock
    figure = mock.group(0)
    assert figure.count('class="fala hospede"') == 2
    assert figure.count('class="fala assistente"') == 1
    assert "<strong>Casa com piscina na Riviera</strong> (CASA03)" in figure
    check_in, check_out = date(2027, 11, 14), date(2027, 11, 17)
    estimate = f"Estimativa: {brl(240000)} (3 noites, {br_date(check_in)} a {br_date(check_out)})"
    assert estimate in figure and LEGAL_NOTICE in figure
    order = {"guests": 6, "check_in": check_in.isoformat(), "check_out": check_out.isoformat(),
             "required": ["piscina"]}  # fmt: skip
    card = (ROOT / "app" / "web" / "templates" / "panel" / "_handoff_card.html").read_text()
    value_notice = "Valor estimado, sujeito à confirmação do corretor."
    assert value_notice in card and value_notice in figure
    assert '<article class="passagem">' in figure and ">Assumir<" in figure
    assert summary_text({"pedido": order, "casa_escolhida": "CASA03"}) in figure
    assert f"Marina · {reason_label('choose')}" in figure
    assert f"{option_estimate(order, {'total_cents': 240000})}<br>" in figure
    assert "<strong>CASA03 · Casa com piscina na Riviera</strong>" in figure
    assert "Conversas para a equipe" in figure and "Passagens" not in figure
    assert "Visita" not in figure and "Abrir" not in figure  # aberta: só Assumir
    assert "+55" not in figure  # o corretor só vê o telefone depois de assumir


def test_mock_reads_like_the_agency_whatsapp() -> None:
    """Na tela da imobiliária, o hóspede fala à esquerda e o que ela envia fica à direita."""
    css = (ROOT / "app" / "web" / "static" / "painel.css").read_text(encoding="utf-8")
    assert re.search(r"\.landing-conversa \.fala\.hospede \{ align-self: flex-start;", css)
    assert re.search(r"\.landing-conversa \.fala\.assistente \{ align-self: flex-end;", css)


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
    assert "DANZEROUM TECNOLOGIA DA INFORMACAO LTDA - ME" in page
    assert "TODO" not in page and "[SEU_" not in page  # nada de marcador no caminho do cliente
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
    assert page.count('href="/painel">Ir para o painel</a>') == 2
    assert 'href="/painel" aria-label="Ir para o painel">' in page
    assert "Entrar no painel" not in page
    panel.post("/sair")

    panel.totp_secret = None
    panel.login(team.corretor_email)
    assert 'href="/painel/passagens">Ir para o painel</a>' in panel.get("/").text


def test_landing_answers_the_common_questions(panel: PanelClient) -> None:
    page = panel.get("/").text
    assert 'href="#perguntas">Perguntas</a>' in page and 'id="perguntas"' in page
    assert page.count("<details>") == 6
    for question in ("Preciso trocar de número?", "Como atualizo valores e datas?",
                     "E quando o assistente não sabe responder?", "Quanto tempo leva para começar?",
                     "Onde ficam os dados?", "Também atende venda e locação?"):  # fmt: skip
        assert f"<summary>{question}</summary>" in page
    assert "2 dias só lendo as conversas, sem responder" in page and "modo sombra" not in page
    assert "também responde sobre imóveis de venda e aluguel mensal. A temporada é o foco." in page
