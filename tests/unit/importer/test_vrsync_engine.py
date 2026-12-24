"""Fase N+2 — funções puras do motor (teto auditável de failed_refs)."""

from __future__ import annotations

from app.importer.vrsync_engine import FAILED_REFS_MAX, amostra_failed_refs


def test_amostra_respeita_o_teto_de_500_itens() -> None:
    refs = [f"REF-{i:04d}" for i in range(750)]
    amostra = amostra_failed_refs(refs)
    assert len(amostra) == FAILED_REFS_MAX == 500
    assert amostra == sorted(refs)[:FAILED_REFS_MAX]
    # O total real não se perde na amostragem: quem soma é items_failed.
    assert len(refs) > len(amostra)


def test_amostra_vazia_e_menor_quando_houver_menos_que_o_teto() -> None:
    assert amostra_failed_refs([]) == []
    pequeno = ["B", "A", "C"]
    assert amostra_failed_refs(pequeno) == ["A", "B", "C"]


def test_limite_customizado_por_parametro() -> None:
    assert amostra_failed_refs(["x", "y", "z"], limite=2) == ["x", "y"]
