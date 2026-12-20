"""Atlas BPM do operador (D134): monta a página a partir do inventário gerado.

- `carregar()` lê `app/web/content/atlas_bpm.json` (gerado por `make atlas`, conferido em teste).
- `pagina(...)` renderiza o template `operator/atlas_bpm.html` (CSS e JS em arquivo: CSP
  `script-src 'self'; style-src 'self'`, sem handler embutido).
- `pagina_offline(...)` troca os `<link>`/`<script src>`/imagens de `/static` pelo conteúdo, para
  um HTML único que abre com duplo clique, sem servidor e sem rede.
- `markdown(...)` gera o snapshot em Markdown.

Os diagramas (raias das fichas L1 e grafo de dependências) saem em SVG desenhado no servidor a
partir das posições calculadas aqui: funcionam sem JS, na impressão e no arquivo offline.
"""

from __future__ import annotations

import base64
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from app.web.common import WEB_DIR, templates

INVENTARIO: Final = WEB_DIR / "content" / "atlas_bpm.json"
STATIC: Final = WEB_DIR / "static"
NO_L: Final = 132
NO_A: Final = 44
COL: Final = 156
LINHA: Final = 58
ROTULO_RAIA: Final = 108
SECOES: Final = (
    ("visao", "Visão do Todo (L0) & Metáfora-Âncora", "panorama estudo"),
    ("evolucao", "Evolução dos Processos", "panorama estudo"),
    ("negocio-infra", "Negócio vs. Infraestrutura & Dependências", "panorama estudo"),
    ("simulador", "Simulador Vivo de Instância", "estudo"),
    ("pulso", "Pulso Operacional Vivo", "consulta"),
    ("catalogo", "Catálogo Completo de Processos", "estudo consulta"),
    ("regras", "Central de Regras e Caminhos de Exceção", "estudo"),
    ("alertas", "Alertas, Cobertura & Pendências", "panorama"),
    ("glossario", "Glossário Vivo", "consulta"),
    ("guia-ceo", "Guia do CEO, Quiz & Memorização", "panorama consulta"),
)
TRILHAS: Final = {
    "todas": "Tudo",
    "panorama": "⚡ Panorama CEO (5 min)",
    "estudo": "🧭 Estudo Profundo (Arquitetura)",
    "consulta": "🔎 Consulta Rápida (Operação)",
}
LENTES: Final = {"ceo": "📊 CEO / Negócio", "infra": "⚙️ Engenharia / Infra", "dpo": "🔐 DPO / LGPD"}
BANDAS: Final = (
    ("Comercial e sucesso", ("P-10", "P-10B", "P-11", "P-12", "P-13")),
    ("Produção do serviço", ("P-05", "P-06", "P-01", "P-02", "P-03", "P-07", "P-08", "P-04")),
    ("Estratégico e plataforma", ("P-20", "P-21", "P-22", "P-23")),
)


@lru_cache(maxsize=1)
def carregar() -> dict[str, Any]:
    dados: dict[str, Any] = json.loads(INVENTARIO.read_text(encoding="utf-8"))
    return dados


# ------------------------------------------------------------------ diagramas em SVG


def _linhas(texto: str, largura: int = 19) -> list[str]:
    palavras, linhas, atual = texto.split(), [], ""
    for p in palavras:
        if len(atual) + len(p) + 1 > largura and atual:
            linhas.append(atual)
            atual = p
        else:
            atual = f"{atual} {p}".strip()
    linhas.append(atual)
    if len(linhas) > 2:  # noqa: PLR2004 - duas linhas no nó; o texto completo vai no <title>
        linhas = [linhas[0], linhas[1][: largura - 1] + "…"]
    return linhas


