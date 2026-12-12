"""Portão da pse-suite (scripts/pse_gate.py): achado novo e triagem velha reprovam."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts import pse_gate

ROOT = Path(__file__).resolve().parents[2]


def _laudo(*findings: tuple[str, str, str], indeterminados: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "exit_code": 10,
        "findings": [
            {"check_id": c, "arquivo": a, "titulo": t, "linha": 1} for c, a, t in findings
        ],
        "checks_indeterminados": [{"check_id": c, "motivo": "x"} for c in indeterminados],
    }


def _triagem(*items: tuple[str, str, str], indeterminados: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "achados": [{"check": c, "arquivo": a, "titulo": t} for c, a, t in items],
        "indeterminados": [{"check": c} for c in indeterminados],
    }


ITEM = ("S-04", ".privacy/m.yml", "Integracao 'x' sem DPA assinado")


def test_everything_triaged_passes() -> None:
    laudo = _laudo(ITEM, indeterminados=("E-06",))
    assert pse_gate.problems(laudo, _triagem(ITEM, indeterminados=("E-06",))) == []


def test_new_finding_fails() -> None:
    novo = ("P-01", "app/x.py", "Log grava CPF")
    found = pse_gate.problems(_laudo(ITEM, novo), _triagem(ITEM))
    assert found == ["achado novo, sem triagem: P-01 app/x.py — Log grava CPF"]


def test_stale_triage_fails_so_acceptances_do_not_outlive_the_defect() -> None:
    found = pse_gate.problems(_laudo(), _triagem(ITEM))
    assert found == [f"triagem velha, o achado sumiu: {pse_gate.Key(*ITEM)}"]


def test_line_changes_do_not_break_the_match() -> None:
    laudo = _laudo(ITEM)
    laudo["findings"][0]["linha"] = 999
    assert pse_gate.problems(laudo, _triagem(ITEM)) == []


def test_unjustified_indeterminate_and_invalid_input_fail() -> None:
    laudo = _laudo(indeterminados=("S-07",))
    laudo["exit_code"] = 30
    found = pse_gate.problems(laudo, _triagem())
    assert any("exit 30" in p for p in found)
    assert "check indeterminado sem justificativa na triagem: S-07" in found


def test_schema_errors_are_reported() -> None:
    pytest.importorskip("jsonschema")
    schema = {"type": "object", "required": ["schema"]}
    found = pse_gate.problems(_laudo(), _triagem(), schema)
    assert found == ["laudo fora do schema: 'schema' is a required property"]


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    laudo, triagem = tmp_path / "laudo.json", tmp_path / "triagem.yaml"
    laudo.write_text(json.dumps(_laudo(ITEM)))
    triagem.write_text(yaml.safe_dump(_triagem(ITEM)))
    assert pse_gate.main(["x", str(laudo), str(triagem)]) == 0
    triagem.write_text(yaml.safe_dump(_triagem()))
    assert pse_gate.main(["x", str(laudo), str(triagem)]) == 1
    assert "REPROVADO" in capsys.readouterr().out
    assert pse_gate.main(["x"]) == 2


def test_committed_laudo_matches_committed_triage() -> None:
    """O laudo versionado em docs/pse é o mesmo que a triagem descreve."""
    laudo = json.loads((ROOT / "docs" / "pse" / "laudo-pse.json").read_text(encoding="utf-8"))
    triagem = yaml.safe_load((ROOT / "docs" / "pse" / "triagem.yaml").read_text(encoding="utf-8"))
    assert pse_gate.problems(laudo, triagem) == []


def test_schema_refs_resolve_offline_from_sibling_schemas() -> None:
    pytest.importorskip("jsonschema")
    finding = {"$id": "https://example.org/finding.json", "type": "object", "required": ["id"]}
    schema = {
        "type": "object",
        "properties": {"findings": {"type": "array", "items": {"$ref": finding["$id"]}}},
    }
    laudo = _laudo(ITEM)
    found = pse_gate.problems(laudo, _triagem(ITEM), schema, (finding,))
    assert found == ["laudo fora do schema: 'id' is a required property"]


# --- ratificação dos aceites de risco ----------------------------------------------------------

RATIFIED = {
    "status": "aceite_formal_com_prazo",
    "ratificado_por": "Dono do Produto",
    "data_ratificacao": "2026-12-12",
    "prazo_revisao": "2027-01-11",
    "justificativa": "DPA de adesão online, aceito antes do go-live",
}


def _risk(**ratificacao: object) -> dict[str, Any]:
    triagem = _triagem(ITEM)
    triagem["achados"][0].update(classe="aceite_de_risco", ratificacao=ratificacao or None)
    return triagem


def test_risk_acceptance_without_ratification_fails() -> None:
    found = pse_gate.problems(_laudo(ITEM), _risk())
    assert found == [f"aceite de risco sem ratificação: {pse_gate.Key(*ITEM)}"]


def test_incomplete_or_badly_dated_ratification_fails() -> None:
    incomplete = pse_gate.ratification_problems(_risk(**{**RATIFIED, "ratificado_por": " "}))
    assert incomplete == [f"ratificação incompleta (ratificado_por): {pse_gate.Key(*ITEM)}"]
    bad_date = pse_gate.ratification_problems(_risk(**{**RATIFIED, "prazo_revisao": "jan/27"}))
    assert bad_date == [f"ratificação com data inválida (use AAAA-MM-DD): {pse_gate.Key(*ITEM)}"]
    backwards = pse_gate.ratification_problems(_risk(**{**RATIFIED, "prazo_revisao": "2026-01-01"}))
    assert backwards == [f"prazo de revisão anterior à ratificação: {pse_gate.Key(*ITEM)}"]


def test_ratified_acceptance_passes_until_its_review_date() -> None:
    triagem = _risk(**RATIFIED)
    assert pse_gate.problems(_laudo(ITEM), triagem, today=date(2027, 1, 11)) == []
    assert pse_gate.problems(_laudo(ITEM), triagem, today=date(2027, 1, 12)) == [
        f"aceite vencido em 2027-01-11, revise com o dono: {pse_gate.Key(*ITEM)}"
    ]


def test_indeterminate_and_findingless_acceptances_need_ratification_too() -> None:
    triagem = {
        "achados": [],
        "indeterminados": [{"check": "S-07", "classe": "aceite_de_risco"}],
        "aceites_sem_achado": [{"id": "AUDIT-LOG", "classe": "aceite_de_risco"}],
    }
    assert pse_gate.ratification_problems(triagem) == [
        "aceite de risco sem ratificação: indeterminado S-07",
        "aceite de risco sem ratificação: aceite AUDIT-LOG",
    ]


def test_committed_risk_acceptances_are_all_ratified() -> None:
    """Sem data: o vencimento é cobrado pelo `make pse-check`, não por todo PR do repositório."""
    triagem = yaml.safe_load((ROOT / "docs" / "pse" / "triagem.yaml").read_text(encoding="utf-8"))
    assert pse_gate.ratification_problems(triagem) == []
    risks = pse_gate._risk_items(triagem)
    assert len(risks) == 15  # 3 DPA + 10 S-08 + S-07 + expurgo do audit_log
