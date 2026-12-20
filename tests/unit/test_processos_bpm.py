"""A documentação de processos (`docs/processos/`) não pode apodrecer.

- Todo `.bpmn` e `.dmn` é XML BPMN 2.0 / DMN 1.3 bem-formado, sem referência quebrada, e a cópia
  servida pela página `/fluxo` (`app/web/static/fluxo/`) é idêntica ao original.
- Todo processo da cadeia de valor (L0) tem a sua ficha L1, e toda regra DMN-01..DMN-06, a sua
  tabela L2.
- Trava doc ↔ código: todo caminho citado na seção "Rastreabilidade" de uma ficha L1/L2 (fora das
  linhas marcadas como alvo futuro) existe no repositório. Renomeou ou apagou um arquivo citado?
  Atualize a ficha no mesmo commit.
- Higiene: nada de telefone, CNPJ, CPF, e-mail ou domínio real nas fichas.

Só biblioteca padrão (`xml.etree`, `pathlib`, `re`): nenhuma dependência nova (D128).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PROCESSOS = ROOT / "docs" / "processos"
STATIC_FLUXO = ROOT / "app" / "web" / "static" / "fluxo"
L0 = PROCESSOS / "L0-CADEIA-DE-VALOR-CEO.md"
L1 = PROCESSOS / "L1"
L2 = PROCESSOS / "L2"

BPMN_NS = "http://www.omg.org/spec/BPMN/20100524/MODEL"
DMN_NS = "https://www.omg.org/spec/DMN/20191111/MODEL/"
HIT_POLICIES = frozenset(
    {"UNIQUE", "FIRST", "PRIORITY", "ANY", "COLLECT", "RULE ORDER", "OUTPUT ORDER"}
)
DMN_CODES = tuple(f"DMN-0{n}" for n in range(1, 7))
STATUSES = frozenset({"em_producao", "planejado_ciclo_2", "backlog", "congelado", "operacao_ceo"})
FUTURE_MARKERS = ("[Alvo Ciclo 2]", "[Backlog]", "[Alvo futuro]", "[Congelado]")

BPMN_FILES = sorted(PROCESSOS.rglob("*.bpmn"))
DMN_FILES = sorted(PROCESSOS.rglob("*.dmn"))
L1_FILES = sorted(L1.glob("*.md"))
L2_FILES = sorted(L2.glob("*.md"))
LAYER_FILES = [
    L0,
    PROCESSOS / "ECOSSISTEMA-E-JORNADAS.md",
    PROCESSOS / "PAINEL-BPM-OPERACIONAL.md",
    PROCESSOS / "PROCESS-MINING-READINESS.md",
    *L1_FILES,
    *L2_FILES,
]

_TICKED = re.compile(r"`([^`\n]+)`")
_REPO_PATH = re.compile(
    r"^(?:app|tests|scripts|docs|deploy|migrations|marketing|\.github)/[\w./-]*[\w/]$"
)
_P_CODE = re.compile(r"\bP-(\d{2})\b")


def _rel(path: Path) -> str:
    return str(path.relative_to(ROOT))


def _ids(root: ET.Element) -> set[str]:
    return {el.attrib["id"] for el in root.iter() if "id" in el.attrib}


def _parse(path: Path) -> ET.Element:
    """Arquivos do próprio repositório, revisados em PR: não é entrada de terceiros."""
    return ET.parse(path).getroot()  # noqa: S314


def _tag(ns: str, name: str) -> str:
    return f"{{{ns}}}{name}"


# ---------------------------------------------------------------- modelos BPMN e DMN


def test_ha_modelos_para_validar() -> None:
    assert BPMN_FILES, "nenhum .bpmn em docs/processos"
    assert DMN_FILES, "nenhum .dmn em docs/processos"


@pytest.mark.parametrize("path", BPMN_FILES, ids=_rel)
def test_bpmn_bem_formado_e_sem_referencia_quebrada(path: Path) -> None:
    root = _parse(path)
    assert root.tag == _tag(BPMN_NS, "definitions"), "namespace BPMN 2.0 ausente"
    processes = root.findall(_tag(BPMN_NS, "process"))
    assert processes, "sem bpmn:process"
    ids = _ids(root)
    for process in processes:
        pid = process.attrib.get("id", "?")
        assert process.find(f".//{_tag(BPMN_NS, 'startEvent')}") is not None, f"{pid}: sem início"
        assert process.find(f".//{_tag(BPMN_NS, 'endEvent')}") is not None, f"{pid}: sem fim"
        local = _ids(process)
        for flow in process.iter(_tag(BPMN_NS, "sequenceFlow")):
            for end in ("sourceRef", "targetRef"):
                assert flow.attrib.get(end) in local, f"{pid}: {flow.attrib['id']}.{end} quebrado"
    for flow in root.iter(_tag(BPMN_NS, "messageFlow")):
        for end in ("sourceRef", "targetRef"):
            assert flow.attrib.get(end) in ids, f"{flow.attrib['id']}.{end} quebrado"
    for participant in root.iter(_tag(BPMN_NS, "participant")):
        ref = participant.attrib.get("processRef")
        assert ref is None or ref in ids, f"pool {participant.attrib['id']} sem processo"


@pytest.mark.parametrize("path", DMN_FILES, ids=_rel)
def test_dmn_bem_formado_com_politica_valida(path: Path) -> None:
    root = _parse(path)
    assert root.tag == _tag(DMN_NS, "definitions"), "namespace DMN 1.3 ausente"
    tables = list(root.iter(_tag(DMN_NS, "decisionTable")))
    assert tables, "sem dmn:decisionTable"
    for table in tables:
        policy = table.attrib.get("hitPolicy", "UNIQUE")
        assert policy in HIT_POLICIES, f"hitPolicy inválida: {policy}"
        inputs = len(table.findall(_tag(DMN_NS, "input")))
        outputs = len(table.findall(_tag(DMN_NS, "output")))
        assert inputs and outputs, "tabela sem entrada ou sem saída"
        for rule in table.findall(_tag(DMN_NS, "rule")):
            assert len(rule.findall(_tag(DMN_NS, "inputEntry"))) == inputs, rule.attrib["id"]
            assert len(rule.findall(_tag(DMN_NS, "outputEntry"))) == outputs, rule.attrib["id"]


def test_codigo_dos_modelos_navegacao_fecha() -> None:
    """Toda caixa [+] (calledElement) e toda tarefa de regra (decisionRef) aponta para um modelo
    que existe em docs/processos (ou para um bloco do catálogo ainda sem desenho)."""
    codes = {p.name.split("-", 2)[0] + "-" + p.name.split("-", 2)[1] for p in BPMN_FILES}
    codes |= {p.name.split("-", 2)[0] + "-" + p.name.split("-", 2)[1] for p in DMN_FILES}
    catalog = (PROCESSOS / "CATALOGO.md").read_text(encoding="utf-8")
    for path in BPMN_FILES:
        text = path.read_text(encoding="utf-8")
        for called in re.findall(r'calledElement="([^"]+)"', text):
            assert called in codes or f"{called} ·" in catalog, f"{path.name}: {called}"
        for ref in re.findall(r'name="decisionRef" value="&quot;([^&]+)&quot;"', text):
            assert ref in codes, f"{path.name}: decisionRef {ref}"


@pytest.mark.parametrize(
    "copy", sorted([*STATIC_FLUXO.glob("*.bpmn"), *STATIC_FLUXO.glob("*.dmn")]), ids=_rel
)
def test_copia_da_pagina_fluxo_igual_ao_original(copy: Path) -> None:
    originals = list(PROCESSOS.rglob(copy.name))
    assert len(originals) == 1, f"{copy.name} sem original único em docs/processos"
    assert copy.read_bytes() == originals[0].read_bytes(), (
        f"{copy.name} difere do original: rode docs/processos/fonte/pagina.mjs"
    )


@pytest.mark.parametrize("path", DMN_FILES, ids=_rel)
def test_fonte_citada_no_dmn_existe(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    sources = re.findall(r'name="fonte" value="&quot;([^&]+)&quot;"', text)
    assert sources, "tabela sem a propriedade fonte"
    for source in sources:
        for token in re.findall(r"app/[\w/.]+\.py", source):
            assert (ROOT / token).is_file(), f"fonte inexistente: {token}"


# ---------------------------------------------------------------- camadas L0, L1 e L2


def _l0_codes() -> set[str]:
    return {f"P-{n}" for n in _P_CODE.findall(L0.read_text(encoding="utf-8"))}


def _l1_covered() -> set[str]:
    """`P-01-…md` cobre P-01; `P-10-a-P-13-…md` cobre P-10 a P-13."""
    covered: set[str] = set()
    for path in L1_FILES:
        match = re.match(r"P-(\d{2})(?:-a-P-(\d{2}))?-", path.name)
        assert match, f"nome de ficha fora do padrão: {path.name}"
        first, last = int(match.group(1)), int(match.group(2) or match.group(1))
        covered |= {f"P-{n:02d}" for n in range(first, last + 1)}
    return covered


def test_todo_processo_da_cadeia_tem_ficha_l1() -> None:
    codes = _l0_codes()
    assert {"P-01", "P-08", "P-10", "P-23"} <= codes, "L0 sem a taxonomia P-01..P-23"
    missing = sorted(codes - _l1_covered())
    assert not missing, f"processos sem ficha L1: {missing}"


def test_toda_regra_dmn_tem_tabela_l2() -> None:
    present = {p.name[:6] for p in L2_FILES}
    assert set(DMN_CODES) <= present, f"faltam tabelas L2: {sorted(set(DMN_CODES) - present)}"


@pytest.mark.parametrize("path", [*L1_FILES, *L2_FILES], ids=_rel)
def test_ficha_declara_status_valido(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    found = set(re.findall(r"\*\*Status real:\*\*\s*`([a-z_0-9]+)`", text))
    assert found, "ficha sem **Status real:** `<status>`"
    assert found <= STATUSES, f"status desconhecido: {found - STATUSES}"


def _traceability(text: str) -> list[tuple[int, str]]:
    """Linhas da seção de rastreabilidade (até o próximo título de mesmo nível ou maior)."""
    lines = text.splitlines()
    out: list[tuple[int, str]] = []
    inside = False
    for number, line in enumerate(lines, start=1):
        if line.startswith("#"):
            inside = "rastreabilidade" in line.lower()
            continue
        if inside:
            out.append((number, line))
    return out


@pytest.mark.parametrize("path", [*L1_FILES, *L2_FILES], ids=_rel)
def test_rastreabilidade_aponta_para_arquivo_real(path: Path) -> None:
    section = _traceability(path.read_text(encoding="utf-8"))
    assert section, "ficha sem seção de Rastreabilidade"
    cited = 0
    for number, line in section:
        if any(marker in line for marker in FUTURE_MARKERS):
            continue
        for token in _TICKED.findall(line):
            candidate = token.split()[0].split(":")[0].split("::")[0]
            if not _REPO_PATH.match(candidate):
                continue
            cited += 1
            assert (ROOT / candidate).exists(), f"linha {number}: {candidate} não existe"
    status = re.search(r"\*\*Status real:\*\*\s*`([a-z_0-9]+)`", path.read_text(encoding="utf-8"))
    if status and status.group(1) in {"em_producao", "operacao_ceo"}:
        assert cited, "processo em produção sem nenhum caminho real na rastreabilidade"


# ---------------------------------------------------------------- higiene

_PHONE = re.compile(r"(?<![\w-])(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}(?![\w-])")
_CNPJ = re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b")
_CPF = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
_DOMAIN = re.compile(r"\b(?:[a-z0-9-]+\.)+(?:com|br|net|org|io)(?:\.br)?\b", re.IGNORECASE)
ALLOWED_DOMAINS = ("example.com", "omg.org")


@pytest.mark.parametrize("path", LAYER_FILES, ids=_rel)
def test_fichas_sem_dado_real(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert not _PHONE.search(text), f"telefone: {_PHONE.search(text)}"
    assert not _CNPJ.search(text), "CNPJ"
    assert not _CPF.search(text), "CPF"
    assert not _EMAIL.search(text), "e-mail"
    for match in _DOMAIN.finditer(text):
        assert match.group(0).lower().endswith(ALLOWED_DOMAINS), f"domínio: {match.group(0)}"