def layout_fluxo(fluxo: dict[str, Any]) -> dict[str, Any] | None:
    """Raias horizontais, colunas pela distância desde o início, nós empilhados na célula."""
    nos = fluxo.get("nos") or []
    if not nos:
        return None
    raias = fluxo["raias"] or ["Fluxo"]
    pilhas: dict[tuple[str, int], int] = {}
    slots: dict[str, int] = {}
    for no in nos:
        chave = (no["raia"], no["coluna"])
        slots[no["id"]] = pilhas.get(chave, 0)
        pilhas[chave] = slots[no["id"]] + 1
    altura_raia = {r: max([v for (rr, _), v in pilhas.items() if rr == r] or [1]) for r in raias}
    y0, faixas = 0, []
    for r in raias:
        h = altura_raia[r] * LINHA + 12
        faixas.append({"nome": r, "y": y0, "h": h})
        y0 += h
    topo = {f["nome"]: f["y"] for f in faixas}
    pos = {}
    for no in nos:
        x = ROTULO_RAIA + 10 + no["coluna"] * COL
        y = topo.get(no["raia"], 0) + 8 + slots[no["id"]] * LINHA
        pos[no["id"]] = (x, y)
    largura = ROTULO_RAIA + 20 + (max(n["coluna"] for n in nos) + 1) * COL
    return {
        "largura": largura, "altura": y0, "faixas": faixas,
        "nos": [{**no, "x": pos[no["id"]][0], "y": pos[no["id"]][1], "w": NO_L, "h": NO_A,
                 "linhas": _linhas(no["rotulo"])} for no in nos],
        "arestas": [_seta(pos, a) for a in fluxo["arestas"] if a[0] in pos and a[1] in pos],
    }  # fmt: skip


