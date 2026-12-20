"""Gera os SVG do símbolo A-Z (D133) em `app/web/static/marca/`, com os mesmos nomes de arquivo.

Uso: `python3 scripts/gerar_marca_az.py [pasta]` (padrão: `app/web/static/marca`). Os PNG, o
`favicon.ico` e a `og-image.png` saem desses SVG renderizados no Chromium; a vitrine tem o próprio
gerador (`make marketing-og`).

A-Z: grade 2 x 2 lida em Z, do código ao corretor. Q1 módulos de QR (a entrada pela placa ou pelo
link), Q2 balão do assistente, Q3 confere (a regra certa), Q4 pessoa da equipe com ponta de balão.
Em 16 px o desenho é outro, feito na grade de pixels (quadrantes de 7 px, calha de 2 px).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

PASTA_PADRAO = Path("app/web/static/marca")
GRADE = 21  # lado do símbolo completo, em unidades do viewBox
CREME = "#f6f4ef"


@dataclass(frozen=True)
class Tema:
    """Cor de cada quadrante (Q1..Q4) e dos detalhes vazados (pontos, confere, figura)."""

    q1: str
    q2: str
    q3: str
    q4: str
    detalhe: str


TEMAS = {
    "claro": Tema("#22304a", "#22304a", "#2c6a4a", "#bd4e1c", "#ffffff"),
    "escuro": Tema("#eeebe5", "#eeebe5", "#7cc79f", "#e8772f", "#121a29"),
    "mono": Tema("#161d2b", "#161d2b", "#161d2b", "#161d2b", "#ffffff"),
    "negativo": Tema("#ffffff", "#ffffff", "#ffffff", "#ffffff", "#161d2b"),
}
CABECALHO = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" role="img"'
    ' aria-label="Assistente Certo"{extra}><title>Assistente Certo</title>'
)
MODULOS = ((0, 0), (1, 0), (2, 1), (0, 2), (1, 2), (2, 2), (1, 1))  # 7 de 9, como um QR
BALAO = (
    "M13 0.4 H19 A1.6 1.6 0 0 1 20.6 2 V7 A1.6 1.6 0 0 1 19 8.6 H14.9 L12 9.9 L12.5 8.4"
    " A1.6 1.6 0 0 1 11.4 7 V2 A1.6 1.6 0 0 1 13 0.4 Z"
)
PESSOA_COM_PONTA = (
    "M13.2 11.4 H18.8 A1.8 1.8 0 0 1 20.6 13.2 V17.4 A1.8 1.8 0 0 1 19.4 19.1"
    " L20.4 20.7 L17.3 19.2 H13.2 A1.8 1.8 0 0 1 11.4 17.4 V13.2 A1.8 1.8 0 0 1 13.2 11.4 Z"
)


def _rect(x: float, y: float, w: float, h: float, cor: str, *, raio: float = 0) -> str:
    canto = f' rx="{raio}"' if raio else ""
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}"{canto} fill="{cor}"/>'


def desenho(tema: Tema, *, ponta: bool = True) -> str:
    """Corpo do símbolo completo, no viewBox 0 0 21 21 (para 32 px ou mais)."""
    d = tema.detalhe
    partes = [
        _rect(round(0.4 + i * 3.2, 1), round(0.4 + j * 3.2, 1), 2.8, 2.8, tema.q1, raio=0.5)
        for i, j in MODULOS
    ]
    partes.append(f'<path d="{BALAO}" fill="{tema.q2}"/>')
    partes += [f'<circle cx="{cx}" cy="4.5" r="0.85" fill="{d}"/>' for cx in (13.9, 16, 18.1)]
    partes.append(f'<circle cx="5" cy="16" r="4.6" fill="{tema.q3}"/>')
    partes.append(
        f'<path d="M2.9 16.1 L4.4 17.6 L7.2 14.7" fill="none" stroke="{d}" stroke-width="1.3"'
        ' stroke-linecap="round" stroke-linejoin="round"/>'
    )
    if ponta:
        partes.append(f'<path d="{PESSOA_COM_PONTA}" fill="{tema.q4}"/>')
        cabeca, ombro, base = 14.3, 15.8, 18.0
    else:
        partes.append(_rect(11.4, 11.4, 9.2, 9.2, tema.q4, raio=1.8))
        cabeca, ombro, base = 14.6, 16.2, 18.6
    partes.append(f'<circle cx="16" cy="{cabeca}" r="1.35" fill="{d}"/>')
    partes.append(
        f'<path d="M13.6 {base} C13.9 {ombro + 0.4:.1f} 14.8 {ombro} 16 {ombro}'
        f' C17.2 {ombro} 18.1 {ombro + 0.4:.1f} 18.4 {base} Z" fill="{d}"/>'
    )
    return "".join(partes)


def desenho_16px(tema: Tema) -> str:
    """Corpo da versão de 16 px, desenhada na grade de pixels (viewBox 0 0 16 16)."""
    d = tema.detalhe
    pixels = [(0, 0, 3, 3, tema.q1), (4, 0, 3, 3, tema.q1), (4, 4, 3, 3, tema.q1)]
    pixels += [(1, 5, 1, 1, tema.q1)]
    pixels += [(10, 0, 5, 1, tema.q2), (9, 1, 7, 4, tema.q2), (10, 5, 5, 1, tema.q2)]
    pixels += [(9, 6, 2, 1, tema.q2)] + [(x, 3, 1, 1, d) for x in (10, 12, 14)]
    circulo = ((2, 3), (1, 5), (0, 7), (0, 7), (0, 7), (1, 5), (2, 3))
    pixels += [(x0, 9 + i, w, 1, tema.q3) for i, (x0, w) in enumerate(circulo)]
    pixels += [(x, y, 1, 1, d) for x, y in ((1, 12), (2, 13), (3, 12), (4, 11), (5, 10))]
    pixels += [(10, 9, 5, 1, tema.q4), (9, 10, 7, 5, tema.q4), (10, 15, 5, 1, tema.q4)]
    pixels += [(12, 10, 1, 1, d), (11, 11, 3, 1, d), (11, 13, 3, 1, d), (10, 14, 5, 1, d)]
    return "".join(_rect(x, y, w, h, cor) for x, y, w, h, cor in pixels)


def simbolo(tema: str) -> str:
    return CABECALHO.format(vb=f"0 0 {GRADE} {GRADE}", extra="") + desenho(TEMAS[tema]) + "</svg>\n"


def simbolo_16px(tema: str) -> str:
    cabecalho = CABECALHO.format(vb="0 0 16 16", extra=' shape-rendering="crispEdges"')
    return cabecalho + desenho_16px(TEMAS[tema]) + "</svg>\n"


def icone(lado: float, margem: float) -> str:
    """Ícone de app 512 x 512 sobre o creme; `lado` é o tamanho do símbolo."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
        f'<rect width="512" height="512" fill="{CREME}"/>'
        f'<g transform="translate({margem} {margem}) scale({lado / GRADE:.5f})">'
        f"{desenho(TEMAS['claro'])}</g></svg>\n"
    )


