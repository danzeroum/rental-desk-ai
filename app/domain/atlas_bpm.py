"""Inventário do Atlas BPM do operador (D134): lê os textos reais dos processos e monta o modelo.

Puro: recebe o texto de cada arquivo-fonte (`Fontes.textos`, caminho relativo → texto) e a lista
de caminhos que existem no repositório (`Fontes.arquivos`); não abre arquivo, não acessa rede nem
relógio. Quem lê o disco é `scripts/gerar_atlas_bpm.py`, que grava o resultado em
`app/web/content/atlas_bpm.json` (conferido em teste contra as fontes: nada fica fora de sincronia).

Fontes: L0 (tabela mestre), fichas L1 (`P-xx`), tabelas L2 (`DMN-01..06`), o motor comercial
(`DMN-C01..C08` em `regras_dmn.py`, descrições na ficha P-10B), o catálogo técnico (`AC-xx` e
`DMN-xx.x` gerados), os `.bpmn` servidos em `/fluxo` (raias e eventos), `DECISIONS.md`, o compose
de produção, as migrações e o catálogo comercial. O que a fonte não diz vira **lacuna**, nunca
um valor inventado.
"""

from __future__ import annotations

import hashlib
import html
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

FORMATO: Final = "atlas-bpm-v1"
PROC_DIR: Final = "docs/processos"
L0: Final = f"{PROC_DIR}/L0-CADEIA-DE-VALOR-CEO.md"
CATALOGO: Final = f"{PROC_DIR}/CATALOGO.md"
PAINEL: Final = f"{PROC_DIR}/PAINEL-BPM-OPERACIONAL.md"
MINING: Final = f"{PROC_DIR}/PROCESS-MINING-READINESS.md"
REGRAS_C: Final = "app/domain/comercial/regras_dmn.py"
MOTOR_C: Final = "app/domain/comercial/motor.py"
CATALOGO_C: Final = "app/domain/comercial/catalogo_comercial.yaml"
DECISIONS: Final = "docs/DECISIONS.md"
COMPOSE: Final = "deploy/docker-compose.yml"
FLUXO_STATIC: Final = "app/web/static/fluxo"
FLUXO_URL: Final = "/static/fluxo"
MIGRACOES: Final = "migrations/versions"

STATUS_ROTULO: Final = {
    "em_producao": "Em produção",
    "planejado_ciclo_2": "Planejado (Ciclo 2)",
    "backlog": "Backlog",
    "congelado": "Congelado",
    "operacao_ceo": "Operação do CEO",
}
FUTURO: Final = ("[Alvo Ciclo 2]", "[Backlog]", "[Alvo futuro]", "[Congelado]")
SINC_ROTULO: Final = {
    "em_codigo": "Em código",
    "em_markdown": "Em Markdown",
    "diagrama_fluxo": "Diagrama .bpmn em /fluxo",
    "em_implantacao": "Em implantação",
    "dependencia_externa": "Dependência externa",
    "sem_codigo": "Sem código (backlog/congelado)",
}
INFRA_CODES: Final = frozenset({"P-20", "P-21", "P-22", "P-23"})
RISCOS: Final = {
    "dinheiro": ("valor", "preço", "frete", "garantia", "preco", "desconto", "lance", "cobrança",
                 "cartão", "R$", "contraproposta", "dinheiro", "mensalidade", "tarifa"),
    "dado_pessoal": ("endereço", "D101", "dado pessoal", "CEP", "contato", "cartão", "titular",
                     "anonimiza", "lista de clientes"),
    "seguranca": ("injeção", "engenharia social", "link", "assinatura", "404", "recusa",
                  "concorrente", "bloqueia"),
    "humano": ("passagem", "corretor", "responsável", "humano", "gestor", "Takeover"),
    "disponibilidade": ("retirado", "prazo", "semelhantes", "horário", "feriado", "fora do escopo",
                        "temporada", "catálogo"),
}  # fmt: skip
RISCO_ROTULO: Final = {
    "dinheiro": "Dinheiro e preço",
    "dado_pessoal": "Dado pessoal (LGPD)",
    "seguranca": "Segurança / fail-closed",
    "humano": "Humano no circuito",
    "disponibilidade": "Catálogo e horário",
}

HIT: Final = {
    "F": "FIRST",
    "C": "COLLECT",
    "U": "UNIQUE",
    "R": "RULE ORDER",
    "P": "PRIORITY",
    "A": "ANY",
    "O": "OUTPUT ORDER",
}
_TICK = re.compile(r"`([^`\n]+)`")
_REPO_PATH = re.compile(
    r"^(?:app|tests|scripts|docs|deploy|migrations|marketing|\.github)/[\w./-]*[\w/]$"
)
_DEC = re.compile(r"\bD(\d{3})\b")
_DMN = re.compile(r"\bDMN-(?:C\d{2}|\d{2}(?:\.\d)?)\b")
_AC = re.compile(r"\bAC-\d{2}(?:\.\d+)*\b")
_STATUS = re.compile(r"\*\*Status real:\*\*\s*`([a-z_0-9]+)`")
_MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


@dataclass(frozen=True)
class Fontes:
    textos: Mapping[str, str]
    """Caminho relativo à raiz do repositório → conteúdo (UTF-8)."""
    arquivos: frozenset[str]
    """Todos os caminhos de arquivo do repositório (para conferir as citações)."""

    def texto(self, path: str) -> str:
        return self.textos.get(path, "")

    def existe(self, path: str) -> bool:
        clean = path.rstrip("/")
        return clean in self.arquivos or any(a.startswith(clean + "/") for a in self.arquivos)


# ------------------------------------------------------------------ utilidades de texto


