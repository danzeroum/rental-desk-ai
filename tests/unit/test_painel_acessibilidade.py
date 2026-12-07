"""Fase 0 do redesenho (WCAG 2.1 AA): contraste dos tokens do painel nos temas claro e escuro e
regras da CSP nos templates (nada de estilo, script ou evento inline)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CSS = (ROOT / "app" / "web" / "static" / "painel.css").read_text(encoding="utf-8")
TEMPLATES = sorted((ROOT / "app" / "web" / "templates").rglob("*.html"))
_VAR = re.compile(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{3,6})\b")


def _tokens(block: str) -> dict[str, str]:
    return dict(_VAR.findall(block))


def _themes() -> dict[str, dict[str, str]]:
    light_block = CSS.split("@media (prefers-color-scheme: dark)", 1)[0]
    dark_block = CSS.split("@media (prefers-color-scheme: dark)", 1)[1].split("}", 2)[0]
    light = _tokens(light_block)
    return {"claro": light, "escuro": {**light, **_tokens(dark_block)}}


def _luminance(color: str) -> float:
    value = color.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


TEXT_PAIRS = [  # (texto, fundo): 4,5:1 (WCAG 1.4.3)
    ("acento-contraste", "acento"), ("erro-contraste", "erro"),
    ("texto", "fundo"), ("texto", "cartao"), ("suave", "fundo"), ("suave", "cartao"),
    ("acento", "fundo"), ("acento", "cartao"),
    ("ok", "fundo"), ("erro", "fundo"), ("alerta", "fundo"),
    ("ok", "cartao"), ("erro", "cartao"), ("alerta", "cartao"),
]  # fmt: skip
UI_PAIRS = [  # (contorno/indicador, fundo): 3:1 (WCAG 1.4.11)
    ("borda-forte", "fundo"),
    ("borda-forte", "cartao"),
    ("foco", "fundo"),
    ("foco", "cartao"),
]


@pytest.mark.parametrize("theme", ["claro", "escuro"])
@pytest.mark.parametrize(("fg", "bg"), TEXT_PAIRS)
def test_text_contrast_is_aa(theme: str, fg: str, bg: str) -> None:
    tokens = _themes()[theme]
    ratio = contrast(tokens[fg], tokens[bg])
    assert ratio >= 4.5, f"{theme}: --{fg} sobre --{bg} = {ratio:.2f}:1"


@pytest.mark.parametrize("theme", ["claro", "escuro"])
@pytest.mark.parametrize(("fg", "bg"), UI_PAIRS)
def test_controls_contrast_is_aa(theme: str, fg: str, bg: str) -> None:
    tokens = _themes()[theme]
    ratio = contrast(tokens[fg], tokens[bg])
    assert ratio >= 3, f"{theme}: --{fg} sobre --{bg} = {ratio:.2f}:1"


def test_controls_use_the_accessible_tokens() -> None:
    assert re.search(r"button \{[^}]*color: var\(--acento-contraste\)", CSS)
    assert re.search(r"button\.perigo \{[^}]*color: var\(--erro-contraste\)", CSS)
    assert re.search(r"input, select, textarea \{[^}]*var\(--borda-forte\)", CSS)
    assert re.search(r":focus-visible \{\s*outline: 2px solid var\(--foco\)", CSS)
    assert "min-height: var(--alvo)" in CSS and "--alvo: 2.75rem" in CSS  # 44 px
    # O campo "Digite APAGAR" do diálogo some com `hidden` mesmo sendo um label (display: block).
    assert "[hidden] { display: none !important; }" in CSS


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda p: str(p.relative_to(ROOT)))
def test_templates_respect_the_csp(template: Path) -> None:
    """CSP `style-src 'self'; script-src 'self'`: inline seria bloqueado no navegador."""
    html = template.read_text(encoding="utf-8")
    assert not re.search(r"\sstyle=", html), 'use classe no CSS, não style=""'
    assert not re.search(r"\son[a-z]+=", html), "use data-* + arquivo .js, não onclick=…"
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), "script só com src="


def test_base_has_skip_link_first_and_loads_painel_js() -> None:
    base = (ROOT / "app" / "web" / "templates" / "base.html").read_text(encoding="utf-8")
    body = base.split("<body", 1)[1]
    first_focusable = re.search(r"<(a|button|input|select|textarea)\b[^>]*>", body)
    assert first_focusable and 'class="pular"' in first_focusable.group(0)
    assert 'href="#conteudo"' in first_focusable.group(0) and 'id="conteudo"' in base
    assert "static_url('painel.js') }}\" defer" in base
    assert (ROOT / "app" / "web" / "static" / "painel.js").exists()
