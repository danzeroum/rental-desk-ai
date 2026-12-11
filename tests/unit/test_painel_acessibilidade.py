"""Fase 0 do redesenho (WCAG 2.1 AA): contraste dos tokens do painel nos temas claro e escuro e
regras da CSP nos templates (nada de estilo, script ou evento inline)."""

from __future__ import annotations

import math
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
    # Paleta Farol (D096): marca, chamada pública, barra lateral navy e balão do mock.
    ("marca-texto", "fundo"), ("marca-texto", "cartao"), ("cta-publico-texto", "cta-publico"),
    ("cta-publico-texto", "cta-publico-hover"), ("lateral-texto", "lateral-fundo"),
    ("lateral-suave", "lateral-fundo"), ("lateral-texto", "lateral-hover"),
    ("lateral-texto", "lateral-ativo"), ("lateral-fundo", "lateral-texto"),
    ("texto", "fala-equipe"), ("suave", "fala-equipe"),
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


def _lab(color: str) -> tuple[float, float, float]:
    """sRGB → CIELAB (D65), para a distância de cor CIE76."""
    channels = [int(color.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    xyz = (
        (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047,
        0.2126 * r + 0.7152 * g + 0.0722 * b,
        (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883,
    )
    x, y, z = (t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116 for t in xyz)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def _delta_e(a: str, b: str) -> float:
    return math.dist(_lab(a), _lab(b))


# D096: a terracota é marca, nunca estado; o carmim de erro e o ocre de aviso se distinguem dela e
# entre si só pela cor. ΔE (CIE76) acima de 25 é diferença evidente à primeira vista.
DISTINCT_COLORS = [
    ("marca-texto", "erro"), ("marca-texto", "alerta"), ("erro", "alerta"), ("ok", "erro"),
]  # fmt: skip


@pytest.mark.parametrize("theme", ["claro", "escuro"])
@pytest.mark.parametrize(("a", "b"), DISTINCT_COLORS)
def test_brand_and_states_are_told_apart_by_color(theme: str, a: str, b: str) -> None:
    tokens = _themes()[theme]
    distance = _delta_e(tokens[a], tokens[b])
    assert distance >= 25, f"{theme}: --{a} e --{b} parecidas demais (ΔE {distance:.1f})"


def test_brand_color_is_not_used_as_a_state() -> None:
    """Selos, avisos e contagens usam os tokens de estado. A terracota fica no marcador do item
    ativo e na chamada principal das páginas públicas."""
    for rule in re.findall(r"\.(?:selo|aviso|contagem)\.[a-z]+ \{[^}]*\}", CSS):
        assert "--marca" not in rule and "--cta-publico" not in rule, rule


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


LANDING = CSS.split("/* ================= página inicial pública (D091)", 1)[1]
LANDING_TEXT = [  # (texto, fundo) da página inicial: 4,5:1
    ("suave", "l-areia"), ("texto", "l-areia"), ("l-mar-texto", "l-mar"), ("l-mar-suave", "l-mar"),
    ("acento-texto", "l-areia"), ("suave", "l-concha"), ("texto", "l-concha"),
    ("acento-texto", "l-concha"),
    ("l-mata", "superficie"),  # estado no cartão do mock
]  # fmt: skip
LANDING_UI = [  # ícones e filetes: 3:1
    ("l-mar-texto", "l-mar"), ("acento", "l-concha"), ("borda-forte", "fundo"),
]  # fmt: skip


def _landing_themes() -> dict[str, dict[str, str]]:
    """Tokens `--l-*` da página inicial (D091) sobre os do painel, nos dois temas."""
    light_block, _, rest = LANDING.partition("@media (prefers-color-scheme: dark)")
    base = _themes()
    light = {**base["claro"], **_tokens_of(light_block)}
    dark = {**base["escuro"], **_tokens_of(light_block), **_tokens_of(rest.split("}", 2)[0])}
    return {"claro": light, "escuro": dark}


def _tokens_of(block: str) -> dict[str, str]:
    return dict(re.findall(r"--(l-[a-z-]+):\s*(#[0-9a-fA-F]{6})\b", block))


@pytest.mark.parametrize("theme", ["claro", "escuro"])
@pytest.mark.parametrize(("pairs", "minimum"), [(LANDING_TEXT, 4.5), (LANDING_UI, 3.0)])
def test_landing_colors_are_aa(theme: str, pairs: list[tuple[str, str]], minimum: float) -> None:
    tokens = _landing_themes()[theme]
    for fg, bg in pairs:
        ratio = contrast(tokens[fg], tokens[bg])
        assert ratio >= minimum, f"{theme}: --{fg} sobre --{bg} = {ratio:.2f}:1"