def limpar(texto: str) -> str:
    """Markdown leve → texto: sem crases, negrito, links e quebras `<br/>`."""
    out = _MD_LINK.sub(r"\1", texto.replace("<br/>", " ").replace("<br>", " "))
    out = out.replace("**", "").replace("`", "")
    return re.sub(r"\s+", " ", out).strip()


def secoes(texto: str, nivel: int = 2) -> dict[str, str]:
    """Título (sem numeração) → corpo, para os títulos do nível dado."""
    marca = "#" * nivel + " "
    out: dict[str, str] = {}
    atual: str | None = None
    for linha in texto.splitlines():
        if linha.startswith(marca):
            atual = re.sub(r"^\d+\.\s*", "", linha[len(marca) :]).strip()
            out[atual] = ""
        elif linha.startswith("#" * (nivel - 1) + " ") and nivel > 1:
            atual = None
        elif atual is not None:
            out[atual] += linha + "\n"
    return out


def tabela(corpo: str) -> list[list[str]]:
    """Linhas de dados da primeira tabela Markdown do corpo (sem cabeçalho e separador)."""
    linhas = [ln.strip() for ln in corpo.splitlines() if ln.strip().startswith("|")]
    rows = [[c.strip() for c in ln.strip("|").split("|")] for ln in linhas]
    return [r for r in rows[2:] if r]


def marcadores(corpo: str) -> list[str]:
    """Itens de lista `- ...` com as linhas de continuação juntas."""
    itens: list[str] = []
    for linha in corpo.splitlines():
        if linha.startswith("- "):
            itens.append(linha[2:].strip())
        elif itens and linha.startswith("  ") and linha.strip():
            itens[-1] += " " + linha.strip()
    return itens


def caminhos(texto: str) -> list[str]:
    found: list[str] = []
    for token in _TICK.findall(texto):
        cand = token.split()[0].split(":")[0]
        if _REPO_PATH.match(cand) and cand not in found:
            found.append(cand)
    return found


def decisoes_citadas(texto: str) -> list[str]:
    return sorted({f"D{n}" for n in _DEC.findall(texto)})


def expandir(texto: str, universo: Iterable[str] = ()) -> list[str]:
    """`DMN-C01 a DMN-C08, DMN-03` → lista; `AC-02.1 a AC-02.8` usa a ordem do universo."""
    ordem = list(universo)
    out: list[str] = []
    for parte in re.split(r",|·", texto):
        m = re.search(r"\b((?:DMN|AC)-[\w.]+)\s+a\s+((?:DMN|AC)-[\w.]+)", parte)
        if m and m.group(1) in ordem and m.group(2) in ordem:
            i, j = ordem.index(m.group(1)), ordem.index(m.group(2))
            out += ordem[i : j + 1]
        elif m and m.group(1).startswith("DMN-C"):
            a, b = int(m.group(1)[5:]), int(m.group(2)[5:])
            out += [f"DMN-C{n:02d}" for n in range(a, b + 1)]
        else:
            out += _DMN.findall(parte) + _AC.findall(parte)
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------ fluxo Mermaid (L1)

_EDGE = re.compile(r'\s*(-->|-\.->)(?:\|"?([^|]*?)"?\|)?\s*')
_NODE = re.compile(
    r'^([A-Za-z][\w]*)\s*(\(\("(?P<ev>.*?)"\)\)|\{"(?P<gw>.*?)"\}|\[\("(?P<db>.*?)"\)\]'
    r'|\["(?P<tk>.*?)"\]|\(\["(?P<ev2>.*?)"\]\))?$'
)
_TAG = re.compile(r"^\[(Regra DMN|Humana|Automática Síncrona|Automática Assíncrona)\]\s*")


def _no(seg: str) -> tuple[str, dict[str, str] | None]:
    m = _NODE.match(seg.strip())
    if not m:
        return seg.strip(), None
    texto = next((m.group(g) for g in ("ev", "gw", "db", "tk", "ev2") if m.group(g)), None)
    if texto is None:
        return m.group(1), None
    tipo = {"ev": "evento", "ev2": "evento", "gw": "gateway", "db": "dados", "tk": "tarefa"}
    grupo = next(g for g in ("ev", "gw", "db", "tk", "ev2") if m.group(g))
    rotulo = limpar(texto)
    tag = _TAG.match(rotulo)
    categoria = tag.group(1) if tag else ""
    rotulo = _TAG.sub("", rotulo)
    return m.group(1), {"rotulo": rotulo, "tipo": tipo[grupo], "categoria": categoria}


def mermaid(texto: str) -> dict[str, Any]:
    """Raias (subgraph), nós e arestas do primeiro bloco ```mermaid do texto."""
    bloco = re.search(r"```mermaid\n(.*?)```", texto, re.S)
    if not bloco:
        return {"raias": [], "nos": [], "arestas": []}
    nos: dict[str, dict[str, Any]] = {}
    arestas: list[list[str]] = []
    raias: list[str] = []
    raia = "Fluxo"
    for bruta in bloco.group(1).splitlines():
        linha = bruta.strip()
        sg = re.match(r'subgraph\s+\w+\["(.*?)"\]', linha)
        if sg:
            raia = limpar(sg.group(1))
            raias.append(raia)
            continue
        if linha == "end":
            raia = "Fluxo"
            continue
        if not linha or linha.startswith(("flowchart", "%%")):
            continue
        _linha_mermaid(linha, raia, nos, arestas)
    if any(n["raia"] == "Fluxo" for n in nos.values()) and "Fluxo" not in raias:
        raias.insert(0, "Fluxo")
    _papeis_dos_eventos(nos, arestas)
    return {"raias": raias, "nos": [{"id": k, **v} for k, v in nos.items()], "arestas": arestas}


