"""Atlas BPM do operador (D134): inventário fiel ao repositório, página compatível com a CSP.

- O JSON servido e o HTML offline estão em dia com as fontes (`make atlas`).
- Todo `P-xx`, `DMN-0x`, `DMN-C0x` e `AC-xx` exibido existe nos arquivos reais; todo link de
  `/fluxo` aponta para arquivo servido; todo caminho, decisão e evento do roteiro existe.
- Página: sem handler embutido, sem `style=`/`<style>`, sem script executável embutido, sem
  recurso externo; HTML offline sem rede. Higiene: nada de telefone, e-mail, CPF ou CNPJ.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from app.domain import atlas_bpm
from app.domain.atlas_bpm_roteiro import roteiro
from app.web import atlas
from scripts import gerar_atlas_bpm as gerador
from tests.unit.test_processos_bpm import _CNPJ, _CPF, _EMAIL, _PHONE

ROOT = Path(__file__).resolve().parents[2]
PROC = ROOT / "docs" / "processos"


@pytest.fixture(scope="module")
def dados() -> dict[str, Any]:
    return gerador.inventario()


@pytest.fixture(scope="module")
def pagina(dados: dict[str, Any]) -> str:
    return atlas.pagina(dados, pulso=None, versao_app="abc1234")


def test_inventario_e_html_offline_em_dia(dados: dict[str, Any]) -> None:
    servido = gerador.JSON_SAIDA.read_text(encoding="utf-8")
    assert servido == gerador.serializar(dados), "inventário desatualizado: rode make atlas"
    assert gerador.HTML_SAIDA.read_text(encoding="utf-8") == gerador.html_offline(dados), (
        "HTML offline desatualizado: rode make atlas"
    )
    assert gerador.main(["--verificar"]) == 0


def test_geracao_e_idempotente() -> None:
    assert gerador.serializar(gerador.inventario()) == gerador.serializar(gerador.inventario())


def test_todo_processo_existe_no_l0_e_tem_ficha(dados: dict[str, Any]) -> None:
    l0 = (PROC / "L0-CADEIA-DE-VALOR-CEO.md").read_text(encoding="utf-8")
    ids = [p["id"] for p in dados["processos"]]
    assert {"P-01", "P-02", "P-05", "P-10B", "P-20", "P-23"} <= set(ids)
    for p in dados["processos"]:
        assert f"| {p['id']} |" in l0, p["id"]
        assert (ROOT / p["fonte"]).is_file(), p["fonte"]
        assert p["status"] in atlas_bpm.STATUS_ROTULO, (p["id"], p["status"])
    assert dados["contagens"]["processos"] == len(ids)


def test_toda_regra_existe_na_fonte(dados: dict[str, Any]) -> None:
    regras_c = (ROOT / atlas_bpm.REGRAS_C).read_text(encoding="utf-8")
    catalogo = (ROOT / atlas_bpm.CATALOGO).read_text(encoding="utf-8")
    por_tipo: dict[str, set[str]] = {}
    for r in dados["regras"]:
        por_tipo.setdefault(r["tipo"], set()).add(r["id"])
        if r["tipo"] == "negocio":
            assert list(PROC.glob(f"L2/{r['id']}-*.md")), r["id"]
        elif r["tipo"] == "comercial":
            assert f'{r["id"][4:]} = "dmn_{r["id"][4:].lower()}"' in regras_c, r["id"]
        else:
            assert f"[{r['id']}]" in catalogo, r["id"]
        for f in r["codigo"]:
            assert (ROOT / f).exists(), (r["id"], f)
    assert por_tipo["negocio"] == {f"DMN-0{n}" for n in range(1, 9)}
    assert por_tipo["comercial"] == {f"DMN-C0{n}" for n in range(1, 9)}
    ids = {r["id"] for r in dados["regras"]}
    for p in dados["processos"]:
        assert set(p["regras"]) <= ids, (p["id"], set(p["regras"]) - ids)


def test_todo_ac_existe_no_catalogo_e_links_de_fluxo_servidos(
    dados: dict[str, Any], pagina: str
) -> None:
    catalogo = (ROOT / atlas_bpm.CATALOGO).read_text(encoding="utf-8")
    for a in dados["modelos_tecnicos"]:
        assert a["id"] in catalogo
        if a["bpmn"]:
            assert (ROOT / a["bpmn"]).is_file(), a["bpmn"]
    for ac in dados["ac_sem_modelo"]:
        assert f"{ac} ·" in catalogo
    acs = {a["id"] for a in dados["modelos_tecnicos"]} | set(dados["ac_sem_modelo"])
    for p in dados["processos"]:
        assert set(p["modelos"]) <= acs, (p["id"], set(p["modelos"]) - acs)
    links = set(re.findall(r'"(/static/fluxo/[^"?]+)"', pagina))
    assert links, "a página deveria ligar aos diagramas de /fluxo"
    for link in links:
        assert (ROOT / "app" / "web" / link.lstrip("/")).is_file(), f"link quebrado: {link}"


def test_codigo_e_testes_citados_existem(dados: dict[str, Any]) -> None:
    for p in dados["processos"]:
        for f in [*p["codigo"], *p["testes"], *p["documentos"]]:
            assert (ROOT / f).exists(), (p["id"], f)


def test_roteiro_so_cita_o_que_existe(dados: dict[str, Any]) -> None:
    ids = {p["id"] for p in dados["processos"]} | {r["id"] for r in dados["regras"]}
    ids |= {a["id"] for a in dados["modelos_tecnicos"]} | set(dados["ac_sem_modelo"])
    decisoes = (ROOT / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
    codigo = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "app").rglob("*.py"))
    r = roteiro()
    for d in r["decisoes_chave"]:
        assert f"## {d} · " in decisoes, d
    for nivel in r["niveis"]:
        for bloco in nivel["blocos"]:
            for ref in bloco["refs"]:
                assert ref in ids or f"## {ref} · " in decisoes, ref
            for f in bloco["fontes"]:
                assert (ROOT / f).exists(), f
    for cen in r["cenarios"]:
        assert set(cen["processos"]) <= ids
        for passo in cen["passos"]:
            assert not passo["regra"] or passo["regra"] in ids, passo["regra"]
            for f in passo["arquivos"]:
                assert (ROOT / f).exists(), f
            if passo["evento_codigo"]:
                assert f'"{passo["evento_codigo"]}"' in codigo, passo["evento_codigo"]
    for item in [*r["glossario"], *r["as_is_to_be"], *r["evolucao"]]:
        assert (ROOT / item["fonte"]).exists(), item["fonte"]
    assert set(r["servicos"]) == {s["nome"] for s in dados["infra"]["servicos"]}
    assert len([n for n in r["niveis"] for _ in n["blocos"]]) == 15
    assert len(r["cenarios"]) == 5


def test_migracao_head_e_contagens(dados: dict[str, Any]) -> None:
    head = sorted((ROOT / "migrations" / "versions").glob("*_0*.py"))[-1].name
    assert dados["contagens"]["migracao_head"] in head
    assert dados["contagens"]["dmn_comercial"] == 8


def test_alertas_honestos(dados: dict[str, Any]) -> None:
    """Cada alerta cita uma fonte; lacunas reais conhecidas aparecem."""
    titulos = " ".join(a["titulo"] for a in dados["alertas"])
    assert "DMN-C01..C08 sem tabela L2 dedicada" in titulos
    assert "sem diagrama .bpmn" in titulos
    for a in dados["alertas"]:
        assert a["fonte"] == "—" or (ROOT / a["fonte"]).exists(), a


def test_pagina_respeita_a_csp(pagina: str) -> None:
    assert "<style" not in pagina and " style=" not in pagina
    assert not re.search(r"\son[a-z]+\s*=", pagina), "handler embutido"
    for tag in re.findall(r"<script\b[^>]*>", pagina):
        assert "src=" in tag, tag  # dados vão em data-json, nunca num <script> sem src
    assert not re.search(r'(?:src|href)="(?:https?:)?//', pagina), "recurso externo"
    assert "@import" not in (ROOT / "app/web/static/atlas-bpm.css").read_text(encoding="utf-8")
    js = (ROOT / "app/web/static/atlas-bpm.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "eval(" not in js and "http" not in js.replace("https", "")


def test_html_offline_autocontido(dados: dict[str, Any]) -> None:
    html = gerador.html_offline(dados)
    assert '<link rel="stylesheet"' not in html and "<script src=" not in html
    assert 'src="/static/marca' not in html and "data:image/svg+xml;base64," in html
    assert not re.search(r'(?:src|href)="https?://', html)
    bloco = re.search(r"id=\"atlas-inventario\" hidden data-json='([^']*)'", html)
    assert bloco is not None and json.loads(html_lib.unescape(bloco.group(1)))


def test_sem_dado_pessoal(dados: dict[str, Any], pagina: str) -> None:
    texto = json.dumps(dados, ensure_ascii=False) + pagina
    for padrao in (_CNPJ, _CPF, _EMAIL):
        assert not padrao.search(texto), padrao.search(texto)
    assert not _PHONE.search(re.sub(r"<[^>]+>", " ", texto.replace("base64,", ""))), _PHONE.search(
        texto
    )


def test_markdown_lista_todos(dados: dict[str, Any]) -> None:
    md = atlas.markdown(dados)
    for p in dados["processos"]:
        assert f"| {p['id']} |" in md
    for r in dados["regras"]:
        assert f"| {r['id']} |" in md


def test_parsers_puros() -> None:
    fluxo = atlas_bpm.mermaid(
        '```mermaid\nflowchart LR\n  subgraph A["Pessoa"]\n'
        '    X(("Início")) --> G{"[Regra DMN]<br/>Ok?"}\n'
        '  end\n  G -->|"sim"| F(("Fim"))\n```'
    )
    papeis = {n["rotulo"]: n.get("papel") for n in fluxo["nos"]}
    assert papeis["Início"] == "inicio" and papeis["Fim"] == "fim"
    assert next(n for n in fluxo["nos"] if n["tipo"] == "gateway")["categoria"] == "Regra DMN"
    assert ["G", "F", "sim", "cheia"] in fluxo["arestas"]
    assert atlas_bpm.expandir("DMN-C01 a DMN-C03, DMN-03") == [
        "DMN-C01",
        "DMN-C02",
        "DMN-C03",
        "DMN-03",
    ]
    assert atlas_bpm.expandir("AC-02, AC-02.1 a AC-02.2", ["AC-02", "AC-02.1", "AC-02.2"]) == [
        "AC-02", "AC-02.1", "AC-02.2",
    ]  # fmt: skip
    anat = atlas_bpm.bpmn(
        '<bpmn:startEvent id="s" name="Começa"/><bpmn:boundaryEvent id="b" name="Prazo">'
        '<bpmn:timerEventDefinition/></bpmn:boundaryEvent><bpmn:lane id="l" name="Worker"/>'
    )
    assert (
        anat["inicio"] == ["Começa"] and anat["timers"] == ["Prazo"] and anat["raias"] == ["Worker"]
    )