def troca_simbolo_no_logo(svg: str, tema: str, x0: float, lado: float) -> str:
    """Troca o primeiro grupo `<g>` do logo (o símbolo) pelo A-Z num quadrado de `lado`."""
    inicio = svg.index("<g")
    fim = svg.index("</g>", inicio) + len("</g>")
    grupo = f'<g transform="translate({x0} 3) scale({lado / GRADE:.5f})">'
    return svg[:inicio] + grupo + desenho(TEMAS[tema]) + "</g>" + svg[fim:]


def gerar(pasta: Path) -> None:
    for tema in TEMAS:
        nome = f"simbolo-{tema}.svg"
        (pasta / nome).write_text(simbolo(tema), encoding="utf-8")
    (pasta / "simbolo-16px.svg").write_text(simbolo_16px("claro"), encoding="utf-8")
    (pasta / "simbolo-16px-escuro.svg").write_text(simbolo_16px("escuro"), encoding="utf-8")
    (pasta / "favicon.svg").write_text(simbolo_16px("claro"), encoding="utf-8")
    (pasta / "icone-app.svg").write_text(icone(368, 72), encoding="utf-8")
    (pasta / "icone-app-maskable.svg").write_text(icone(300, 106), encoding="utf-8")
    for arquivo in sorted(pasta.glob("logo-*.svg")):
        tema = next(t for t in TEMAS if arquivo.stem.endswith(t))
        # O horizontal tem o símbolo à esquerda (x 4); o vertical, centrado em x 106,4.
        x0 = 4 if "horizontal" in arquivo.name else 60.9
        svg = arquivo.read_text(encoding="utf-8")
        arquivo.write_text(troca_simbolo_no_logo(svg, tema, x0, 91), encoding="utf-8")


if __name__ == "__main__":
    gerar(Path(sys.argv[1]) if len(sys.argv) > 1 else PASTA_PADRAO)