def _linha_mermaid(
    linha: str, raia: str, nos: dict[str, dict[str, Any]], arestas: list[list[str]]
) -> None:
    partes = _EDGE.split(linha)
    ids: list[str] = []
    for seg in partes[0::3]:
        nid, dados = _no(seg)
        if dados and nid not in nos:
            nos[nid] = {**dados, "raia": raia}
        elif nid not in nos:
            nos[nid] = {"rotulo": nid, "tipo": "referencia", "categoria": "", "raia": raia}
        ids.append(nid)
    for i in range(len(ids) - 1):
        estilo = "pontilhada" if partes[1 + i * 3] == "-.->" else "cheia"
        rotulo = limpar(partes[2 + i * 3] or "")
        arestas.append([ids[i], ids[i + 1], rotulo, estilo])


def _papeis_dos_eventos(nos: dict[str, dict[str, Any]], arestas: list[list[str]]) -> None:
    entra = {a[1] for a in arestas}
    sai = {a[0] for a in arestas}
    for nid, no in nos.items():
        if no["tipo"] not in {"evento", "referencia"}:
            continue
        if no["tipo"] == "referencia":
            no["tipo"] = "evento"
        no["papel"] = "inicio" if nid not in entra else "fim" if nid not in sai else "intermediario"
    _layout(nos, arestas)


def _layout(nos: dict[str, dict[str, Any]], arestas: list[list[str]]) -> None:
    """Coluna = maior distância desde um início (sem ciclos); usada pelo mini-diagrama."""
    coluna = dict.fromkeys(nos, 0)
    for _ in range(len(nos)):
        mudou = False
        for a, b, *_ in arestas:
            if coluna[b] < coluna[a] + 1 and coluna[a] + 1 < len(nos):
                coluna[b] = coluna[a] + 1
                mudou = True
        if not mudou:
            break
    for nid, col in coluna.items():
        nos[nid]["coluna"] = col


# ------------------------------------------------------------------ BPMN servido em /fluxo

_BPMN_EL = re.compile(r'<bpmn:(\w+)\s+id="([^"]+)"([^>]*?)(/?)>')
_NAME = re.compile(r'name="([^"]*)"')


def bpmn(texto: str) -> dict[str, list[str]]:
    """Anatomia de um `.bpmn` (por expressão regular: arquivo do próprio repositório)."""
    out: dict[str, list[str]] = {
        "pools": [], "raias": [], "inicio": [], "intermediarios": [], "fim": [],
        "timers": [], "limite": [], "gateways": [], "regras": [], "humanas": [],
    }  # fmt: skip
    for m in _BPMN_EL.finditer(texto):
        tag, attrs = m.group(1), m.group(3)
        nome = html.unescape(_nome(attrs))
        if not nome:
            continue
        corpo = "" if m.group(4) else texto[m.end() : texto.find(f"</bpmn:{tag}>", m.end())]
        chave = _chave_bpmn(tag, corpo)
        if chave and nome not in out[chave]:
            out[chave].append(nome)
    return out


def _nome(attrs: str) -> str:
    m = _NAME.search(attrs)
    return m.group(1) if m else ""


def _chave_bpmn(tag: str, corpo: str) -> str | None:
    if "timerEventDefinition" in corpo and tag.endswith("Event"):
        return "timers"
    return {
        "participant": "pools", "lane": "raias", "startEvent": "inicio", "endEvent": "fim",
        "intermediateCatchEvent": "intermediarios", "intermediateThrowEvent": "intermediarios",
        "boundaryEvent": "limite", "exclusiveGateway": "gateways", "inclusiveGateway": "gateways",
        "parallelGateway": "gateways", "eventBasedGateway": "gateways",
        "businessRuleTask": "regras", "userTask": "humanas", "manualTask": "humanas",
    }.get(tag)  # fmt: skip


# ------------------------------------------------------------------ L0 e fichas L1


COLUNAS_MESTRE: Final = 7


def tabela_mestre(fontes: Fontes) -> list[dict[str, str]]:
    corpo = secoes(fontes.texto(L0)).get("Tabela mestre", "")
    out = []
    for row in tabela(corpo):
        if len(row) < COLUNAS_MESTRE or not row[0].startswith("P-"):
            continue
        status = _TICK.findall(row[3])
        out.append({
            "id": row[0], "nome": limpar(row[1]), "camada": limpar(row[2]),
            "status": status[0] if status else "", "status_detalhe": limpar(row[3]),
            "regras_txt": limpar(row[4]), "modelos_txt": limpar(row[5]),
            "kpi_principal": limpar(row[6]),
        })  # fmt: skip
    return out


def fichas_l1(fontes: Fontes) -> dict[str, str]:
    """Código P-xx → caminho da ficha que o cobre (fichas de grupo cobrem o intervalo)."""
    out: dict[str, str] = {}
    for path in sorted(p for p in fontes.textos if p.startswith(f"{PROC_DIR}/L1/")):
        nome = path.rsplit("/", 1)[-1]
        m = re.match(r"P-(\d{2})(?:-a-P-(\d{2}))?-", nome)
        if not m:
            continue
        ini, fim = int(m.group(1)), int(m.group(2) or m.group(1))
        for n in range(ini, fim + 1):
            out[f"P-{n:02d}"] = path
        if ini == 10:  # noqa: PLR2004 - a ficha P-10..P-13 também traz o P-10B (D130)
            out["P-10B"] = path
    return out


def _cabecalho_grupo(corpo: str, codigo: str) -> dict[str, str]:
    for row in tabela(corpo):
        if row and row[0] == codigo and len(row) >= 4:  # noqa: PLR2004
            gat, _, sai = limpar(row[3]).partition("→")
            return {"gatilho": gat.strip(), "saida": sai.strip()}
    return {}


def _cabecalho(corpo: str) -> dict[str, str]:
    texto = limpar(corpo)
    gat = re.search(r"Gatilho:\s*(.*?)\s*·\s*Saída:", texto)
    sai = re.search(r"Saída:\s*(.*?)(?:\s*Evolução \(|\s+>\s|$)", texto)
    valores = {
        "gatilho": gat.group(1) if gat else "",
        "saida": sai.group(1).rstrip(".") if sai else "",
    }
    return {k: "" if v.strip() in {"—", "-"} else v for k, v in valores.items()}


