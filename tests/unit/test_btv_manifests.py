"""Validacao offline dos manifestos BTV: btv.host.manifest.v1, btv.data.catalog.v1 e
btv.rls.manifest.v1. Sem rede e sem dependencias privadas: apenas stdlib.

Nota de transparencia: os fluxos pessoais que ainda nao tem DPA assinado usam
``risk_accepted`` com data (exigencia do padrao btv-data para fluxo pessoal).
Os tres itens criticos S-04 espelham docs/pse/triagem.yaml (prazo 2027-01-11).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "btv.manifest.json"
CATALOG = REPO / "docs" / "btv" / "data-catalog.json"
RLS = REPO / "docs" / "btv" / "rls-manifest.json"
TRIAGEM = REPO / "docs" / "pse" / "triagem.yaml"

PILLAR_NAMES = {
    "btv-data",
    "btv-rls-kit",
    "btv-retention",
    "btv-redact",
    "btv-guard",
    "btv-qr",
    "btv-sync",
    "btv-hitl",
    "btv-meter",
    "btv-ledger",
}
READING_MODES = {"data_and_rls", "boundary_and_redaction", "ux_and_delivery"}
PATH_KEYS = {
    "data_catalog",
    "rls_manifest",
    "retention_policy",
    "redact_policy",
    "meter_policy",
    "triage_file",
}
REL_PATH_RE = re.compile(r"^(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$")
META_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
GUC_RE = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$")
CTXFN_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}\.[a-z_][a-z0-9_]{0,62}$")
DPA_DEADLINE = "2027-01-11T00:00:00Z"
FORBIDDEN_TOKENS = [
    "rita-imoveis",
    "hauz-riviera",
    "d-f-riviera",
    "lindo-imoveis-litoral",
    "demo-rodrigues",
]
SENSITIVE_COLS_REQUIRED = ("purpose", "legal_basis", "legal_basis_justification", "retention_ref")


def _load(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _load_strict(path: Path) -> dict[str, Any]:
    """JSON valido e sem float em lugar nenhum (regra Zero-float do btv-data)."""
    text = path.read_text(encoding="utf-8")

    def _no_float(value: str) -> None:
        raise AssertionError(f"float literal encontrado: {value!r}")

    data = json.loads(text, parse_float=_no_float)
    assert isinstance(data, dict)
    return data


def test_manifestos_sao_json_validos() -> None:
    for path in (MANIFEST, CATALOG, RLS):
        data = _load_strict(path)
        assert isinstance(data, dict) and data
    triagem = TRIAGEM.read_text(encoding="utf-8")
    assert "2027-01-11" in triagem


def test_manifest_schema_estrito() -> None:
    m = _load(MANIFEST)
    assert m["schema_version"] == "btv.host.manifest.v1"
    assert m["host_id"] == "rental-desk-ai"
    assert m["suite_version"] == "0.1.0"
    assert set(m.keys()) <= {
        "schema_version",
        "host_id",
        "suite_version",
        "adopted_pillars",
        "paths",
        "reading_modes",
        "metadata",
    }
    pillars = m["adopted_pillars"]
    assert set(pillars) <= PILLAR_NAMES and len(pillars) == len(set(pillars))
    assert 0 < len(pillars) <= 10
    assert set(m["reading_modes"]) <= READING_MODES
    paths = m["paths"]
    assert set(paths.keys()) <= PATH_KEYS
    for key, rel in paths.items():
        assert REL_PATH_RE.fullmatch(rel), f"{key}: caminho invalido"
        target = (REPO / rel).resolve()
        assert target.is_file(), f"{key}: arquivo ausente"
        assert target.parent.parent == REPO.resolve() or REPO.resolve() in target.parents
    md = m.get("metadata") or {}
    assert len(md) <= 31
    for k, v in md.items():
        assert META_KEY_RE.fullmatch(k) and k != "subsystem"
        assert isinstance(v, (str, int)) and not isinstance(v, float)
        if isinstance(v, str):
            assert len(v) <= 256


def test_caminhos_sem_traversal_e_absolutos() -> None:
    text = MANIFEST.read_text(encoding="utf-8")
    assert ".." not in text
    assert "\\" not in text
    for rel in _load(MANIFEST)["paths"].values():
        assert not rel.startswith("/") and ":" not in rel.split("/")[0]


def test_catalogo_regras_de_dados() -> None:
    cat = _load_strict(CATALOG)
    assert cat["schema_version"] == "btv.data.catalog.v1"
    assert ID_RE.fullmatch(cat["catalog_id"])
    assert cat["managed_schemas"] == ["public"]
    raw = CATALOG.read_text(encoding="utf-8").lower()
    for tok in FORBIDDEN_TOKENS:
        assert tok not in raw
    tables = list(cat["datasets"])
    for d in tables:
        cols = d.get("columns", [])
        if d["rls_classification"] == "explicitly_exempt":
            assert len(d.get("exempt_reason", "")) >= 10
        else:
            assert cols
        for c in cols:
            if c["sensitivity"] in ("pii", "sensitive_pii"):
                for field in SENSITIVE_COLS_REQUIRED:
                    assert c.get(field), f"{d['table']}.{c['name']} falta {field}"
            if c["sensitivity"] == "sensitive_pii":
                assert c.get("safeguard")
                assert len(c["legal_basis_justification"]) >= 30


def test_fluxos_externos_coerentes_com_triagem() -> None:
    cat = _load_strict(CATALOG)
    flows = {f["flow_id"]: f for f in cat["external_flows"]}
    assert {"meta_whatsapp_messaging", "llm_intent_extraction", "audio_transcription"} <= set(flows)
    critico = {"meta_whatsapp_messaging", "llm_intent_extraction", "audio_transcription"}
    for fid in critico:
        assert flows[fid]["dpa_status"] == "risk_accepted"
        assert flows[fid]["review_due_at"] == DPA_DEADLINE
    aceitos = [fid for fid, f in flows.items() if f["dpa_status"] == "risk_accepted"]
    assert len(aceitos) >= 3
    for fid, f in flows.items():
        assert f["direction"] in {"inbound", "outbound", "bidirectional"}
        assert f["carries_personal_data"] in (True, False)
        if f["carries_personal_data"]:
            assert f["dpa_status"] in {"signed", "risk_accepted"}
            if f["dpa_status"] == "risk_accepted":
                assert f.get("review_due_at") == DPA_DEADLINE
        else:
            assert "review_due_at" not in f or f.get("review_due_at")
        ds_name, tbl = f["dataset"].split(".", 1)
        assert ds_name == "public"
        ds = next(d for d in cat["datasets"] if d["table"] == tbl)
        col_names = {c["name"] for c in ds.get("columns", [])}
        assert set(f["columns"]) <= col_names, f"{fid} aponta coluna fora do dataset"


def test_catalogo_and_rls_manifest_conversam() -> None:
    cat = _load_strict(CATALOG)
    rls = _load_strict(RLS)
    assert cat["catalog_id"] == rls["manifest_id"] == "rental-desk-ai.public"
    cat_by_table = {d["table"]: d for d in cat["datasets"]}
    rls_by_table = {t["table"]: t for t in rls["tables"]}
    assert set(cat_by_table) == set(rls_by_table)
    for tab, d in cat_by_table.items():
        assert d["rls_classification"] == rls_by_table[tab]["classification"]


def test_rls_manifest_conforma_v012() -> None:
    rls = _load_strict(RLS)
    assert rls["schema_version"] == 1
    assert ID_RE.fullmatch(rls["manifest_id"])
    assert GUC_RE.fullmatch(rls["guc_name"])
    assert CTXFN_RE.fullmatch(rls["context_function"])
    assert rls["context_function"] == "public.app_current_tenant"
    assert rls["tenant_id_type"] == "uuid"
    assert rls["schemas"] == ["public"]
    raw = RLS.read_text(encoding="utf-8")
    assert "lookup_role" not in raw
    roles = rls["expected_roles"]
    assert {"owner_role", "app_role", "service_role"} <= set(roles)
    assert set(roles) <= {"owner_role", "app_role", "service_role"}
    for t in rls["tables"]:
        assert set(t) <= {
            "schema",
            "table",
            "classification",
            "tenant_column",
            "exempt_reason",
            "require_force_rls",
        }
        assert t["schema"] == "public"
        assert t["classification"] in {
            "tenant_scoped",
            "tenant_append_only",
            "global_reference",
            "explicitly_exempt",
        }
        assert isinstance(t["require_force_rls"], bool)
        if t["classification"] == "explicitly_exempt":
            assert len(t.get("exempt_reason", "")) >= 10
            assert t["require_force_rls"] is False
    classes = {t["classification"] for t in rls["tables"]}
    assert "explicitly_exempt" in classes
    n = len(rls["tables"])
    assert n >= 40


def test_catalogo_zero_float_em_todo_o_arquivo() -> None:
    _load_strict(CATALOG)


def test_manifest_adota_pilares_esperados() -> None:
    m = _load(MANIFEST)
    assert "btv-data" in m["adopted_pillars"]
    assert "btv-rls-kit" in m["adopted_pillars"]
    assert "btv-sync" in m["adopted_pillars"]
    md = m["metadata"]
    assert md["db_migration_head"] == "0039"
    assert md["pse_critical_s04_count"] == 3
    assert md["synthetic_content"] is True
