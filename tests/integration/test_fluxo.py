"""Página pública /fluxo (D094, D095): os processos em níveis (BPMN e DMN) explicados para quem
nunca viu BPMN. Confere que os 14 desenhos originais (.svg e .bpmn) e as 4 tabelas (.dmn) estão
servidos, que cada peça citada nos passos existe no desenho, que toda caixa [+] e toda tarefa de
regra leva a um processo do catálogo, que a página cumpre a CSP (nada embutido), tem prévia `og:*`
e não promete o que o produto não faz (SPEC seção 1)."""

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
    "AC-00-cadeia-de-valor",
    "AC-02-atendimento-ponta-a-ponta",
    "AC-02.1-recepcao-da-mensagem",
    "AC-02.2-portoes-de-atendimento",
    "AC-02.3-motor-de-resposta",
    "AC-02.3.1-buscar-e-cotar",
    "AC-02.4-envio-e-trilha",
    "AC-02.5-passagem-e-escalonamento",
    "AC-02.6-visita",
    "AC-02.7-atendimento-humano-e-desfecho",
    "AC-02.8-conversa-parada",
    "AC-04-protecao-dos-dados",
    "AC-04.1-limpeza-de-dados",
    "AC-04.2-exclusao-a-pedido-do-titular",
)
TABELAS = (
    "DMN-02.2-portoes-de-silencio",
    "DMN-02.3-proxima-acao",
    "DMN-02.5-escalonamento",
    "DMN-04.1-retencao-por-contato",
)
SECOES = ("por-que", "como-ler", "niveis", "viagem", "visao-geral", "simulador", "protecao",
          "regras", "finais", "quem-faz", "bom-saber", "glossario", "memorizar", "perguntas",
          "como-foi-feito")  # fmt: skip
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
    for nome in TABELAS:
        assert f'download="{nome}.dmn"' in page, nome
    assert page.count('class="em-uma-frase"') >= 23  # toda seção fecha com "Em uma frase"
    assert page.count('<article class="dmn"') == len(TABELAS)
    assert page.count('class="final" data-grupo=') == 10


def test_original_drawings_are_served_as_static_files(panel: PanelClient) -> None:
    for nome in FLUXOS:
        svg = panel.get(f"/static/fluxo/{nome}.svg")
        assert svg.status_code == 200 and svg.headers["content-type"].startswith("image/svg+xml")
        assert "<script" not in svg.text and "style=" not in svg.text
        bpmn = panel.get(f"/static/fluxo/{nome}.bpmn")
        assert bpmn.status_code == 200 and "<bpmn:definitions" in bpmn.text
    for nome in TABELAS:
        dmn = panel.get(f"/static/fluxo/{nome}.dmn")
        assert dmn.status_code == 200 and "<dmn:decisionTable" in dmn.text
    dados = panel.get("/static/fluxo/diagramas.json").json()
    assert sorted(dados) == sorted(FLUXOS)


def test_every_call_and_rule_task_leads_to_the_catalog() -> None:
    """Navegação entre níveis (D095): [+] chama processo do catálogo; regra aponta para tabela."""
    pasta = WEB_DIR / "static" / "fluxo"
    arq = json.loads((pasta / "arquitetura.json").read_text("utf-8"))
    codigos = {p["codigo"]: p for p in arq["catalogo"]}
    assert set(arq["decisoes"]) == {codigos[c]["codigo"] for c in codigos if c.startswith("DMN-")}
    alcancados: set[str] = set()
    for nome in FLUXOS:
        xml = (pasta / f"{nome}.bpmn").read_text("utf-8")
        alcancados |= set(re.findall(r'calledElement="([^"]+)"', xml))
        alcancados |= set(re.findall(r'name="decisionRef" value="&quot;([^&]+)&quot;"', xml))
    assert alcancados <= set(codigos)
    filhos_com_desenho = {c for c, p in codigos.items() if p["pai"] and p["tipo"] != "bloco"}
    assert filhos_com_desenho <= alcancados  # todo filho é alcançado por um [+] ou uma regra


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