def _rastreio_do_codigo(itens: list[str], codigo: str, grupo: bool) -> list[str]:
    if not grupo:
        return itens
    return [i for i in itens if i.startswith(f"{codigo}:") or (codigo == "P-10B" and "P-10B" in i)]


def processo(
    fontes: Fontes, mestre: dict[str, str], ficha: str | None, acs: list[str]
) -> dict[str, Any]:
    codigo = mestre["id"]
    texto = fontes.texto(ficha) if ficha else ""
    sec = secoes(texto)
    grupo = bool(ficha and "-a-P-" in ficha)
    cab = (_cabecalho_grupo(sec.get("Cabeçalho", ""), codigo) if grupo
           else _cabecalho(sec.get("Cabeçalho", "")))  # fmt: skip
    rastro = _rastreio_do_codigo(
        marcadores(sec.get("Exceções e rastreabilidade", "")), codigo, grupo
    )
    lacunas: list[str] = []
    regras = expandir(mestre["regras_txt"], [])
    modelos = expandir(mestre["modelos_txt"], acs)
    atores = [limpar(a) for a in re.split(r"\s·\s", sec.get("Atores", "").strip()) if a.strip()]
    if not ficha:
        lacunas.append("Sem ficha L1 que cubra este código.")
    for campo, valor in (
        ("gatilho próprio", cab.get("gatilho")),
        ("saída própria", cab.get("saida")),
    ):
        if not valor:
            lacunas.append(f"A ficha não declara {campo}.")
    fluxo = mermaid(texto)
    eventos = {
        papel: [n["rotulo"] for n in fluxo["nos"] if n.get("papel") == papel]
        for papel in ("inicio", "intermediario", "fim")
    }
    paths_rastro = caminhos(" ".join(rastro)) if rastro or not grupo else []
    item = {
        "id": codigo,
        "nome": mestre["nome"],
        "camada": mestre["camada"],
        "dominio": "infra" if codigo in INFRA_CODES else "negocio",
        "status": mestre["status"],
        "status_rotulo": STATUS_ROTULO.get(mestre["status"], mestre["status"]),
        "status_detalhe": mestre["status_detalhe"],
        "kpi_principal": mestre["kpi_principal"],
        "regras": regras,
        "modelos": modelos,
        "modelos_txt": mestre["modelos_txt"],
        "fonte": ficha or L0,
        "grupo": grupo,
        "gatilho": cab.get("gatilho", ""),
        "saida": cab.get("saida", ""),
        "atores": atores,
        "fluxo": fluxo,
        "eventos": eventos,
        "gateways": [n["rotulo"] for n in fluxo["nos"] if n["tipo"] == "gateway"],
        "orquestracao": _orquestracao(sec.get("Orquestração e tolerância a falhas", "")),
        "excecoes": [limpar(i.split(":", 1)[1]) for i in rastro if i.startswith("Exceções:")],
        "kpis": limpar(sec.get("KPIs", "")),
        "codigo": [p for p in paths_rastro if not p.startswith(("tests/", "docs/", "marketing/"))],
        "testes": [p for p in paths_rastro if p.startswith("tests/")],
        "documentos": [p for p in paths_rastro if p.startswith(("docs/", "marketing/"))],
        "decisoes": decisoes_citadas(" ".join(rastro) + " " + sec.get("Cabeçalho", "")),
        "pendencias": [limpar(i) for i in rastro if any(m in i for m in FUTURO)],
        "lacunas": lacunas,
    }
    if not item["excecoes"] and not item["orquestracao"]:
        lacunas.append("A ficha não lista exceções nem tolerância a falhas.")
    return item


def _orquestracao(corpo: str) -> list[str]:
    itens = marcadores(corpo)
    if itens:
        return [limpar(i) for i in itens]
    texto = limpar(corpo)
    frases = re.split(r"(?<=\.)\s+(?=[A-ZÁÉÍÓÚ])", texto)
    return [f.strip().rstrip(".") + "." for f in frases if f.strip(". ")]


# ------------------------------------------------------------------ catálogo técnico (AC-xx)


def modelos_tecnicos(fontes: Fontes) -> list[dict[str, Any]]:
    corpo = secoes(fontes.texto(CATALOGO)).get("Matriz de interfaces", "")
    out = []
    for row in tabela(corpo):
        if len(row) < 7:  # noqa: PLR2004
            continue
        link = _MD_LINK.search(row[0])
        codigo = link.group(1) if link else limpar(row[0])
        if not codigo.startswith("AC-"):
            continue
        rel = link.group(2) if link else None
        stem = rel.rsplit("/", 1)[-1].removesuffix(".bpmn") if rel else None
        svg = f"{FLUXO_STATIC}/{stem}.svg" if stem else None
        bpmn_static = f"{FLUXO_STATIC}/{stem}.bpmn" if stem else None
        anat = bpmn(fontes.texto(bpmn_static)) if bpmn_static else {}
        out.append({
            "id": codigo, "nivel": int(row[1]) if row[1].isdigit() else None,
            "nome": limpar(row[2]), "gatilho": limpar(row[3]),
            "entradas": [limpar(x) for x in row[4].split(";")],
            "saidas": [limpar(x) for x in row[5].split(";")], "executor": limpar(row[6]),
            "bpmn": f"{PROC_DIR}/{rel}" if rel else None,
            "svg_url": f"{FLUXO_URL}/{stem}.svg" if svg and fontes.existe(svg) else None,
            "bpmn_url": f"{FLUXO_URL}/{stem}.bpmn"
            if bpmn_static and fontes.existe(bpmn_static) else None,
            "anatomia": anat,
            "regras": sorted(set(_DMN.findall(fontes.texto(bpmn_static or "")))),
        })  # fmt: skip
    return out


