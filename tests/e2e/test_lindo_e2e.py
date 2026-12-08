"""Bateria E2E da lindo-imoveis-litoral no CI (D077): motor real + FakeLLM, recorte versionado.

Com a IA real (Maritaca, Anthropic…), a mesma bateria roda por `python -m tests.e2e.lindo
--modelo …` e grava o retorno da IA volta a volta; aqui só entram os cenários que o FakeLLM
consegue ler (`ci: true`)."""

from __future__ import annotations

from tests.e2e.lindo import fixture_catalog, load_scenarios, run, summary


async def test_ci_scenarios_have_no_failure() -> None:
    records = await run([], None, None, ci_only=True)
    failed = [r for r in records if r.verdict == "FALHOU"]
    assert records and not failed, summary(records, "FakeLLM")


async def test_s10_block_edge_and_after_checkout() -> None:
    """Borda (15→20/01 cruza o bloqueio 14→18/01) avisa reservado; 18→22/01 (saída exclusiva)
    traz o card do AP1096, sem perguntar o número de pessoas."""
    records = await run(["S10"], None, None)
    assert [r.verdict for r in records] == ["PASSOU", "PASSOU", "PASSOU"]
    assert records[2].cards == ["AP1096"] and "Para quantas pessoas" not in records[2].reply


def test_fixture_and_scenarios_load() -> None:
    props, rates, rules = fixture_catalog()
    assert len(props) == 15 and len(rates) == 18 and "check-in" in rules
    assert all(p.photos_url is None for p in props)  # sem links externos no recorte
    ids = [s.id for s in load_scenarios()]
    assert ids == sorted(ids) and "S10" in ids