def _seta(pos: dict[str, tuple[int, int]], aresta: list[str]) -> dict[str, Any]:
    (x1, y1), (x2, y2) = pos[aresta[0]], pos[aresta[1]]
    if x2 > x1:
        a, b = (x1 + NO_L, y1 + NO_A // 2), (x2, y2 + NO_A // 2)
    elif x2 < x1:
        a, b = (x1, y1 + NO_A // 2), (x2 + NO_L, y2 + NO_A // 2)
    else:
        baixo = y2 > y1
        a = (x1 + NO_L // 2, y1 + (NO_A if baixo else 0))
        b = (x2 + NO_L // 2, y2 + (0 if baixo else NO_A))
    return {"x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1], "rotulo": aresta[2],
            "pontilhada": aresta[3] == "pontilhada"}  # fmt: skip


def layout_grafo(dados: dict[str, Any]) -> dict[str, Any]:
    """Três bandas (comercial, produção, estratégico) com os processos do L0, em grade."""
    existentes = {p["id"]: p for p in dados["processos"]}
    por_linha, bandas, nos, y = 5, [], [], 0
    for titulo, codigos in BANDAS:
        presentes = [c for c in codigos if c in existentes]
        linhas = (len(presentes) + por_linha - 1) // por_linha
        h = 34 + linhas * 70
        bandas.append({"titulo": titulo, "y": y, "h": h})
        for i, c in enumerate(presentes):
            nos.append(
                {
                    "id": c,
                    "nome": existentes[c]["nome"],
                    "dominio": existentes[c]["dominio"],
                    "status": existentes[c]["status"],
                    "x": 16 + (i % por_linha) * 172,
                    "y": y + 30 + (i // por_linha) * 70,
                }
            )
        y += h + 8
    pos = {n["id"]: (n["x"], n["y"]) for n in nos}
    arestas = []
    for a in dados["dependencias"]["arestas"]:
        if a["de"] in pos and a["para"] in pos:
            arestas.append(
                {
                    **_curva(pos[a["de"]], pos[a["para"]]),
                    "de": a["de"],
                    "para": a["para"],
                    "pontilhada": a["estilo"] == "pontilhada",
                }
            )
    return {"largura": 16 + por_linha * 172, "altura": y, "bandas": bandas, "nos": nos,
            "arestas": arestas, "w": NO_L, "h": NO_A}  # fmt: skip


def _curva(a: tuple[int, int], b: tuple[int, int]) -> dict[str, str]:
    """Seta entre nós do grafo: reta entre vizinhos; arco por cima quando pularia um nó."""
    (x1, y1), (x2, y2) = a, b
    if y1 == y2 and abs(x2 - x1) > COL + 20:
        ax, bx = x1 + NO_L // 2, x2 + NO_L // 2
        topo = y1 - 18
        return {"d": f"M{ax},{y1} C{ax},{topo} {bx},{topo} {bx},{y2}"}
    s = _seta({"a": a, "b": b}, ["a", "b", "", ""])
    return {"d": f"M{s['x1']},{s['y1']} L{s['x2']},{s['y2']}"}


# ------------------------------------------------------------------ contexto da página


def resumo(dados: dict[str, Any]) -> dict[str, Any]:
    cob = dados["cobertura"]
    celulas = sum(v for linha in cob for k, v in linha.items() if k != "id")
    total = len(cob) * 4
    lacunas = sum(len(p["lacunas"]) for p in dados["processos"]) + len(dados["alertas"])
    return {
        "cobertura_pct": round(100 * celulas / total) if total else 0,
        "lacunas": lacunas,
        "excecoes": _excecoes(dados),
    }


def _excecoes(dados: dict[str, Any]) -> list[dict[str, str]]:
    """Caminhos de exceção: o que as fichas dizem que nunca pode falhar + eventos de borda e
    temporizadores dos `.bpmn` servidos em /fluxo."""
    out = []
    for p in dados["processos"]:
        for e in p["excecoes"]:
            out.append(
                {"origem": p["id"], "tipo": "Exceção declarada", "texto": e, "fonte": p["fonte"]}
            )
        for o in p["orquestracao"]:
            if re.search(r"fail-closed|nunca|404|409|429|recus|bloque|não derruba|trava", o, re.I):
                out.append({"origem": p["id"], "tipo": "Fail-closed / tolerância", "texto": o,
                            "fonte": p["fonte"]})  # fmt: skip
    for a in dados["modelos_tecnicos"]:
        for chave, rotulo in (
            ("limite", "Evento de borda (BPMN)"),
            ("timers", "Temporizador (BPMN)"),
        ):
            for nome in a["anatomia"].get(chave, []):
                out.append(
                    {"origem": a["id"], "tipo": rotulo, "texto": nome, "fonte": a["bpmn"] or ""}
                )
    return out


def contexto(
    dados: dict[str, Any], *, pulso: dict[str, Any] | None, versao_app: str | None,
    offline: bool, base_url: str,
) -> dict[str, Any]:  # fmt: skip
    layouts = {p["id"]: layout_fluxo(p["fluxo"]) for p in dados["processos"]}
    return {
        "d": dados, "pulso": pulso, "versao_app": versao_app, "offline": offline,
        "base": base_url.rstrip("/"), "secoes": SECOES, "trilhas": TRILHAS, "lentes": LENTES,
        "layouts": layouts, "grafo": layout_grafo(dados), "r": resumo(dados),
        "acs": {a["id"]: a for a in dados["modelos_tecnicos"]},
        "regras_por_id": {r["id"]: r for r in dados["regras"]},
        "glossario": {g["termo"]: g["definicao"] for g in dados["roteiro"]["glossario"]},
        "dados_js": {
            "cenarios": dados["roteiro"]["cenarios"], "glossario": dados["roteiro"]["glossario"],
            "quiz": dados["roteiro"]["ceo"]["quiz"], "offline": offline,
            "arestas": dados["dependencias"]["arestas"],
            "regras": {r["id"]: {"nome": r["nome"], "riscos": r["riscos"]} for r in dados["regras"]},  # noqa: E501
            "risco_rotulo": dados["risco_rotulo"],
        },
    }  # fmt: skip


def pagina(
    dados: dict[str, Any], *, pulso: dict[str, Any] | None, versao_app: str | None,
    offline: bool = False, base_url: str = "",
) -> str:  # fmt: skip
    template = templates.env.get_template("operator/atlas_bpm.html")
    ctx = contexto(dados, pulso=pulso, versao_app=versao_app, offline=offline, base_url=base_url)
    return template.render(**ctx)


# ------------------------------------------------------------------ exportações

_STATIC_REF = re.compile(r'(href|src)="/static/([\w./-]+?)(?:\?v=[0-9a-f]+)?"')
_MIME: Final = {".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}


def _ler_static(nome: str) -> bytes:
    caminho = (STATIC / nome).resolve()
    if not caminho.is_relative_to(STATIC.resolve()) or not caminho.is_file():
        raise ValueError(f"arquivo estático inexistente: {nome}")
    return caminho.read_bytes()


def pagina_offline(
    dados: dict[str, Any], *, pulso: dict[str, Any] | None, versao_app: str | None,
    base_url: str = "",
) -> str:  # fmt: skip
    """HTML único: CSS e JS embutidos, imagens em `data:`; links de /fluxo ficam absolutos
    (`base_url`) ou relativos com aviso na tela quando aberto por arquivo."""
    html = pagina(dados, pulso=pulso, versao_app=versao_app, offline=True, base_url=base_url)
    css = _ler_static("atlas-bpm.css").decode()
    js = _ler_static("atlas-bpm.js").decode().replace("</", "<\\/")
    html = re.sub(r'<link rel="stylesheet" href="/static/atlas-bpm\.css[^"]*">',
                  lambda _m: f"<style>\n{css}</style>", html)  # fmt: skip
    html = re.sub(r'<script src="/static/atlas-bpm\.js[^"]*" defer></script>',
                  lambda _m: f"<script>\n{js}</script>", html)  # fmt: skip
    return _STATIC_REF.sub(_data_uri, html)


def _data_uri(m: re.Match[str]) -> str:
    nome = m.group(2)
    mime = _MIME.get(Path(nome).suffix)
    if mime is None or not nome.startswith("marca/"):  # diagramas de /fluxo ficam como link
        return m.group(0)
    corpo = base64.b64encode(_ler_static(nome)).decode()
    return f'{m.group(1)}="data:{mime};base64,{corpo}"'


def markdown(dados: dict[str, Any]) -> str:
    c = dados["contagens"]
    out = [
        "# Atlas BPM · Assistente Certo (snapshot)", "",
        f"Impressão digital das fontes: `{dados['impressao_digital']}` · formato `{dados['formato']}`.",  # noqa: E501
        "", "## Contagens", "",
        f"- Processos P-xx: {c['processos']} ({c['processos_negocio']} negócio, {c['processos_infra']} infra)",  # noqa: E501
        f"- Regras: {c['dmn_negocio']} DMN-0x · {c['dmn_comercial']} DMN-C0x · {c['dmn_geradas']} geradas",  # noqa: E501
        f"- Modelos AC-xx: {c['ac_total']} ({c['ac_com_modelo']} com .bpmn)",
        f"- Migração head: {c['migracao_head']}", "", "## Processos", "",
        "| Código | Processo | Status | Regras | Sincronismo |", "|---|---|---|---|---|",
    ]  # fmt: skip
    for p in dados["processos"]:
        sinc = ", ".join(dados["sinc_rotulo"][s] for s in p["sincronismo"])
        regras = ", ".join(p["regras"]) or "—"
        out.append(f"| {p['id']} | {p['nome']} | {p['status_rotulo']} | {regras} | {sinc} |")
    out += [
        "",
        "## Regras",
        "",
        "| Código | Tipo | Regra | Hit policy | Processos |",
        "|---|---|---|---|---|",
    ]
    for r in dados["regras"]:
        processos = ", ".join(r["processos"])
        out.append(f"| {r['id']} | {r['tipo']} | {r['nome']} | {r['hit_policy']} | {processos} |")
    out += ["", "## Alertas de consistência", ""]
    out += [
        f"- **{a['titulo']}:** {a['detalhe']} → {a['acao']} (`{a['fonte']}`)"
        for a in dados["alertas"]
    ]
    return "\n".join(out) + "\n"