def regras_geradas(fontes: Fontes) -> list[dict[str, Any]]:
    texto = fontes.texto(CATALOGO)
    corpo = secoes(texto).get("Matriz de interfaces", "")
    detalhes = secoes(texto, 3)
    out = []
    for row in tabela(corpo):
        link = _MD_LINK.search(row[0]) if row else None
        if not link or not link.group(1).startswith("DMN-"):
            continue
        codigo = link.group(1)
        det = next((v for k, v in detalhes.items() if k.startswith(codigo + " ")), "")
        fonte = re.search(r"Fonte:\s*`([^`]+)`", det)
        hit = re.search(r"Política:\s*\*\*(\w+)\*\*", det)
        usada = re.search(r"Usada por (AC-[\d.]*\d)", det)
        stem = link.group(2).rsplit("/", 1)[-1].removesuffix(".dmn")
        out.append({
            "id": codigo, "tipo": "gerada", "nome": limpar(row[2]),
            "pergunta": limpar(row[2]), "status": "em_producao",
            "hit_policy": HIT.get(
                hit.group(1) if hit else "", hit.group(1) if hit else ""),
            "entradas": [limpar(x) for x in row[4].split(";")],
            "saidas": [limpar(x) for x in row[5].split(";")],
            "linhas": len([r for r in tabela(det) if r and r[0].isdigit()]),
            "codigo": caminhos(f"`{fonte.group(1).split()[0]}`") if fonte else [],
            "processos": [], "fonte": CATALOGO, "usada_por": usada.group(1) if usada else None,
            "dmn_url": f"{FLUXO_URL}/{stem}.dmn"
            if fontes.existe(f"{FLUXO_STATIC}/{stem}.dmn") else None,
            "texto": limpar(row[3]) + " " + limpar(row[5]),
        })  # fmt: skip
    return out


# ------------------------------------------------------------------ regras L2 e comerciais


def regras_negocio(fontes: Fontes) -> list[dict[str, Any]]:
    out = []
    for path in sorted(p for p in fontes.textos if p.startswith(f"{PROC_DIR}/L2/")):
        texto = fontes.texto(path)
        titulo = texto.splitlines()[0].lstrip("# ").strip()
        codigo, _, nome = titulo.partition(" · ")
        status = _STATUS.search(texto)
        hit = re.search(r"\*\*Hit policy:\*\*\s*(.*?)(?:\s·|\n\n)", texto, re.S)
        ent = re.search(r"\*\*Entradas?(?: \(proposta\))?:\*\*\s*(.*?)\*\*Saídas?:\*\*\s*(.*?)\n\n",
                        texto, re.S)  # fmt: skip
        linhas = [r for r in tabela(texto) if r and r[0].rstrip("b").isdigit()]
        rastro = secoes(texto).get("Rastreabilidade", "")
        out.append({
            "id": codigo.strip(), "tipo": "negocio", "nome": limpar(nome),
            "pergunta": limpar(nome), "status": status.group(1) if status else "",
            "hit_policy": limpar(hit.group(1)).split(". ")[0].rstrip(".") if hit else "",
            "entradas": [limpar(x) for x in ent.group(1).split(" · ")] if ent else [],
            "saidas": [limpar(ent.group(2))] if ent else [],
            "linhas": len(linhas),
            "tabela": [[limpar(c) for c in r] for r in linhas],
            "codigo": [p for p in caminhos(rastro) if not p.startswith("tests/")],
            "testes": [p for p in caminhos(rastro) if p.startswith("tests/")],
            "processos": re.findall(r"\bP-\d{2}\b", titulo),
            "fonte": path, "dmn_url": None,
            "pendencias": [limpar(i) for i in marcadores(rastro) if any(m in i for m in FUTURO)],
            "texto": limpar(texto),
        })  # fmt: skip
    return out


def regras_comerciais(fontes: Fontes) -> list[dict[str, Any]]:
    """`DMN-C01..C08`: existem no `Regra` do motor; o texto vem da ficha P-10B (L1)."""
    codigo_py = fontes.texto(REGRAS_C)
    enum = re.findall(r'^\s+(C0\d) = "dmn_c0\d"', codigo_py, re.M)
    ficha = fontes.texto(fichas_l1(fontes).get("P-10B", ""))
    descr = {
        m.group(1): limpar(m.group(2))
        for m in re.finditer(
            r"^- \*\*(C0\d)(?: e C0\d)?:\*\*\s*(.*?)(?=^- \*\*|^\S|\Z)", ficha, re.M | re.S
        )
    }
    for m in re.finditer(
        r"^- \*\*(C0\d) e (C0\d):\*\*\s*(.*?)(?=^- \*\*|^\S|\Z)", ficha, re.M | re.S
    ):
        descr[m.group(1)] = descr[m.group(2)] = limpar(m.group(3))
    ordem = re.search(r"nesta ordem:\s*(.*?)\.\n", ficha, re.S)
    sequencia = [f"DMN-{c}" for c in re.findall(r"C0\d", ordem.group(1))] if ordem else []
    out = []
    for c in enum:
        lacunas = [] if descr.get(c) else ["Sem descrição na ficha P-10B."]
        lacunas.append("Sem tabela L2 dedicada em docs/processos/L2/ (regra só no código).")
        out.append({
            "id": f"DMN-{c}", "tipo": "comercial", "nome": _curto(descr.get(c, "")),
            "pergunta": descr.get(c, ""), "status": "em_producao", "hit_policy": "FIRST",
            "entradas": ["mensagem do interessado (texto dobrado, D126)"],
            "saidas": ["tema + regra que responde (Regra/Tema)"], "linhas": None,
            "codigo": [REGRAS_C], "testes": [p for p in caminhos(ficha)
                                             if "test_regras_dmn" in p or "comercial/casos" in p],
            "processos": ["P-10B"], "fonte": REGRAS_C,
            "ordem": sequencia.index(f"DMN-{c}") + 1 if f"DMN-{c}" in sequencia else None,
            "dmn_url": None, "lacunas": lacunas, "texto": descr.get(c, ""),
        })  # fmt: skip
    return out


