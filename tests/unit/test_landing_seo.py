"""SEO técnico da vitrine (`marketing/site/`, gerada por `make site`): JSON-LD fiel ao FAQ,
seguranca.html, páginas novas da D140 e sitemap.

O kit comercial não é importado pelo app; aqui só se lê os arquivos estáticos. O FAQPage tem de
repetir literalmente o bloco "Perguntas frequentes" da página (nada de promessa a mais), e no
repositório só vale o marcador de origem `https://SEU-SUBDOMINIO.example.com`.
"""

from __future__ import annotations

import json
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from defusedxml import ElementTree  # type: ignore[import-untyped]

SITE = Path(__file__).resolve().parents[2] / "marketing" / "site"
ORIGIN = "https://SEU-SUBDOMINIO.example.com"
SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


class _Page(HTMLParser):
    """Coleta os blocos JSON-LD e os pares pergunta/resposta dos `<details>`."""

    def __init__(self) -> None:
        super().__init__()
        self.ld: list[str] = []
        self.faq: list[tuple[str, str]] = []
        self._stack: list[str] = []
        self._buffer: list[str] = []
        self._in_ld = False
        self._in_details = False
        self._question = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and ("type", "application/ld+json") in attrs:
            self._in_ld, self._buffer = True, []
        elif tag == "details" and ("class", "ti-dpo") not in attrs:  # "Para TI / DPO" não é FAQ
            self._in_details = True
        elif self._in_details and tag in {"summary", "p"}:
            self._stack.append(tag)
            self._buffer = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_ld:
            self.ld.append("".join(self._buffer))
            self._in_ld = False
        elif tag == "details":
            self._in_details = False
        elif self._stack and tag == self._stack[-1]:
            self._stack.pop()
            text = _norm("".join(self._buffer))
            if tag == "summary":
                self._question = text
            else:
                self.faq.append((self._question, text))

    def handle_data(self, data: str) -> None:
        if self._in_ld or self._stack:
            self._buffer.append(data)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", unescape(text)).strip()


def _page() -> _Page:
    page = _Page()
    page.feed((SITE / "index.html").read_text(encoding="utf-8"))
    return page


def _graph() -> dict[str, dict[str, Any]]:
    (block,) = _page().ld
    data = json.loads(block)
    assert data["@context"] == "https://schema.org"
    return {node["@type"]: node for node in data["@graph"]}


def test_json_ld_is_valid_json_with_app_and_faq() -> None:
    graph = _graph()
    assert set(graph) == {"SoftwareApplication", "FAQPage"}
    app = graph["SoftwareApplication"]
    assert app["name"] == "Assistente Certo" and app["url"] == f"{ORIGIN}/"
    assert set(app["alternateName"]) == {
        "Assistente Certo Imóveis",
        "Assistente Certo para Imobiliárias",
    }
    assert app["image"] == f"{ORIGIN}/assets/og-card-v4.jpg"
    assert "offers" not in app and "aggregateRating" not in app  # nada fora de CAPACIDADES.md


def test_software_description_is_the_meta_description() -> None:
    html = (SITE / "index.html").read_text(encoding="utf-8")
    match = re.search(r'<meta name="description" content="([^"]+)"', html)
    assert match is not None
    assert _graph()["SoftwareApplication"]["description"] == unescape(match.group(1))


def test_faq_page_mirrors_the_visible_faq_literally() -> None:
    page = _page()
    faq = [(q["name"], q["acceptedAnswer"]["text"]) for q in _graph()["FAQPage"]["mainEntity"]]
    assert len(page.faq) == 7
    assert faq == page.faq


def test_only_the_origin_marker_is_used() -> None:
    urls = re.findall(r"https?://[^\s\"'<]+", json.dumps(_page().ld))
    allowed = (ORIGIN, "https://schema.org")
    assert urls and all(u.startswith(allowed) for u in urls), urls


def test_sitemap_lists_indexable_pages_with_the_marker() -> None:
    root = ElementTree.parse(SITE / "sitemap.xml").getroot()
    assert root.tag == f"{SITEMAP_NS}urlset"
    locs = [loc.text for loc in root.iter(f"{SITEMAP_NS}loc")]
    assert locs == [
        f"{ORIGIN}/",
        f"{ORIGIN}/seguranca.html",
        f"{ORIGIN}/guia.html",
        f"{ORIGIN}/dados-do-site.html",
    ]  # exemplo.html é demonstração: fora do sitemap (D140)


