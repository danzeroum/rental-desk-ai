"""Fase 0 do redesenho (WCAG 2.1 AA): contraste dos tokens do painel nos temas claro e escuro e
regras da CSP nos templates (nada de estilo, script ou evento inline)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.piloto import contrast, css_themes

ROOT = Path(__file__).resolve().parents[2]
CSS = (ROOT / "app" / "web" / "static" / "painel.css").read_text(encoding="utf-8")
TEMPLATES = sorted((ROOT / "app" / "web" / "templates").rglob("*.html"))


def _themes() -> dict[str, dict[str, str]]:
    return css_themes(CSS)


TEXT_PAIRS = [  # (texto, fundo): 4,5:1 (WCAG 1.4.3)
    ("acento-contraste", "acento"), ("erro-contraste", "erro"),
    ("texto", "fundo"), ("texto", "cartao"), ("suave", "fundo"), ("suave", "cartao"),
    ("acento", "fundo"), ("acento", "cartao"),
    ("ok", "fundo"), ("erro", "fundo"), ("alerta", "fundo"),
    ("ok", "cartao"), ("erro", "cartao"), ("alerta", "cartao"),
    # Paleta Maré (Fase 1): selos e avisos sobre fundo suave, item ativo, faixa de suporte.
    ("ok", "ok-suave"), ("alerta", "alerta-suave"), ("erro", "erro-suave"),
    ("acento-texto", "acento-suave"), ("acento-texto", "fundo"), ("suave", "superficie-2"),
    ("texto", "superficie-2"), ("suporte-texto", "suporte"), ("acento-contraste", "acento-hover"),
]  # fmt: skip
UI_PAIRS = [  # (contorno/indicador, fundo): 3:1 (WCAG 1.4.11)
    ("borda-forte", "fundo"),
    ("borda-forte", "superficie-2"),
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
    assert re.search(r"button, \.botao \{[^}]*color: var\(--acento-contraste\)", CSS)
    assert re.search(r"button\.perigo, \.botao\.perigo \{[^}]*color: var\(--erro-contraste\)", CSS)
    assert re.search(r"input, select, textarea \{[^}]*var\(--borda-forte\)", CSS)
    assert re.search(r":focus-visible \{\s*outline: 2px solid var\(--foco\)", CSS)
    assert "min-height: var(--alvo)" in CSS and "--alvo: 44px" in CSS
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