def _curto(texto: str, limite: int = 80) -> str:
    """Primeira oração, cortada numa palavra inteira (com reticências se encurtou)."""
    primeira = re.split(r";|\. ", texto)[0].rstrip(".")
    if len(primeira) <= limite:
        return primeira
    return primeira[:limite].rsplit(" ", 1)[0] + "…"


def eventos_comerciais(fontes: Fontes) -> list[str]:
    return re.findall(r'^\s+[A-Z_]+ = "((?:COMERCIAL|KIT_FISICO)_[A-Z_]+)"', fontes.texto(MOTOR_C),
                      re.M)  # fmt: skip


def riscos(regra: dict[str, Any]) -> list[str]:
    texto = " ".join([regra.get("texto", ""), regra.get("pergunta", "")]).lower()
    return [k for k, termos in RISCOS.items() if any(t.lower() in texto for t in termos)]


# ------------------------------------------------------------------ infraestrutura e decisões


def decisoes(fontes: Fontes) -> dict[str, str]:
    return {
        m.group(1): limpar(m.group(2))
        for m in re.finditer(r"^## (D\d{3}) · (.+)$", fontes.texto(DECISIONS), re.M)
    }


def servicos_compose(fontes: Fontes) -> list[str]:
    texto = fontes.texto(COMPOSE)
    bloco = re.search(r"^services:\n(.*?)(?=^\S)", texto, re.M | re.S)
    return re.findall(r"^  ([a-z][\w-]*):\s*$", bloco.group(1), re.M) if bloco else []


def rede_externa(fontes: Fontes) -> str | None:
    m = re.search(r"external: true\n\s+name: ([\w-]+)", fontes.texto(COMPOSE))
    return m.group(1) if m else None


def migracoes(fontes: Fontes) -> dict[str, Any]:
    nomes = sorted(
        p.rsplit("/", 1)[-1] for p in fontes.arquivos
        if p.startswith(f"{MIGRACOES}/") and p.endswith(".py") and "__" not in p
    )  # fmt: skip
    nums = [m.group(1) for n in nomes if (m := re.search(r"_(\d{4})_", n))]
    force = [n for n in nomes if "FORCE ROW LEVEL SECURITY" in fontes.texto(f"{MIGRACOES}/{n}")]
    return {
        "head": nums[-1] if nums else None, "total": len(nomes),
        "ultimas": nomes[-5:], "com_force_rls": len(force),
    }  # fmt: skip


def catalogo_comercial(fontes: Fontes) -> dict[str, Any]:
    """Maturidade e pendências humanas declaradas no catálogo comercial (YAML lido como texto)."""
    texto = fontes.texto(CATALOGO_C)
    em_hab = re.findall(r"- chave: (\w+)\n\s+maturidade: em_habilitacao", texto)
    if re.search(r"kit_fisico_politica:\n\s+maturidade: em_habilitacao", texto):
        em_hab.insert(0, "kit_fisico_politica")
    pend = [
        limpar(m) for m in re.findall(r"# PENDÊNCIA HUMANA: (.*?)(?=\n\s+[a-z_]+:)", texto, re.S)
    ]
    pend = [re.sub(r"\s*#\s*", " ", p).strip() for p in pend]
    versao = re.search(r'^versao: "([^"]+)"', texto, re.M)
    return {
        "versao": versao.group(1) if versao else None,
        "em_habilitacao": list(dict.fromkeys(em_hab)),
        "pendencias_humanas": pend,
        "planos_tabela_vazia": bool(re.search(r"^\s+planos_tabela: \[\]", texto, re.M)),
        "valor_entrada_definido": bool(re.search(r"^\s+valor_entrada_mensal:", texto, re.M)),
    }


def impressao_digital(fontes: Fontes) -> str:
    h = hashlib.sha256()
    for path in sorted(fontes.textos):
        h.update(path.encode() + b"\0" + fontes.textos[path].encode() + b"\0")
    return h.hexdigest()[:16]


# ------------------------------------------------------------------ montagem


def sincronismo(proc: dict[str, Any], acs: dict[str, dict[str, Any]], fontes: Fontes) -> list[str]:
    out = ["em_markdown"] if proc["fonte"] != L0 else []
    if any(fontes.existe(p) for p in proc["codigo"]):
        out.append("em_codigo")
    if any(acs.get(m, {}).get("bpmn_url") for m in proc["modelos"]):
        out.append("diagrama_fluxo")
    if proc["status"] in {"backlog", "congelado"}:
        out.append("sem_codigo")
    if any("Externo" in a or "Meta" in a for a in proc["atores"]):
        out.append("dependencia_externa")
    if any(p.startswith("[Alvo") for p in proc["pendencias"]):
        out.append("em_implantacao")
    return out


