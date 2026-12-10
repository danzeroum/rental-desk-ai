"""Página pública /fluxo (D094): os processos do atendimento em BPMN explicados para quem nunca
viu BPMN. Confere que os 9 desenhos originais (.svg e .bpmn) estão servidos, que cada peça citada
nos passos existe no desenho, que a página cumpre a CSP (nada embutido), tem prévia `og:*` e não
promete o que o produto não faz (SPEC seção 1)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from html import unescape

import pytest

from app.core.config import Settings
from app.web.common import WEB_DIR
from tests.conftest import make_settings
from tests.integration.panel_client import PanelClient, panel_client

pytestmark = pytest.mark.integration
SITE = "https://assistentecerto.com"
FLUXOS = (
    "00-atendimento-ponta-a-ponta",
    "01-recepcao-da-mensagem",
    "02-portoes-de-atendimento",
    "03-motor-de-resposta",
    "04-envio-e-trilha",
    "05-passagem-e-escalonamento",
    "06-visita",
    "07-atendimento-humano-e-desfecho",
    "08-conversa-parada-e-retencao",
)
SECOES = ("por-que", "como-ler", "viagem", "visao-geral", "simulador", "finais", "quem-faz",
          "bom-saber", "glossario", "memorizar", "perguntas", "como-foi-feito")  # fmt: skip
# Mesmas promessas proibidas da página inicial (test_landing): reserva, bloqueio de datas e sinal
# são da equipe; a pausa por eco do app só existe com WHATSAPP_ECHO_MUTE ligado (D087/D090).
NAO_PROMETE = ("pelo celular", "pausa automaticamente", "pré-reserva", "aguardando sinal",
               "datas ficam seguras", "sem atrito", "reserva confirmada")  # fmt: skip


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(make_settings(public_base_url=SITE)) as client:
        yield client


@pytest.fixture
def page(panel: PanelClient) -> str:
    response = panel.get("/fluxo")
    assert response.status_code == 200
    return response.text


def test_page_has_every_flow_and_section(page: str) -> None:
    assert "O caminho de cada mensagem, do hóspede até a sua equipe." in page
    for secao in SECOES:
        assert f'id="{secao}"' in page, secao
        assert f'href="#{secao}"' in page, secao  # está no sumário
    for n in range(1, 9):
        assert f'id="fluxo-0{n}"' in page
        assert f'href="#fluxo-0{n}"' in page
    for nome in FLUXOS:
        assert f"/static/fluxo/{nome}.svg?v=" in page, nome
        assert f'download="{nome}.bpmn"' in page, nome
    assert page.count('class="em-uma-frase"') >= 20  # toda seção fecha com "Em uma frase"
    assert page.count('class="final" data-grupo=') == 10


def test_original_drawings_are_served_as_static_files(panel: PanelClient) -> None:
    for nome in FLUXOS:
        svg = panel.get(f"/static/fluxo/{nome}.svg")
        assert svg.status_code == 200 and svg.headers["content-type"].startswith("image/svg+xml")
        assert "<script" not in svg.text and "style=" not in svg.text
        bpmn = panel.get(f"/static/fluxo/{nome}.bpmn")
        assert bpmn.status_code == 200 and "<bpmn:definitions" in bpmn.text
    dados = panel.get("/static/fluxo/diagramas.json").json()
    assert sorted(dados) == sorted(FLUXOS)


def test_every_highlighted_element_exists_in_its_drawing(page: str) -> None:
    dados = json.loads((WEB_DIR / "static" / "fluxo" / "diagramas.json").read_text("utf-8"))
    botoes = re.findall(r'data-fluxo="([^"]+)" data-nos="([^"]+)"', page)
    assert len(botoes) > 80
    faltando = [
        (fluxo, no) for fluxo, nos in botoes for no in nos.split() if no not in dados[fluxo]["nos"]
    ]
    assert not faltando


def test_every_glossary_term_has_a_definition(page: str) -> None:
    termos = set(re.findall(r'class="termo" data-termo="([^"]+)"', page))
    assert len(termos) >= 10
    assert all(f'<dd id="g-{termo}">' in page for termo in termos)


def test_page_respects_the_csp_and_has_a_share_preview(page: str) -> None:
    assert "<style" not in page and " style=" not in page
    assert not re.search(r"\son[a-z]+=", page)  # nenhum onclick, onload...
    assert not re.search(r"<script(?![^>]*\bsrc=)", page)  # todo script vem de arquivo
    assert "/static/fluxo.css?v=" in page and "/static/fluxo.js?v=" in page
    found = re.search(r'<meta property="og:url" content="([^"]*)"', page)
    assert found and unescape(found.group(1)) == f"{SITE}/fluxo"
    assert f'<link rel="canonical" href="{SITE}/fluxo">' in page
    assert '<meta property="og:title" content="Como funciona por dentro' in page
    assert "Assistente Certo · um produto BuildToValue" in page


def test_page_does_not_promise_what_the_product_does_not_do(page: str) -> None:
    texto = page.lower()
    assert not [frase for frase in NAO_PROMETE if frase in texto]
    # O silêncio pelo eco do app depende da opção ligada na instalação (D087/D090).
    assert "se essa opção estiver ligada na instalação" in texto
    assert "valores estimados e disponibilidade sujeitos à confirmação do corretor." in texto
