"""Formatação segura da conversa (D107): negrito, itálico, links https e XSS."""

from __future__ import annotations

import re

import pytest

from app.domain.chat_format import Kind, Piece, split_message
from app.web.routes_demo import whatsapp_text


def _kinds(text: str) -> list[tuple[str, str]]:
    return [(p.kind.value, p.text) for p in split_message(text)]


def test_bold_and_italic() -> None:
    assert _kinds("*Casa Azul* para _quatro_ pessoas") == [
        ("bold", "Casa Azul"), ("text", " para "), ("italic", "quatro"), ("text", " pessoas"),
    ]  # fmt: skip


def test_snake_case_is_not_italic() -> None:
    assert _kinds("arquivo nome_do_arquivo_final.xlsx") == [
        ("text", "arquivo nome_do_arquivo_final.xlsx")
    ]


def test_https_link_keeps_final_punctuation_outside() -> None:
    assert _kinds("Veja https://exemplo.com.br/casa?id=1. Depois, (https://a.com)!") == [
        ("text", "Veja "), ("link", "https://exemplo.com.br/casa?id=1"), ("text", ". Depois, ("),
        ("link", "https://a.com"), ("text", ")!"),
    ]  # fmt: skip


@pytest.mark.parametrize(
    "text",
    [
        "javascript:alert(1)",
        "data:text/html;base64,PHNjcmlwdD4=",
        "http://exemplo.com",
        "https://",
        "https://\\evil.com",
        "hxxps://exemplo.com",
    ],
)
def test_only_https_with_host_becomes_link(text: str) -> None:
    assert all(p.kind is not Kind.LINK for p in split_message(text))


def test_quotes_and_angle_brackets_end_the_link() -> None:
    pieces = split_message('https://a.com/"onmouseover="x <script>')
    assert pieces[0] == Piece(Kind.LINK, "https://a.com/")


def test_markers_inside_link_are_not_styles() -> None:
    assert _kinds("https://a.com/_x_/*y*") == [("link", "https://a.com/_x_/*y*")]


# --- Filtro do test-drive ---------------------------------------------------------------------


def test_filter_escapes_everything_and_links_safely() -> None:
    html = str(whatsapp_text('<script>alert("x")</script> *oi* _ok_ https://a.com/x?a=1&b=2.'))
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "&#34;x&#34;" in html
    assert "<strong>oi</strong>" in html and "<em>ok</em>" in html
    assert (
        '<a href="https://a.com/x?a=1&amp;b=2" target="_blank" rel="noopener noreferrer">'
        "https://a.com/x?a=1&amp;b=2</a>." in html
    )


@pytest.mark.parametrize(
    "text",
    [
        "javascript:alert(1)",
        "<a href='javascript:alert(1)'>x</a>",
        "data:text/html,<script>alert(1)</script>",
        "http://exemplo.com",
        '*"><img src=x onerror=alert(1)>*',
        "_<svg onload=alert(1)>_",
    ],
)
def test_filter_never_emits_active_html(text: str) -> None:
    html = str(whatsapp_text(text))
    allowed = re.sub(r"</?(strong|em)>", "", html)  # só os marcadores viram tag
    assert "<" not in allowed
