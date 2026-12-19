"""SEO técnico da landing (`marketing/site/`): JSON-LD válido e fiel ao FAQ, sitemap com marcador.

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
from xml.etree import ElementTree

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
        elif tag == "details":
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
    assert app["image"] == f"{ORIGIN}/assets/og-card.png"
    assert "offers" not in app and "aggregateRating" not in app  # nada fora de CAPACIDADES.md


def test_software_description_is_the_meta_description() -> None:
    html = (SITE / "index.html").read_text(encoding="utf-8")
    match = re.search(r'<meta name="description" content="([^"]+)"', html)
    assert match is not None
    assert _graph()["SoftwareApplication"]["description"] == unescape(match.group(1))


def test_faq_page_mirrors_the_visible_faq_literally() -> None:
    page = _page()
    faq = [(q["name"], q["acceptedAnswer"]["text"]) for q in _graph()["FAQPage"]["mainEntity"]]
    assert len(page.faq) == 5
    assert faq == page.faq


def test_only_the_origin_marker_is_used() -> None:
    urls = re.findall(r"https?://[^\s\"'<]+", json.dumps(_page().ld))
    allowed = (ORIGIN, "https://schema.org")
    assert urls and all(u.startswith(allowed) for u in urls), urls


def test_sitemap_lists_the_home_with_the_marker() -> None:
    root = ElementTree.parse(SITE / "sitemap.xml").getroot()  # noqa: S314 - arquivo do repositório
    assert root.tag == f"{SITEMAP_NS}urlset"
    locs = [loc.text for loc in root.iter(f"{SITEMAP_NS}loc")]
    assert locs == [f"{ORIGIN}/"]
