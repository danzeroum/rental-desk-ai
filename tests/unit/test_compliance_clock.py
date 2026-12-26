"""Testes do relogio de conformidade (Alerta 4): scripts/compliance_clock.py."""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import tempfile
from datetime import date, timedelta

from scripts.compliance_clock import (
    corpo_issue,
    escanear_triagem,
    extrair_datas_json,
    linha_resumo,
    montar_resultado,
    titulo_issue,
)


def _hoje() -> date:
    """Dia civil de referencia dos testes."""
    return date.today()  # noqa: DTZ011


def _mk_repo(tmp_path: pathlib.Path) -> pathlib.Path:
    """Arvore minima: bundle expira em 3 dias; triagem longe do vencimento."""
    hoje = _hoje()
    docs = tmp_path / "docs" / "pse"
    docs.mkdir(parents=True)
    bundle = {
        "evidence_bundle": {
            "producer": {"authorization": {"expires": (hoje + timedelta(days=3)).isoformat()}}
        }
    }
    (docs / "evidence-bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
    (docs / "triagem.yaml").write_text(
        "- check: S-08\n   prazo_revisao: '2029-03-12'\n", encoding="utf-8"
    )
    return tmp_path


def _sem_float(objeto: object) -> None:
    if isinstance(objeto, float):
        raise AssertionError("float encontrado")
    if isinstance(objeto, dict):
        for valor in objeto.values():
            _sem_float(valor)
    if isinstance(objeto, list):
        for valor in objeto:
            _sem_float(valor)


def test_extrair_datas_encontra_expires_e_ignora_outros_valores() -> None:
    dados = {
        "evidence_bundle": {
            "producer": {"authorization": {"expires": "2026-12-31", "scope": ["p"]}}
        }
    }
    achados = extrair_datas_json(dados, "docs/pse/evidence-bundle.json")
    alvo = "docs/pse/evidence-bundle.json/evidence_bundle/producer/authorization/expires"
    assert ((alvo, "2026-12-31")) in achados
    assert not any(c.endswith("/scope") for c, _ in achados)


def test_escanear_triagem_extrai_prazo_por_check() -> None:
    texto = "- check: S-08\n   prazo_revisao: '2027-03-12'\n"
    assert ("S-08/prazo_revisao", "2027-03-12") in escanear_triagem(texto)


def test_escanear_triagem_usa_item_como_contexto() -> None:
    texto = "- item: audit_log\n   revisar_ate: '2027-06-12'\n"
    assert ("audit_log/revisar_ate", "2027-06-12") in escanear_triagem(texto)


def test_montar_resultado_ordena_por_urgencia() -> None:
    hoje = _hoje()
    itens = [
        {
            "origem": "b",
            "campo": "c1",
            "data": (hoje + timedelta(days=30)).isoformat(),
            "dias_restantes": 30,
            "alerta": False,
        },
        {
            "origem": "a",
            "campo": "c2",
            "data": (hoje - timedelta(days=2)).isoformat(),
            "dias_restantes": -2,
            "alerta": True,
        },
        {
            "origem": "c",
            "campo": "c3",
            "data": (hoje + timedelta(days=3)).isoformat(),
            "dias_restantes": 3,
            "alerta": True,
        },
    ]
    res = montar_resultado(hoje, itens)
    assert res["itens"] == 3
    assert res["criticos"] == 2
    assert res["resultado"][0]["dias_restantes"] == -2
    assert res["resultado"][2]["dias_restantes"] == 30
    _sem_float(res)


def test_linha_resumo_dos_estados_conclusao() -> None:
    hoje = _hoje()
    res_ok = montar_resultado(hoje, [])
    assert "nada vencendo" in linha_resumo(res_ok)
    res_ruim = montar_resultado(
        hoje,
        [
            {
                "origem": "o",
                "campo": "c",
                "data": hoje.isoformat(),
                "dias_restantes": 0,
                "alerta": True,
            }
        ],
    )
    assert "ha 1 item(ns)" in linha_resumo(res_ruim)


def test_titulo_deterministico_por_semana_iso() -> None:
    origem = "docs/pse/evidence-bundle.json"
    campo = "docs/pse/evidence-bundle.json/evidence_bundle/producer/authorization/expires"
    t1 = titulo_issue(origem, campo, "2026-12-31", date(2026, 12, 25))
    t2 = titulo_issue(origem, campo, "2026-12-31", date(2026, 12, 26))
    assert t1 == t2
    assert t1.startswith("[compliance-clock] ")
    assert t1.endswith("vence em 2026-12-31 (2026-W52)")


def test_corpo_issue_so_contagens_inteiras() -> None:
    item = {
        "origem": "docs/pse/triagem.yaml",
        "campo": "S-08/prazo_revisao",
        "data": "2027-03-12",
        "dias_restantes": 77,
        "alerta": False,
    }
    corpo = corpo_issue(item)
    assert "S-08" in corpo and "77" in corpo
    assert re.search(r"[A-Za-z0.-]+@[A-Za-z0.-]+\.[A-Za-z]{2,}", corpo) is None
    assert re.search(r"\+?\d{10,}\b", corpo) is None


def test_main_escreve_resultado_zero_pii_zero_float() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        repo = _mk_repo(pathlib.Path(tmp))
        out = pathlib.Path(tmp) / "out.json"
        proc = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-B",
                "scripts/compliance_clock.py",
                "--repo-root",
                str(repo),
                "--out",
                str(out),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0
        res = json.loads(out.read_text(encoding="utf-8"))
        assert res["itens"] >= 2
        assert res["criticos"] == 1
        _sem_float(res)
        assert "CONCLUSAO" in proc.stdout
        assert "ALERTA" in proc.stdout