def montar(fontes: Fontes, roteiro: Mapping[str, Any]) -> dict[str, Any]:
    acs_lista = modelos_tecnicos(fontes)
    ac_ids = _ac_universo(fontes, acs_lista)
    acs = {a["id"]: a for a in acs_lista}
    fichas = fichas_l1(fontes)
    processos = [processo(fontes, m, fichas.get(m["id"]), ac_ids) for m in tabela_mestre(fontes)]
    for p in processos:
        p["sincronismo"] = sincronismo(p, acs, fontes)
        p["fluxo_links"] = [
            {"id": m, "svg": acs[m]["svg_url"], "bpmn": acs[m]["bpmn_url"]}
            for m in p["modelos"] if m in acs and acs[m]["svg_url"]
        ]  # fmt: skip
        if not p["fluxo_links"]:
            p["lacunas"].append("Sem diagrama .bpmn em /fluxo: mini-diagrama derivado da ficha L1.")
    regras = [*regras_negocio(fontes), *regras_comerciais(fontes), *regras_geradas(fontes)]
    for r in regras:
        r["riscos"] = riscos(r)
        r["processos"] = sorted(set(r["processos"]) | {
            p["id"] for p in processos
            if r["id"] in p["regras"] or (r.get("usada_por") and r["usada_por"] in p["modelos"])
        })  # fmt: skip
        r.pop("texto", None)
    dec = decisoes(fontes)
    citadas = sorted(
        {d for p in processos for d in p["decisoes"]} | set(roteiro.get("decisoes_chave", [])),
        key=lambda d: int(d[1:]),
    )
    cat = catalogo_comercial(fontes)
    mig = migracoes(fontes)
    servicos = servicos_compose(fontes)
    dados: dict[str, Any] = {
        "formato": FORMATO,
        "impressao_digital": impressao_digital(fontes),
        "status_rotulo": STATUS_ROTULO,
        "sinc_rotulo": SINC_ROTULO,
        "risco_rotulo": RISCO_ROTULO,
        "processos": processos,
        "modelos_tecnicos": acs_lista,
        "ac_sem_modelo": [a for a in ac_ids if a not in acs],
        "regras": regras,
        "eventos_livro": eventos_comerciais(fontes),
        "decisoes": [{"id": d, "titulo": dec.get(d, "")} for d in citadas],
        "infra": {
            "servicos": [
                {"nome": s, "papel": roteiro.get("servicos", {}).get(s, "")} for s in servicos
            ],
            "rede_externa": rede_externa(fontes),
            "migracoes": mig,
        },
        "comercial": cat,
        "mining": _lacunas_mining(fontes),
        "maturidade": list(tabela(secoes(fontes.texto(PAINEL)).get("Escada de maturidade", ""))),
    }
    dados["dependencias"] = dependencias(fontes, processos)
    dados["contagens"] = _contagens(dados, fontes)
    dados["alertas"] = alertas(dados, fontes, roteiro)
    dados["cobertura"] = cobertura(dados, fontes)
    dados["roteiro"] = dict(roteiro)
    return dados


_P_ROTULO = re.compile(r"^(P-\d{2}B?)\b")


def dependencias(fontes: Fontes, processos: list[dict[str, Any]]) -> dict[str, Any]:
    """Arestas entre processos: o diagrama L0 e as referências `P-xx` nos fluxos das fichas
    individuais (fichas de grupo ficam só com o L0: o nó não diz qual membro dispara)."""
    codigos = {p["id"] for p in processos}
    arestas: dict[tuple[str, str], dict[str, str]] = {}
    l0 = mermaid(fontes.texto(L0))
    rotulo = {n["id"]: m.group(1) for n in l0["nos"] if (m := _P_ROTULO.match(n["rotulo"]))}
    for a, b, texto, estilo in l0["arestas"]:
        if a in rotulo and b in rotulo:
            arestas[(rotulo[a], rotulo[b])] = {"rotulo": texto, "estilo": estilo, "fonte": L0}
    for p in processos:
        if p["grupo"]:
            continue
        for no in p["fluxo"]["nos"]:
            m = _P_ROTULO.match(no["rotulo"])
            if m and m.group(1) in codigos and m.group(1) != p["id"]:
                arestas.setdefault(
                    (p["id"], m.group(1)), {"rotulo": "", "estilo": "cheia", "fonte": p["fonte"]}
                )
    fora = sorted(codigos - set(rotulo.values()))
    return {
        "arestas": [{"de": a, "para": b, **v} for (a, b), v in sorted(arestas.items())],
        "fora_do_l0": fora,
    }


def _ac_universo(fontes: Fontes, acs: list[dict[str, Any]]) -> list[str]:
    """Todos os AC-xx da árvore do catálogo (com e sem modelo), na ordem da árvore."""
    arvore = secoes(fontes.texto(CATALOGO)).get("Árvore", "")
    ids = list(dict.fromkeys(_AC.findall(arvore)))
    return ids or [a["id"] for a in acs]


def _lacunas_mining(fontes: Fontes) -> list[str]:
    corpo = secoes(fontes.texto(MINING)).get("(b) Lacunas (5 pontos)", "")
    return [limpar(m) for m in re.findall(r"^\d+\.\s+(.*?)(?=^\d+\.|\Z)", corpo, re.M | re.S)]


def _contagens(d: dict[str, Any], fontes: Fontes) -> dict[str, Any]:
    regras = d["regras"]
    return {
        "processos": len(d["processos"]),
        "processos_negocio": sum(p["dominio"] == "negocio" for p in d["processos"]),
        "processos_infra": sum(p["dominio"] == "infra" for p in d["processos"]),
        "dmn_negocio": sum(r["tipo"] == "negocio" for r in regras),
        "dmn_comercial": sum(r["tipo"] == "comercial" for r in regras),
        "dmn_geradas": sum(r["tipo"] == "gerada" for r in regras),
        "ac_total": len(d["modelos_tecnicos"]) + len(d["ac_sem_modelo"]),
        "ac_com_modelo": sum(1 for a in d["modelos_tecnicos"] if a["bpmn_url"]),
        "fluxo_svgs": sum(1 for p in fontes.arquivos
                          if p.startswith(f"{FLUXO_STATIC}/") and p.endswith(".svg")),
        "migracao_head": d["infra"]["migracoes"]["head"],
        "servicos": len(d["infra"]["servicos"]),
        "decisoes": len(d["decisoes"]),
    }  # fmt: skip


