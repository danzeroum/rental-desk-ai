"""Coerência entre o código e os desenhos de processo (D098).

Mudou o motor, o desenho tem de mudar junto, e vice-versa. Cada teste diz o que fazer quando falha.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import re
from datetime import timedelta
from enum import StrEnum
from pathlib import Path

import pytest
from defusedxml.ElementTree import parse as ler_xml  # type: ignore[import-untyped]

from app import processos
from app.domain.escalation import EscalationStep, escalation_steps

RAIZ = Path(__file__).resolve().parents[2]
PROCESSOS = RAIZ / "docs" / "processos"
FONTE = PROCESSOS / "fonte"
FLUXO = RAIZ / "app" / "web" / "templates" / "public" / "fluxo.html"
DMN = "{https://www.omg.org/spec/DMN/20191111/MODEL/}"
BPMN = "{http://www.omg.org/spec/BPMN/20100524/MODEL}"
REGENERAR = (
    "rode `python -m app.processos` e regenere os desenhos (docs/processos/README.md, "
    "seção “Números e contrato com o código”)"
)


def _arquivo(codigo: str) -> Path:
    achados = [p for p in PROCESSOS.glob(f"*/{codigo}-*") if p.suffix in {".bpmn", ".dmn"}]
    assert len(achados) == 1, f"{codigo}: esperava um arquivo de modelo, achei {achados}"
    return achados[0]


# --- 1. Números: código → parametros.json → desenhos ---------------------------------------------


def test_parametros_json_bate_com_o_codigo() -> None:
    gravado = processos.ARQUIVO.read_text(encoding="utf-8")
    assert gravado == processos.texto(), f"parametros.json desatualizado: {REGENERAR}"


def test_desenhos_gerados_com_os_parametros_atuais() -> None:
    contrato = json.loads((PROCESSOS / "contrato.json").read_text(encoding="utf-8"))
    sha = hashlib.sha256(processos.ARQUIVO.read_bytes()).hexdigest()
    assert contrato["parametros_sha256"] == sha, f"desenhos com números antigos: {REGENERAR}"
    for relativo in contrato["processos"]:
        assert (PROCESSOS / relativo).is_file(), f"{relativo} listado no contrato e ausente"


# Número com unidade de tempo ou de contagem, duração ISO 8601, comparação FEEL ou ordinal.
NUMERO_ESCRITO = re.compile(
    r"\b\d+(?:[.,]\d+)?\s?(?:s|seg|segundos?|min|minutos?|h|horas?|dias?|mensagens|opções|"
    r"horários|vezes|tentativas|contatos|casas|imóveis|corretores|primeiras|mais próximas)\b"
    r"|\bP(?:T)?\d+[DHMS]\b|'(?:>=|<=|>|<)\s?\d+'|\b\d+ª"
    r"|\b(?:uma|duas|três|quatro|cinco|dez|quinze|sessenta)\s+(?:tentativas|vezes|opções|horários)\b"
)
PERMITIDOS_NAS_FONTES = {"R/P1D"}  # ciclo diário dos eventos de madrugada: calendário


FONTES = ["modelos.mjs", "arquitetura.mjs", "decisoes.mjs", "catalogo.mjs"]


@pytest.mark.parametrize("fonte", FONTES)
def test_modelos_sem_numero_digitado(fonte: str) -> None:
    achados = []
    for i, linha in enumerate((FONTE / fonte).read_text(encoding="utf-8").splitlines(), 1):
        if linha.lstrip().startswith("//"):
            continue
        limpa = re.sub(r"\$\{[^}]*\}", "", linha)
        for permitido in PERMITIDOS_NAS_FONTES:
            limpa = limpa.replace(permitido, "")
        achados += [f"{fonte}:{i}: {m.group(0)!r}" for m in NUMERO_ESCRITO.finditer(limpa)]
    assert not achados, (
        "número digitado no modelo; use n()/v()/ext()/iso()/feel() de fonte/parametros.mjs e, se "
        "for número novo, declare-o em app/processos.py:\n" + "\n".join(achados)
    )


# Página /fluxo: todo número com unidade tem de ser um parâmetro do código naquela grandeza.
NUMERO_NA_PAGINA = re.compile(
    r"\b(\d+)\s?(segundos?|minutos?|min|horas?|h|dias?|mensagens|opções|horários|vezes|tentativas)"
    r"(?![\w-])"
)
SEGUNDOS = {"segundo": 1, "minuto": 60, "min": 60, "hora": 3600, "h": 3600, "dia": 86400}
EXEMPLOS_NA_PAGINA = {
    "Panorama (5 min)": "tempo de leitura da trilha",
    "em 2 minutos": "tempo de leitura da seção",
    "Sábado, 23h": "hora do dia na história de exemplo",
    "volta 3 dias depois": "exemplo do simulador",
    "mandou 3 mensagens": "exemplo do quiz",
    "M24 8 h-6": "coordenada de ícone SVG",
}


def _grandezas() -> set[tuple[str, int]]:
    conhecidas: set[tuple[str, int]] = set()
    for p in processos.parametros().values():
        if p.segundos is not None:
            conhecidas.add(("tempo", p.segundos))
        else:
            conhecidas.add((p.unidade, p.valor))
    return conhecidas


def test_pagina_fluxo_so_usa_numeros_do_codigo() -> None:
    texto = FLUXO.read_text(encoding="utf-8")
    for exemplo in EXEMPLOS_NA_PAGINA:
        assert exemplo in texto, f"exceção sem uso, tire de EXEMPLOS_NA_PAGINA: {exemplo!r}"
        texto = texto.replace(exemplo, "")
    conhecidas = _grandezas()
    soltos = []
    for m in NUMERO_NA_PAGINA.finditer(texto):
        valor, unidade = int(m.group(1)), m.group(2)
        base = unidade.rstrip("s") if unidade not in {"s", "vezes"} else unidade
        chave = ("tempo", valor * SEGUNDOS[base]) if base in SEGUNDOS else (unidade, valor)
        if chave not in conhecidas:
            linha = texto.count("\n", 0, m.start()) + 1
            soltos.append(f"fluxo.html:{linha}: {m.group(0)!r}")
    assert not soltos, (
        "número na página /fluxo que não é parâmetro do código (mudou no código? atualize a "
        "página; é exemplo? ponha em EXEMPLOS_NA_PAGINA com o motivo):\n" + "\n".join(soltos)
    )


# --- 2. Estrutura: enums do motor ↔ regras DMN e nós BPMN ---------------------------------------


def _celulas(codigo: str) -> list[str]:
    raiz = ler_xml(_arquivo(codigo)).getroot()
    return [
        t.text or ""
        for tag in ("inputEntry", "outputEntry")
        for e in raiz.iter(f"{DMN}{tag}")
        for t in e.iter(f"{DMN}text")
    ]


def _ids(codigo: str) -> set[str]:
    raiz = ler_xml(_arquivo(codigo)).getroot()
    processo = raiz.find(f"{BPMN}process") is not None or raiz.find(f"{BPMN}collaboration")
    assert processo is not None, f"{codigo} não é BPMN"
    return {e.attrib["id"] for e in raiz.iter() if "id" in e.attrib}


def _existe(lugar: processos.Lugar) -> bool:
    if lugar.codigo.startswith("DMN-"):
        return any(lugar.ref in celula for celula in _celulas(lugar.codigo))
    return lugar.ref in _ids(lugar.codigo)


@pytest.mark.parametrize("enum", list(processos.CONTRATO), ids=lambda e: e.__name__)
def test_todo_valor_do_motor_aparece_no_desenho(enum: type[StrEnum]) -> None:
    mapa = processos.CONTRATO[enum]
    historicos = processos.HISTORICOS.get(enum, {})
    faltando = [v.value for v in enum if v.value not in mapa and v.value not in historicos]
    assert not faltando, (
        f"{enum.__name__} ganhou valor sem lugar no desenho: {faltando}. Desenhe o caminho (regra "
        "DMN ou nó BPMN) e ligue-o em app/processos.py:CONTRATO."
    )
    sobrando = [v for v in [*mapa, *historicos] if v not in {e.value for e in enum}]
    assert not sobrando, f"CONTRATO cita valor que o código não tem mais: {sobrando}"
    sumidos = [
        f"{valor} → {lugar.codigo}:{lugar.ref}"
        for valor, lugares in mapa.items()
        for lugar in lugares
        if not _existe(lugar)
    ]
    assert not sumidos, (
        "o desenho perdeu o lugar de um valor do código (regra ou nó apagado/renomeado); "
        "ajuste o desenho ou o CONTRATO:\n" + "\n".join(sumidos)
    )


@pytest.mark.parametrize("enum", list(processos.HISTORICOS), ids=lambda e: e.__name__)
def test_valor_historico_nao_e_produzido(enum: type[StrEnum]) -> None:
    for valor in processos.HISTORICOS[enum]:
        membro = enum(valor).name
        usos = [
            f"{p.relative_to(RAIZ)}"
            for p in (RAIZ / "app").rglob("*.py")
            if f"{enum.__name__}.{membro}" in p.read_text(encoding="utf-8")
        ]
        assert not usos, f"{enum.__name__}.{membro} é histórico e voltou a ser usado em {usos}"


def _saidas(codigo: str, coluna: str) -> list[str]:
    raiz = ler_xml(_arquivo(codigo)).getroot()
    tabela = next(raiz.iter(f"{DMN}decisionTable"))
    nomes = [o.attrib["name"] for o in tabela.findall(f"{DMN}output")]
    i = nomes.index(coluna)
    valores = []
    for regra in tabela.findall(f"{DMN}rule"):
        texto = regra.findall(f"{DMN}outputEntry")[i].findtext(f"{DMN}text") or ""
        valores.append(texto.strip().strip('"'))
    return valores


@pytest.mark.parametrize("tabela", list(processos.SAIDAS))
def test_toda_regra_da_tabela_tem_valor_no_codigo(tabela: str) -> None:
    coluna, livres = processos.SAIDAS[tabela]
    refs = {
        lugar.ref
        for mapa in processos.CONTRATO.values()
        for lugares in mapa.values()
        for lugar in lugares
        if lugar.codigo == tabela
    }
    orfas = [
        s for s in _saidas(tabela, coluna) if s not in livres and not any(r in s for r in refs)
    ]
    assert not orfas, (
        f"{tabela} tem regra que o código não conhece: {orfas}. Crie o valor no código ou tire a "
        "regra do desenho, e ligue os dois em app/processos.py:CONTRATO."
    )


# --- 3. A tabela DMN-02.5 decide igual ao código, nos limites ----------------------------------


def _feel(celula: str, valor: object) -> bool:
    celula = celula.strip()
    if celula == "-":
        return True
    if celula in {"true", "false"}:
        return valor is (celula == "true")
    m = re.fullmatch(r"(>=|<=|>|<)\s*(-?\d+)", celula)
    assert m, f"célula FEEL fora do que o teste sabe ler: {celula!r}"
    limite = int(m.group(2))
    assert isinstance(valor, int)
    return {
        ">=": valor >= limite,
        "<=": valor <= limite,
        ">": valor > limite,
        "<": valor < limite,
    }[m.group(1)]


def _avaliar_dmn(codigo: str, entradas: dict[str, object]) -> list[str]:
    raiz = ler_xml(_arquivo(codigo)).getroot()
    tabela = next(raiz.iter(f"{DMN}decisionTable"))
    assert tabela.attrib["hitPolicy"] == "RULE ORDER"
    nomes = [
        (i.find(f"{DMN}inputExpression/{DMN}text").text or "").strip()
        for i in tabela.findall(f"{DMN}input")
    ]
    saidas = []
    for regra in tabela.findall(f"{DMN}rule"):
        celulas = [e.findtext(f"{DMN}text") or "" for e in regra.findall(f"{DMN}inputEntry")]
        if all(_feel(c, entradas[n]) for n, c in zip(nomes, celulas, strict=True)):
            saidas.append((regra.find(f"{DMN}outputEntry/{DMN}text").text or "").strip('"'))
    return saidas


def _limites(nome: str) -> list[int]:
    valor = processos.parametros()[nome].valor
    return [0, valor - 1, valor, valor + 1]


def test_dmn_02_5_decide_igual_ao_codigo() -> None:
    texto_do_passo = {
        EscalationStep(valor): lugares[0].ref
        for valor, lugares in processos.CONTRATO[EscalationStep].items()
    }
    desde_inicio = sorted({*_limites("ALERT_AFTER"), *_limites("GUEST_AFTER")})
    casos = itertools.product(
        [False, True], _limites("ROTATE_AFTER"), desde_inicio, [False, True], [False, True]
    )
    divergencias = []
    for avisado, desde_aviso, inicio, gestor, hospede in casos:
        codigo = escalation_steps(
            notified=avisado,
            since_notice=timedelta(minutes=desde_aviso),
            since_start=timedelta(minutes=inicio),
            manager_alerted=gestor,
            guest_notified=hospede,
        )
        tabela = _avaliar_dmn(
            "DMN-02.5",
            {"avisado": avisado, "desde_aviso": desde_aviso, "desde_inicio": inicio,
             "gestor": gestor, "hospede": hospede},
        )  # fmt: skip
        if [texto_do_passo[p] for p in codigo] != tabela:
            divergencias.append(
                f"avisado={avisado} desde_aviso={desde_aviso} desde_inicio={inicio} "
                f"gestor={gestor} hospede={hospede}: código {codigo}, tabela {tabela}"
            )
    assert not divergencias, "DMN-02.5 e escalation_steps divergem:\n" + "\n".join(divergencias)


def test_avaliador_feel_le_as_celulas() -> None:
    assert _feel(">= 10", 10) and not _feel(">= 10", 9)
    assert _feel("-", 3) and _feel("true", True) and not _feel("false", True)
    with pytest.raises(AssertionError):
        _feel("[1..3]", 2)
