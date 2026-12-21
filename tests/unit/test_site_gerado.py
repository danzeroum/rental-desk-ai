"""Portão da vitrine gerada (D140): `make site` em dia, fontes 1:1, texto visível limpo e higiene.

- O HTML commitado em `marketing/site/` é exatamente o que `scripts/gerar_site.py` gera hoje.
- Planos 1:1: `catalogo_comercial.yaml` (nomes) ↔ `marketing/content/comercial.json` (preço) ↔
  HTML ↔ tabela comercial de `docs/PENDENCIAS-HUMANAS.md`.
- Texto visível sem termo proibido do catálogo, do Portão 3 e de tom, nem código interno.
- Sem script executável inline, sem `style=`, sem `innerHTML`; links e âncoras internos válidos.
- `og-card-v4.jpg`: JPEG 1200x630, < 300 KB, sem EXIF.
- Mensagens do guia iguais em `guia.json`, `guia.html` e `docs/VALIDACAO-CAMPO.md`.
"""

from __future__ import annotations

import json
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest
from PIL import Image

from app.domain.comercial.capacidades import TERMOS_PORTAO_3, TERMOS_TOM
from scripts import gerar_site

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "marketing" / "site"
PAGINAS = [p.arquivo for p in gerar_site.PAGINAS]
CODIGOS_INTERNOS = (
    r"\bPR-C\d",
    r"\bD\d{3}\b",
    r"\bDMN-\d",
    r"BTV Guard",
    r"\bshadow\b",
    r"\benforce\b",
    r"painel_takeover",
    r"whatsapp_externo",
    r"galeria_chat",
)
ATRIBUTOS_VISIVEIS = {"alt", "aria-label", "title", "placeholder", "value"}