# --- seguranca.html ---------------------------------------------------------------------------

SECURITY = SITE / "seguranca.html"
SECURITY_URL = f"{ORIGIN}/seguranca.html"
DOSSIER_PDF = "assets/demo-2026-12/dossie-lgpd-exemplo.pdf"
STAMP = "Exemplo ilustrativo — imobiliária fictícia (Imobiliária Maré Alta)"


def _meta(html: str, attr: str, key: str) -> str:
    match = re.search(rf'<meta {attr}="{re.escape(key)}" content="([^"]*)"', html)
    assert match is not None, key
    return unescape(match.group(1))


def test_index_links_to_the_security_page_in_guarantees_and_footer() -> None:
    html = (SITE / "index.html").read_text(encoding="utf-8")
    garantias = html.split('id="garantias"', 1)[1].split("</section>", 1)[0]
    rodape = html.split('class="rodape"', 1)[1]
    assert 'href="seguranca.html"' in garantias and 'href="seguranca.html"' in rodape


def test_security_page_has_full_social_card() -> None:
    html = SECURITY.read_text(encoding="utf-8")
    assert f'<link rel="canonical" href="{SECURITY_URL}">' in html
    title = re.search(r"<title>([^<]+)</title>", html)
    assert title is not None and _meta(html, "property", "og:title")
    assert _meta(html, "name", "description") and _meta(html, "property", "og:description")
    assert _meta(html, "property", "og:type") == "website"
    assert _meta(html, "property", "og:url") == SECURITY_URL
    assert _meta(html, "property", "og:image") == f"{ORIGIN}/assets/og-card-v4.jpg"
    assert _meta(html, "property", "og:image:type") == "image/jpeg"
    assert _meta(html, "name", "twitter:card") == "summary_large_image"
    assert 'content="noindex, nofollow"' in html  # sai só no publicar_landing.sh --indexar true


def test_security_page_json_ld_is_a_web_page_with_the_marker() -> None:
    page = _Page()
    page.feed(SECURITY.read_text(encoding="utf-8"))
    (block,) = page.ld
    data = json.loads(block)
    assert data["@context"] == "https://schema.org" and data["@type"] == "WebPage"
    assert data["url"] == SECURITY_URL and data["isPartOf"]["url"] == f"{ORIGIN}/"
    urls = re.findall(r"https?://[^\s\"'<]+", block)
    assert urls and all(u.startswith((ORIGIN, "https://schema.org")) for u in urls), urls


def test_security_page_points_to_the_stamped_dossier_and_back_home() -> None:
    html = SECURITY.read_text(encoding="utf-8")
    assert STAMP in _norm(html)
    assert f'href="{DOSSIER_PDF}"' in html and 'href="index.html"' in html
    assert "https://wa.me/5500000000000" in html


@pytest.mark.parametrize("name", ["guia.html", "dados-do-site.html", "exemplo.html"])
def test_new_pages_have_social_card_and_web_page_json_ld(name: str) -> None:
    html = (SITE / name).read_text(encoding="utf-8")
    url = f"{ORIGIN}/{name}"
    assert f'<link rel="canonical" href="{url}">' in html
    assert _meta(html, "property", "og:url") == url
    assert _meta(html, "property", "og:image") == f"{ORIGIN}/assets/og-card-v4.jpg"
    page = _Page()
    page.feed(html)
    (block,) = page.ld
    data = json.loads(block)
    assert data["@type"] == "WebPage" and data["url"] == url


def test_footer_links_product_terms_and_privacy_without_duplicating_text() -> None:
    for name in ("index.html", "dados-do-site.html"):
        html = (SITE / name).read_text(encoding="utf-8")
        assert 'href="https://SEU-APP.example.com/termos"' in html
        assert 'href="https://SEU-APP.example.com/politica-de-privacidade"' in html
        assert 'href="dados-do-site.html"' in html and 'href="guia.html"' in html


def test_example_dossier_pdf_is_small_and_short() -> None:
    data = (SITE / DOSSIER_PDF).read_bytes()
    assert data.startswith(b"%PDF-") and len(data) <= 400 * 1024
    pages = re.findall(rb"/Type\s*/Page(?!s)", data)
    assert 1 <= len(pages) <= 2