def cobertura(d: dict[str, Any], fontes: Fontes) -> list[dict[str, Any]]:
    """Matriz processo por código, Markdown, .bpmn e /fluxo (com o percentual geral)."""
    acs = {a["id"]: a for a in d["modelos_tecnicos"]}
    linhas = []
    for p in d["processos"]:
        linhas.append({
            "id": p["id"],
            "codigo": "em_codigo" in p["sincronismo"],
            "markdown": p["fonte"] != L0,
            "bpmn": any(acs.get(m, {}).get("bpmn") and fontes.existe(acs[m]["bpmn"])
                        for m in p["modelos"]),
            "fluxo": bool(p["fluxo_links"]),
        })  # fmt: skip
    return linhas


def alertas(d: dict[str, Any], fontes: Fontes, roteiro: Mapping[str, Any]) -> list[dict[str, str]]:
    """Lacunas reais, cada uma calculada das fontes (nenhuma escrita à mão)."""
    out: list[dict[str, str]] = []
    sem_diag = [p["id"] for p in d["processos"] if not p["fluxo_links"]]
    if sem_diag:
        out.append(_alerta("fluxo", "Processos sem diagrama .bpmn em /fluxo",
                           ", ".join(sem_diag),
                           "Modelar no gerador docs/processos/fonte/ (ciclo próprio, D128).",
                           "docs/processos/CATALOGO.md"))  # fmt: skip
    if d["ac_sem_modelo"]:
        out.append(_alerta("fluxo", "Blocos AC-xx do catálogo sem modelo nesta versão",
                           ", ".join(d["ac_sem_modelo"]), "Desenhar o .bpmn no gerador.",
                           CATALOGO))  # fmt: skip
    fora = d.get("dependencias", {}).get("fora_do_l0", [])
    if fora:
        out.append(
            _alerta(
                "fonte",
                "Processos fora do diagrama Mermaid do L0",
                ", ".join(fora),
                "Acrescentar o nó e as setas no L0-CADEIA-DE-VALOR-CEO.md.",
                L0,
            )
        )
    comerciais = [r["id"] for r in d["regras"] if r["tipo"] == "comercial"]
    if comerciais and not any(p.startswith(f"{PROC_DIR}/L2/DMN-C") for p in fontes.textos):
        out.append(_alerta("regras", "DMN-C01..C08 sem tabela L2 dedicada",
                           f"{len(comerciais)} regras só no código ({REGRAS_C}) e na ficha P-10B.",
                           "Criar tabelas L2 DMN-C0x ou registrar a escolha em DECISIONS.",
                           REGRAS_C))  # fmt: skip
    for r in d["regras"]:
        if r["status"] in {"backlog"}:
            out.append(
                _alerta(
                    "regras",
                    f"{r['id']} em backlog",
                    r["nome"],
                    "Limiares a definir quando sair do backlog.",
                    r["fonte"],
                )
            )
    return out + _alertas_de_implantacao(d, fontes, roteiro)


def _alertas_de_implantacao(
    d: dict[str, Any], fontes: Fontes, roteiro: Mapping[str, Any]
) -> list[dict[str, str]]:
    """Catálogo comercial em habilitação, pendências humanas, backlog das fichas e mining."""
    out: list[dict[str, str]] = []
    cat = d["comercial"]
    if cat["em_habilitacao"]:
        out.append(_alerta("implantacao", "Itens do catálogo comercial em habilitação",
                           ", ".join(cat["em_habilitacao"]),
                           "O assistente comercial diz que ainda não está ativo para todos.",
                           CATALOGO_C))  # fmt: skip
    for pend in cat["pendencias_humanas"]:
        out.append(
            _alerta(
                "externo",
                "Pendência humana no catálogo comercial",
                pend,
                "Decisão do CEO fora do repositório.",
                CATALOGO_C,
            )
        )
    for p in d["processos"]:
        for pend in p["pendencias"]:
            out.append(
                _alerta(
                    "backlog",
                    f"{p['id']} · item futuro na ficha",
                    pend,
                    "Marcado como futuro na ficha L1 (fora da trava do CI).",
                    p["fonte"],
                )
            )
    for i, lac in enumerate(d["mining"], start=1):
        out.append(
            _alerta(
                "mining",
                f"Process mining · lacuna {i}",
                lac,
                "Fechar com mudança de schema (ver seção (c)).",
                MINING,
            )
        )
    for item in roteiro.get("verificar_existencia", []):
        if not fontes.existe(item["caminho"]):
            out.append(
                _alerta(
                    "implantacao",
                    item["titulo"],
                    f"{item['caminho']} não existe.",
                    item["acao"],
                    item["fonte"],
                )
            )
    for item in roteiro.get("lacunas_do_pedido", []):
        out.append(_alerta("fonte", item["titulo"], item["detalhe"], item["acao"], "—"))
    return out


def _alerta(tipo: str, titulo: str, detalhe: str, acao: str, fonte: str) -> dict[str, str]:
    return {"tipo": tipo, "titulo": titulo, "detalhe": detalhe, "acao": acao, "fonte": fonte}


def fontes_necessarias(arquivos: Iterable[str]) -> list[str]:
    """Os arquivos que o gerador precisa ler (todos texto, todos do repositório)."""
    fixos = [L0, CATALOGO, PAINEL, MINING, REGRAS_C, MOTOR_C, CATALOGO_C, DECISIONS, COMPOSE]
    variaveis = [
        p for p in arquivos
        if (p.startswith((f"{PROC_DIR}/L1/", f"{PROC_DIR}/L2/")) and p.endswith(".md"))
        or (p.startswith(f"{FLUXO_STATIC}/") and p.endswith(".bpmn"))
        or (p.startswith(f"{MIGRACOES}/") and p.endswith(".py"))
    ]  # fmt: skip
    return sorted({*fixos, *variaveis})
