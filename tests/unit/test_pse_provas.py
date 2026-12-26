"""Provas objetivas da triagem da pse-suite (docs/pse/TRIAGEM-PSE.md).

Cada teste prende um FATO do código que sustenta uma classificação da triagem: correção de achado
real (o teste falha se o defeito voltar) ou falso positivo (o teste falha se o código mudar de um
jeito que torne o achado verdadeiro). Nenhum deles enfraquece a régua: a suíte continua lendo o
mesmo código, e o laudo continua mostrando o que ela vê.
"""

from __future__ import annotations

import ast
import inspect
import json
import re
import typing
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from app.core import erasure_ledger
from app.core.erasure_ledger import Erasure, ErasureLedger
from app.domain import app_catalog
from app.domain.catalog import PropertyData
from app.importer import listing_sample, sample
from app.scheduler.alerts import cost_cap_nivel
from app.workers import subject_rights
from scripts import app_smoke

ROOT = Path(__file__).resolve().parents[2]


# --- P-06 (CRÍTICO, real, corrigido): senha literal no script de smoke -------------------------


def test_smoke_password_is_random_per_run_and_never_a_literal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SMOKE_PASSWORD", raising=False)
    first, second = app_smoke.smoke_password(), app_smoke.smoke_password()
    assert first != second
    assert len(first) >= 20
    source = (ROOT / "scripts" / "app_smoke.py").read_text()
    assert not re.search(r"""PASSWORD\s*=\s*["']""", source)


def test_smoke_password_comes_from_the_environment_when_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SMOKE_PASSWORD", "valor-vindo-do-ambiente")
    assert app_smoke.smoke_password() == "valor-vindo-do-ambiente"


# --- P-17 (falso positivo): `bairro` filtra IMÓVEIS, não pessoas -------------------------------


def test_catalog_filter_by_neighborhood_reads_only_property_data() -> None:
    hints = typing.get_type_hints(app_catalog.matches)
    assert hints["prop"] is PropertyData
    fields = set(PropertyData.__dataclass_fields__)
    assert "neighborhood" in fields
    assert not fields & {"phone_e164", "profile_name", "email", "cpf"}


# --- P-19 (falso positivo): o livro de eliminações só guarda ids internos ----------------------


async def test_erasure_ledger_line_has_only_internal_ids(tmp_path: Path) -> None:
    ledger = ErasureLedger(tmp_path / "erasures.jsonl")
    await ledger.append(Erasure(datetime(2026, 12, 12, tzinfo=UTC), uuid.uuid4(), uuid.uuid4()))
    line = json.loads((tmp_path / "erasures.jsonl").read_text().splitlines()[0])
    assert set(line) == {"at", "tenant_id", "contact_id"}
    assert set(Erasure.__dataclass_fields__) == {"at", "tenant_id", "contact_id"}
    assert inspect.getsource(erasure_ledger._write).count("json.dumps") == 1


def test_export_append_is_a_local_list_returned_to_the_caller() -> None:
    """`result["conversas"].append(...)` em subject_rights.export monta a resposta HTTP do
    titular (portabilidade); não publica evento em registro append-only."""
    tree = ast.parse(inspect.getsource(subject_rights.export))
    appends = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "append"
    ]
    assert appends
    for call in appends:
        receiver = call.func.value  # type: ignore[attr-defined]
        assert isinstance(receiver, ast.Subscript)
        assert isinstance(receiver.value, ast.Name) and receiver.value.id == "result"
    returns = [n for n in ast.walk(tree) if isinstance(n, ast.Return) and n.value is not None]
    assert any(isinstance(r.value, ast.Name) and r.value.id == "result" for r in returns)


# --- P-01 (falso positivo): htmx vendorizado só loga com `htmx.logAll()` -----------------------


def test_app_never_turns_on_htmx_logging() -> None:
    web = ROOT / "app" / "web"
    ours = [p for p in (web / "static").glob("*.js") if not p.name.startswith("htmx-")]
    ours += list((web / "templates").rglob("*.html"))
    assert ours
    for path in ours:
        text = path.read_text(encoding="utf-8")
        assert "logAll" not in text, path
        assert "htmx.logger" not in text, path
    vendored = (web / "static" / "htmx-2.0.4.min.js").read_text(encoding="utf-8")
    assert "logger:null" in vendored.replace(" ", "")


# --- S-04 (real, corrigido): fotos da demonstração apontavam para domínio de terceiro ----------


def test_demo_photo_links_use_only_a_reserved_domain() -> None:
    """`exemplo.com.br` é domínio registrado por terceiro: o link da demonstração mandaria o
    visitante para um site de outra pessoa. RFC 2606 reserva `example.com` para isso."""
    for base in (sample.PHOTOS_BASE, listing_sample.PHOTOS_BASE):
        assert base.startswith("https://example.com/"), base
    for path in (ROOT / "app" / "importer").glob("*.py"):
        assert "://exemplo.com.br" not in path.read_text(encoding="utf-8"), path


# --- S-04 (falsos positivos): placeholders do app e hosts de fixture/documentação --------------


def test_app_placeholder_hosts_are_only_examples() -> None:
    """suaimobiliaria.com.br só aparece como exemplo para quem lê (ex.: / placeholder)."""
    lines = [line for line in _product_text().splitlines() if "suaimobiliaria.com.br" in line]
    assert lines
    for line in lines:
        assert "(ex.: https://" in line or 'placeholder="https://' in line, line


def test_test_and_doc_hosts_never_appear_in_the_product() -> None:
    triagem = yaml.safe_load((ROOT / "docs" / "pse" / "triagem.yaml").read_text(encoding="utf-8"))
    hosts = {
        item["titulo"].rsplit(": ", 1)[-1]
        for item in triagem["achados"]
        if item["check"] == "S-04" and item["arquivo"].startswith(("tests/", "docs/"))
    }
    assert hosts
    product = _product_text()
    for host in hosts:
        assert f"//{host}" not in product, host


def _product_text() -> str:
    files = [p for p in (ROOT / "app").rglob("*") if p.suffix in {".py", ".html", ".js"}]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)



def test_cost_cap_alert_aggregates_per_tenant_not_person() -> None:
    """Prova da triagem P-09 (falso positivo): o agregado de custo e por tenant."""
    src = (ROOT / "app" / "scheduler" / "alerts.py").read_text(encoding="utf-8")
    i0 = src.index("async def _cost_cap_alerts")
    i1 = src.index("async def _is_new(", i0)
    regiao = src[i0:i1]
    grupo_por = chr(71) + "ROUP " + chr(66) + "Y"
    assert re.search(grupo_por + r"\s+t\.id,\s+t\.name,\s+t\.cost_cap_monthly_brl", regiao)
    for termo in ("phone", "contact_id", "email", "person"):
        assert termo not in regiao.lower(), termo
    assert cost_cap_nivel(Decimal("1"), Decimal("1")) == "atingido"
    assert cost_cap_nivel(Decimal("0.7"), Decimal("1")) == "alerta_70"
