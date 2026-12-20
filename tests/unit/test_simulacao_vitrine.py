"""O micro-teste da vitrine (marketing/site/index.html) é o que o motor responde hoje (C45).

Se uma regra do motor mudar e o HTML não for regenerado com `make marketing-simulacao`, este teste
falha: a vitrine nunca mostra uma resposta que o produto não daria.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import pytest

from scripts import gerar_simulacao_vitrine as sim

LABEL = "Simulação com respostas reais do sistema — catálogo fictício (Imobiliária Maré Alta)"


@pytest.fixture(scope="module")
def captured() -> dict[str, Any]:
    return asyncio.run(sim.capture())


def test_index_block_matches_engine(captured: dict[str, Any]) -> None:
    page = sim.INDEX.read_text(encoding="utf-8")
    assert sim.splice(page, sim.render_block(captured)) == page, "rode make marketing-simulacao"


def test_json_matches_engine(captured: dict[str, Any]) -> None:
    assert json.loads(sim.JSON_OUT.read_text(encoding="utf-8")) == captured


def test_block_has_label_and_three_accessible_tabs() -> None:
    page = sim.INDEX.read_text(encoding="utf-8")
    assert LABEL in page
    block = page[page.index(sim.BEGIN) : page.index(sim.END)]
    tabs = re.findall(r'<button type="button" role="tab"[^>]*aria-selected="(true|false)"', block)
    assert tabs == ["true", "false", "false"]
    assert block.count('role="tabpanel"') == 3


def test_scenarios_keep_the_product_rules(captured: dict[str, Any]) -> None:
    by_id = {c["id"]: c for c in captured["cenarios"]}
    assert "sujeitos à confirmação do corretor" in by_id["catalogo"]["resposta"]
    assert by_id["desconto"]["registro"]["regra"] == "handoff"
    endereco = by_id["endereco"]["resposta"]
    assert "corretor" in endereco and not re.search(r"\d{5}-?\d{3}", endereco)