class _Visivel(HTMLParser):
    """Texto que a pessoa lê ou ouve: nós de texto e atributos lidos por leitor de tela."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.partes: list[str] = []
        self.links: list[str] = []
        self.ids: set[str] = set()
        self.scripts: list[dict[str, str | None]] = []
        self.estilos_inline: list[str] = []
        self._ignorar = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        mapa = dict(attrs)
        if tag in {"script", "style"}:
            self._ignorar += 1
            if tag == "script":
                self.scripts.append(mapa)
            else:
                self.estilos_inline.append("<style>")
        if "style" in mapa:
            self.estilos_inline.append(f"{tag} style=")
        self.estilos_inline += [f"{tag} {k}=" for k in mapa if k.startswith("on")]
        if mapa.get("id"):
            self.ids.add(str(mapa["id"]))
        if tag == "a" and mapa.get("href"):
            self.links.append(str(mapa["href"]))
        if tag != "meta":
            self.partes += [str(v) for k, v in attrs if k in ATRIBUTOS_VISIVEIS and v]

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self._ignorar -= 1

    def handle_data(self, data: str) -> None:
        if not self._ignorar:
            self.partes.append(data)

    @property
    def texto(self) -> str:
        return re.sub(r"\s+", " ", unescape(" ".join(self.partes)))


def _ler(nome: str) -> _Visivel:
    pagina = _Visivel()
    pagina.feed((SITE / nome).read_text(encoding="utf-8"))
    return pagina


def test_html_commitado_e_o_que_o_gerador_produz() -> None:
    assert gerar_site.diferencas() == [], "rode make site"


def test_planos_um_para_um_entre_catalogo_json_html_e_pendencias() -> None:
    catalogo = gerar_site.ler_catalogo()
    comercial = gerar_site.ler_json("comercial.json")
    planos = gerar_site.planos(catalogo, comercial)
    nomes_yaml = [p["nome"] for p in catalogo["kit_fisico_politica"]["planos"]]
    assert [p["nome"] for p in planos] == nomes_yaml == ["Básico", "Carro-Chefe", "Escala"]
    assert [p["valor"] for p in planos] == ["R$ 297", "R$ 497", "R$ 897"]
    html = (SITE / "index.html").read_text(encoding="utf-8")
    bloco = html.split('id="planos"', 1)[1].split("</section>", 1)[0]
    achados = re.findall(r"<h3>([^<]+)</h3>\s*<p class=\"plano-valor\">([^<]+?) <small>", bloco)
    assert [(n, v) for n, v in achados] == [(p["nome"], p["valor"]) for p in planos]
    pendencias = (ROOT / "docs" / "PENDENCIAS-HUMANAS.md").read_text(encoding="utf-8")
    for plano in planos:
        linha = f"| {plano['nome']} | {plano['valor']} | {plano['valor_mensal_cents']} |"
        assert linha in pendencias


def test_planos_tabela_divergente_do_catalogo_quebra() -> None:
    catalogo = gerar_site.ler_catalogo()
    comercial = gerar_site.ler_json("comercial.json")
    catalogo["politica_preco"]["planos_tabela"] = [{"tier": "basico", "valor_mensal": 19900}]
    with pytest.raises(gerar_site.FonteInvalidaError, match="basico"):
        gerar_site.planos(catalogo, comercial)
    catalogo["politica_preco"]["planos_tabela"] = [{"tier": "basico", "valor_mensal": 29700}]
    assert gerar_site.planos(catalogo, comercial)[0]["valor"] == "R$ 297"


def test_plano_fora_do_catalogo_quebra() -> None:
    catalogo = gerar_site.ler_catalogo()
    comercial = gerar_site.ler_json("comercial.json")
    comercial["planos"] = comercial["planos"][:2]
    with pytest.raises(gerar_site.FonteInvalidaError, match="não batem"):
        gerar_site.planos(catalogo, comercial)


def test_condicao_de_fundador_segue_o_catalogo() -> None:
    ativa = gerar_site.ler_catalogo()["politica_preco"]["condicao_fundador_ativa"]
    texto = _ler("index.html").texto
    assert ("condição de fundador" in texto) is bool(ativa)
    assert "vagas" not in texto.casefold()  # sem escassez artificial (vagas_fundador = null)


@pytest.mark.parametrize("nome", PAGINAS)
def test_texto_visivel_sem_termo_proibido_nem_codigo_interno(nome: str) -> None:
    texto = _ler(nome).texto
    dobrado = texto.casefold()
    catalogo = gerar_site.ler_catalogo()
    proibidos = [*catalogo["termos"]["termos_proibidos_saida"], *TERMOS_PORTAO_3, *TERMOS_TOM]
    assert [t for t in proibidos if t.casefold() in dobrado] == []
    assert [c for c in CODIGOS_INTERNOS if re.search(c, texto)] == []


@pytest.mark.parametrize("nome", PAGINAS)
def test_sem_script_executavel_inline_nem_estilo_inline(nome: str) -> None:
    pagina = _ler(nome)
    executaveis = [s for s in pagina.scripts if s.get("type") != "application/ld+json"]
    assert executaveis == [{"src": "config.js", "defer": None}]
    assert pagina.estilos_inline == []


def test_um_unico_javascript_sem_innerhtml() -> None:
    assert sorted(p.name for p in SITE.glob("*.js")) == ["config.js"]
    js = (SITE / "config.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "outerHTML" not in js and "eval(" not in js
    assert "fetch(" not in js and "sendBeacon" not in js and "XMLHttpRequest" not in js


@pytest.mark.parametrize("nome", PAGINAS)
def test_links_e_ancoras_internos_validos(nome: str) -> None:
    pagina = _ler(nome)
    externos = (
        "https://SEU-SUBDOMINIO.example.com",
        "https://SEU-APP.example.com",
        "https://wa.me/",
    )
    for href in pagina.links:
        if href.startswith(externos):
            continue
        assert not href.startswith(("http:", "https:", "//")), href
        arquivo, _, ancora = href.partition("#")
        if arquivo and not arquivo.endswith(".html"):
            assert (SITE / arquivo).is_file(), href
            continue
        alvo = _ler(arquivo) if arquivo else pagina
        assert not ancora or ancora in alvo.ids, href


def test_rotas_preservadas_e_conversao_marcada() -> None:
    index = _ler("index.html")
    assert {"veja-na-pratica", "garantias", "piloto", "planos", "como-funciona"} <= index.ids
    assert "veja-na-pratica" in _ler("exemplo.html").ids
    html = (SITE / "index.html").read_text(encoding="utf-8")
    for alvo in ("demo", "piloto", "planos", "guia"):
        assert f'data-conversao="{alvo}"' in html, alvo
    for antigo in ("og-card-v3.png", "favicon-v2.svg", "logo-simbolo-v2.svg", "favicon.svg"):
        assert (SITE / "assets" / antigo).is_file(), antigo  # cache immutable: nunca apagar


def test_exemplo_e_noindex_fixo_e_fora_do_sitemap() -> None:
    html = (SITE / "exemplo.html").read_text(encoding="utf-8")
    assert "NOINDEX FIXO" in html and 'content="noindex, nofollow"' in html
    assert "REMOVER NO LANÇAMENTO" not in html
    assert "exemplo.html" not in (SITE / "sitemap.xml").read_text(encoding="utf-8")
    assert "Exemplo ilustrativo" in _ler("exemplo.html").texto
    assert "Exemplo real" not in " ".join(_ler(n).texto for n in PAGINAS)


def test_og_card_v4_jpeg_leve_sem_exif() -> None:
    arquivo = SITE / "assets" / "og-card-v4.jpg"
    dados = arquivo.read_bytes()
    assert dados[:3] == b"\xff\xd8\xff" and len(dados) < 300 * 1024
    assert b"Exif\x00\x00" not in dados
    with Image.open(arquivo) as imagem:
        assert imagem.format == "JPEG" and imagem.size == (1200, 630)
        assert "exif" not in imagem.info
    for nome in PAGINAS:
        html = (SITE / nome).read_text(encoding="utf-8")
        assert 'content="https://SEU-SUBDOMINIO.example.com/assets/og-card-v4.jpg"' in html


def test_mensagens_do_guia_sao_uma_fonte_so() -> None:
    guia = json.loads((ROOT / "marketing" / "content" / "guia.json").read_text(encoding="utf-8"))
    pagina = _ler("guia.html").texto
    campo = (ROOT / "docs" / "VALIDACAO-CAMPO.md").read_text(encoding="utf-8")
    assert len(guia["licoes"]) == 3
    for licao in guia["licoes"]:
        assert licao["mensagem"] in pagina
        assert licao["mensagem"] in campo, licao["id"]
    assert [d["nome"] for d in guia["escada"]["degraus"]] == [
        "Improviso",
        "Organizado",
        "Orientado por dados",
    ]


def test_reais_formata_centavos() -> None:
    assert gerar_site.reais(29700) == "R$ 297"
    assert gerar_site.reais(149790) == "R$ 1.497,90"
    with pytest.raises(gerar_site.FonteInvalidaError):
        gerar_site.reais(-1)
